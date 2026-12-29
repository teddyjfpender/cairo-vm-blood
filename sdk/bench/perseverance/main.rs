//! Standalone benchmark adapter. The SDK has no dependency on this binary.
#![forbid(unsafe_code)]

use std::{env, error::Error, io, time::Instant};

// Upstream seen.rs imports only this type from the transaction service.
extern crate self as mc_submit_tx;
mod scope;
pub use scope::RejectionScope;

mod cache;
#[allow(dead_code, unused_imports, unexpected_cfgs)]
mod inner;
#[allow(dead_code)]
mod lru;
mod pool;
mod reservation;
#[allow(dead_code)]
mod seen;
mod store;
mod trace;
mod wire;

type Result<T> = std::result::Result<T, Box<dyn Error>>;

const USAGE: &str = "usage:
  perseverance-peer [verify] MODE [COUNT] ARG1 ARG2
  perseverance-peer wire request|response < message.bin
  perseverance-peer trace < commands.txt
  perseverance-peer row KIND SEED
MODE is admission, gaps, persist, restore, relay or seen. Omit COUNT when verifying.";

fn main() -> Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    if args == ["trace"] {
        return trace::run();
    }
    if let [mode, kind, seed] = &args[..] {
        if mode == "row" {
            return store::rows::run(kind, seed.parse()?);
        }
    }
    if let [mode, direction] = &args[..] {
        if mode == "wire" {
            return wire::recode(direction);
        }
    }
    let [mode, count, arg1, arg2] = &args[..] else {
        return Err(USAGE.into());
    };
    let verify = mode == "verify";
    let (mode, count) = if verify {
        (count.as_str(), 1)
    } else {
        (mode.as_str(), count.parse::<u64>()?)
    };
    if count == 0 {
        return Err(USAGE.into());
    }
    let arg1 = arg1.parse::<usize>()?;
    let arg2 = arg2.parse::<u64>()?;
    let run = Run { count, verify };
    match mode {
        "admission" | "gaps" => pool::run(run, arg1, arg2.try_into()?, mode == "gaps"),
        "persist" | "restore" => store::run(run, arg1, arg2, mode == "restore"),
        "seen" => cache::run(run, arg1, arg2.try_into()?),
        "relay" => wire::run(run, arg1, arg2.try_into()?),
        _ => Err(USAGE.into()),
    }
}

struct Run {
    count: u64,
    verify: bool,
}

impl Run {
    /// Collect a single complete result in verification mode. Binary output has no framing.
    fn measure(&self, mut cycle: impl FnMut(&mut dyn io::Write) -> Result<u64>) -> Result<()> {
        if self.verify {
            let mut output = io::BufWriter::new(io::stdout().lock());
            cycle(&mut output)?;
            io::Write::flush(&mut output)?;
        } else {
            let mut sum = 0u64;
            let start = Instant::now();
            for _ in 0..self.count {
                sum = sum
                    .checked_add(cycle(&mut io::sink())?)
                    .ok_or("counter overflow")?;
            }
            let nanos = start.elapsed().as_nanos();
            println!("{nanos} {sum}");
        }
        Ok(())
    }
}
