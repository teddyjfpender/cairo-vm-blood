use crate::{Result, Run};
use std::{
    hint::black_box,
    io::{self, Read, Write},
};
use tx_gossip_profile::{
    Body, ChainId, Direction, GenesisId, Item, Network, TxKind, COUNT_LEN, HEADER_LEN,
    ITEM_HEADER_LEN, MAX_PUSH_BYTES, MAX_PUSH_TXS,
};

const NETWORK: Network = Network::new(
    GenesisId::from_bytes([0x11; 48]),
    ChainId::from_be_bytes([0x22; 32]),
);

fn roundtrip(direction: Direction, bytes: &[u8]) -> Result<Vec<u8>> {
    let body = NETWORK.decode(direction, bytes)?;
    Ok(NETWORK.encode(&body)?)
}

pub fn run(run: Run, width: usize, bytes: usize) -> Result<()> {
    if !(1..=MAX_PUSH_TXS).contains(&width)
        || bytes == 0
        || bytes > (MAX_PUSH_BYTES - HEADER_LEN - COUNT_LEN) / width - ITEM_HEADER_LEN
    {
        return Err("invalid Push dimensions".into());
    }
    let items = (0..width)
        .map(|k| {
            let data = (0..bytes).map(|j| (j + k) as u8).collect();
            Item::new(TxKind::Invoke, data)
        })
        .collect::<std::result::Result<Vec<_>, _>>()?;
    let input = NETWORK.encode(&Body::Push(items))?;
    run.measure(|out| {
        let result = black_box(roundtrip(Direction::Request, black_box(&input))?);
        if run.verify {
            out.write_all(&result)?;
        }
        Ok(result.len() as u64)
    })
}

/// One arbitrary fixture, allowing comparisons on every kind and on rejected envelopes.
pub fn recode(direction: &str) -> Result<()> {
    let direction = match direction {
        "request" => Direction::Request,
        "response" => Direction::Response,
        _ => return Err("expected request or response".into()),
    };
    let mut input = Vec::new();
    io::stdin()
        .lock()
        .take(direction.read_cap() as u64 + 1)
        .read_to_end(&mut input)?;
    io::stdout()
        .lock()
        .write_all(&roundtrip(direction, &input)?)?;
    Ok(())
}
