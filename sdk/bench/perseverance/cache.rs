//! Exercise the relay caches only. No signature checks or digest computation.
use crate::{
    seen::{ByteDigest, SeenCaches, Verdict},
    RejectionScope, Result, Run,
};
use mp_convert::Felt;
use std::{hint::black_box, time::Duration};

struct Event {
    digest: ByteDigest,
    id: Felt,
    now: Duration,
    verdict: Option<Verdict>,
}

fn event(i: usize, capacity: usize) -> Event {
    use RejectionScope::{Intrinsic, Local, Transient, Unattributed};
    use Verdict::{Admitted, Pending, Rejected};
    let group = i / 12 + 1;
    let (id, variant, verdict) = match i % 12 {
        0 => (group, 0, Some(Pending)),
        1 => (group, 0, Some(Admitted)),
        2 => (group, 1, Some(Rejected(Transient))),
        3 => (group, 0, None),
        4 => (group, 1, None),
        5 => (group, 1, Some(Rejected(Unattributed))),
        6 => (group, 2, Some(Rejected(Intrinsic))),
        7 => (group, 2, Some(Rejected(Local))),
        8 => (group, 2, None),
        9 => (group, 1, None),
        10 => (group.saturating_sub(capacity / 2).max(1), 0, None),
        _ => (1, 0, None),
    };
    let mut digest = [0; 32];
    digest[24..].copy_from_slice(&(id as u64 * 4 + variant).to_be_bytes());
    Event {
        digest,
        id: Felt::from(id as u64),
        now: Duration::from_millis(i as u64),
        verdict,
    }
}

pub fn run(run: Run, capacity: usize, count: usize) -> Result<()> {
    let limit = 1..=1_048_576;
    if !limit.contains(&capacity) || !limit.contains(&count) {
        return Err("invalid cache dimensions".into());
    }
    let events: Vec<_> = (0..count).map(|i| event(i, capacity)).collect();
    run.measure(|out| {
        let mut seen = SeenCaches::new(
            capacity,
            Duration::from_millis(4096),
            Duration::from_millis(3),
        );
        let mut total = 0;
        for event in black_box(&events) {
            // Always query both caches, even on a byte hit. This isolates their
            // behavior from early exits and validation in the relay service.
            let now = event.now;
            let bytes = match seen.bytes_seen(&event.digest, now) {
                None => 0,
                Some(None) => 1,
                Some(Some(id)) if id == event.id => 2,
                Some(Some(_)) => return Err("wrong cached identity".into()),
            };
            let identity = seen.identity_seen(&event.id, now);
            let code = bytes + if identity { 4 } else { 0 };
            if let Some(verdict) = event.verdict {
                seen.record(event.digest, Some(event.id), verdict, now);
            }
            if run.verify {
                out.write_all(&[code])?;
            }
            total += u64::from(code);
        }
        let (bytes, identities) = seen.len();
        for len in [bytes as u64, identities as u64] {
            if run.verify {
                out.write_all(&len.to_le_bytes())?;
            }
            total += len;
        }
        Ok(total)
    })
}
