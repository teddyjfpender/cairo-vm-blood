//! Candidate payload encoding, identification and stream data operations.
use crate::{Result, Run, USAGE, v2};
use candidate_value::{
    CandidateId, CandidatePayload, Felt, Frame, InvokeV3, Limits, PAYLOAD_HEADER_BYTES,
    ResourceBound, ResourceBounds, Transaction, payload_id_of,
};
use consensus_profile::{MAX_PART_BYTES, MAX_PAYLOAD_BYTES, StreamFinPart};
use std::{
    hint::black_box,
    io::{self, Read, Write},
};

pub(crate) const LIMITS: Limits = Limits::v1(65536, MAX_PAYLOAD_BYTES, 2097152);

pub(crate) fn fixture(count: usize, words: usize, mixed: bool) -> Result<CandidatePayload> {
    let transactions = fixture_rows(count, words, mixed)?.collect();
    Ok(CandidatePayload { transactions })
}

// Let an integrated proposer fill its pool directly. Holding a separate
// full fixture vector during setup would inflate the process memory peak.
pub(crate) fn fixture_rows(
    count: usize,
    words: usize,
    mixed: bool,
) -> Result<impl ExactSizeIterator<Item = Transaction>> {
    // A V3 Invoke with two opaque signature words and three bounds.
    let room = LIMITS.max_payload_bytes() - PAYLOAD_HEADER_BYTES;
    if words > room / 32
        || count > LIMITS.max_transactions() as usize
        || count > room / (233 + 32 * words)
    {
        return Err("fixture exceeds frame limits".into());
    }
    let bound = ResourceBound {
        max_amount: 100,
        max_price_per_unit: 1000,
    };
    Ok((0..count).map(move |i| {
        let i = i as u64;
        let words = if mixed && i % 4 == 1 {
            words / 4
        } else {
            words
        };
        Transaction::InvokeV3(InvokeV3 {
            sender_address: Felt::from_u64(i % 1024 + 1),
            nonce: Felt::from_u64(i / 1024),
            signature: vec![Felt::from_u64(i + 11), Felt::from_u64(i + 17)],
            calldata: (0..words as u64)
                .map(|j| Felt::from_u64(i * 65537 + j + 1))
                .collect(),
            tip: i % 97,
            resource_bounds: ResourceBounds {
                l1_gas: bound,
                l2_gas: bound,
                l1_data_gas: Some(bound),
            },
            ..Default::default()
        })
    }))
}

fn split(frame: &[u8]) -> Result<Vec<&[u8]>> {
    let (entries, _) = v2::entries_of(frame)?;
    Ok(v2::pack(entries))
}

pub(crate) fn batches(out: &mut dyn Write, parts: &[&[u8]]) -> Result<()> {
    for part in parts {
        out.write_all(&u32::try_from(part.len())?.to_be_bytes())?;
        out.write_all(part)?;
    }
    Ok(())
}

fn summary(payload_len: u32, count: u32) -> StreamFinPart {
    // assemble only consults the length and count fields.
    StreamFinPart {
        payload_len,
        count,
        candidate_id: CandidateId::from_bytes(&[0; CandidateId::LEN]),
        signature: Vec::new(),
    }
}

pub fn run(run: Run, mode: &str, count: usize, words: usize) -> Result<()> {
    let payload = fixture(count, words, false)?;
    match mode {
        "size" => run.measure(|mut out| {
            let mut total = 0;
            for tx in black_box(&payload.transactions) {
                let size = CandidatePayload::entry_len(tx, &LIMITS)?;
                total += size;
                if let Some(writer) = &mut out {
                    writer.write_all(&u32::try_from(size)?.to_be_bytes())?;
                }
            }
            Ok(total as u64)
        }),
        "encode" => run.measure(|out| {
            let bytes = black_box(&payload).encode(&LIMITS)?;
            if let Some(writer) = out {
                writer.write_all(&bytes)?;
            }
            Ok(black_box(&bytes).len() as u64)
        }),
        "build" | "bind" => run.measure(|out| package(black_box(&payload), mode == "bind", out)),
        _ => {
            let frame = payload.encode(&LIMITS)?;
            drop(payload);
            consume(run, mode, &frame, count as u32)
        }
    }
}

pub(super) fn package(
    payload: &CandidatePayload,
    validate: bool,
    out: Option<&mut dyn Write>,
) -> Result<u64> {
    let bytes = payload.encode(&LIMITS)?;
    let id = if validate {
        // candidate/bind.rs also validates locally encoded bytes here.
        let (_, id) = payload_id_of(&bytes, &LIMITS)?;
        id.0
    } else {
        pq_profile::digest("payload", &bytes)?
    };
    let parts = split(&bytes)?;
    if let Some(writer) = out {
        writer.write_all(&id)?;
        batches(writer, &parts)?;
    }
    Ok((bytes.len() + black_box(&parts).len()) as u64 + u64::from(black_box(&id)[0]))
}

fn consume(run: Run, mode: &str, frame: &[u8], count: u32) -> Result<()> {
    match mode {
        "decode" => run.measure(|out| {
            let decoded = CandidatePayload::decode(black_box(frame), &LIMITS)?;
            if let Some(writer) = out {
                writer.write_all(&decoded.encode(&LIMITS)?)?;
            }
            Ok(black_box(&decoded).transactions.len() as u64)
        }),
        "id" => run.measure(|out| {
            let (_, id) = payload_id_of(black_box(frame), &LIMITS)?;
            if let Some(writer) = out {
                writer.write_all(&id.0)?;
            }
            Ok(u64::from(black_box(&id.0)[0]))
        }),
        "split" => run.measure(|out| {
            let parts = split(black_box(frame))?;
            if let Some(writer) = out {
                batches(writer, &parts)?;
            }
            Ok(black_box(&parts).len() as u64)
        }),
        "assemble" => {
            let parts = split(frame)?;
            let fin = summary(frame.len() as u32, count);
            run.measure(|out| {
                let assembled = v2::assemble(black_box(&parts), black_box(&fin))?;
                if let Some(writer) = out {
                    writer.write_all(&assembled)?;
                }
                Ok(black_box(&assembled).len() as u64)
            })
        }
        _ => Err(USAGE.into()),
    }
}

fn read_u32(reader: &mut &[u8]) -> Result<u32> {
    let mut word = [0; 4];
    reader.read_exact(&mut word)?;
    Ok(u32::from_be_bytes(word))
}

fn assemble_wire(mut reader: &[u8]) -> Result<Vec<u8>> {
    let fin = summary(read_u32(&mut reader)?, read_u32(&mut reader)?);
    let mut parts = Vec::new();
    while !reader.is_empty() {
        let len = read_u32(&mut reader)? as usize;
        if !(1..=MAX_PART_BYTES).contains(&len) || parts.len() >= v2::MAX_BATCHES {
            return Err("invalid batch framing".into());
        }
        let (part, rest) = reader.split_at_checked(len).ok_or("short batch")?;
        parts.push(part);
        reader = rest;
    }
    let frame = v2::assemble(&parts, &fin)?;
    if frame.len() > LIMITS.max_payload_bytes() {
        return Err("oversize frame".into());
    }
    Ok(frame)
}

pub(super) fn read_input(cap: usize) -> Result<Vec<u8>> {
    let mut input = Vec::new();
    io::stdin()
        .lock()
        .take((cap + 1) as u64)
        .read_to_end(&mut input)?;
    if input.len() > cap {
        return Err("oversize input".into());
    }
    Ok(input)
}

/// Untimed stdin protocol for comparing independently generated payloads.
pub fn wire(direction: &str) -> Result<()> {
    let extra = if direction == "assemble" {
        8 + 4 * v2::MAX_BATCHES
    } else {
        0
    };
    let cap = LIMITS.max_payload_bytes() + extra;
    let input = read_input(cap)?;
    let mut out = io::BufWriter::new(io::stdout().lock());
    match direction {
        "decode" => out.write_all(&CandidatePayload::decode(&input, &LIMITS)?.encode(&LIMITS)?)?,
        "id" => out.write_all(&payload_id_of(&input, &LIMITS)?.1.0)?,
        "split" => batches(&mut out, &split(&input)?)?,
        "assemble" => out.write_all(&assemble_wire(&input)?)?,
        _ => return Err(USAGE.into()),
    }
    out.flush()?;
    Ok(())
}
