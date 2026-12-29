//! Offline Rust comparison peer. This program is never linked into the SDK.
#![forbid(unsafe_code)]

use std::{
    env,
    error::Error,
    io::{self, Write},
    time::Instant,
};

#[allow(dead_code, unexpected_cfgs)]
mod convert;
#[allow(dead_code)]
mod error;
mod fill;
#[allow(dead_code, unused_imports, unexpected_cfgs)]
mod inner;
mod payload;
mod reservation;
mod reserve;
#[allow(dead_code)]
mod streaming;
mod v2;

type Result<T> = std::result::Result<T, Box<dyn Error>>;

const USAGE: &str = "usage:
  proposal-reference [verify] MODE [LOOPS] COUNT WORDS
  proposal-reference [verify] fill|fill-mixed [LOOPS] COUNT WORDS [CAP]
  proposal-reference [verify] reserve|reserve-copy [LOOPS] ACCOUNTS DEPTH [BUDGET]
  proposal-reference [verify] replay [LOOPS] < payload.bin
  proposal-reference wire decode|id|split|assemble|replay-ids < data.bin
MODE is size, encode, decode, id, split, assemble, build, bind, propose or publish. Omit LOOPS when verifying.";

fn main() -> Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    if args == ["--implementation"] {
        println!("proposal-reference {}", env!("PERSEVERANCE_REVISION"));
        return Ok(());
    }
    if let [wire, direction] = &args[..]
        && wire == "wire"
    {
        if direction == "replay-ids" {
            return fill::replay::ids();
        }
        return payload::wire(direction);
    }
    let [first, second, params @ ..] = &args[..] else {
        return Err(USAGE.into());
    };
    let verify = first == "verify";
    let (mode, loops) = if verify {
        (second.as_str(), 1)
    } else {
        (first.as_str(), second.parse::<u64>()?)
    };
    if loops == 0 {
        return Err(USAGE.into());
    }
    let run = Run { verify, loops };
    if mode == "replay" && params.is_empty() {
        return fill::replay::measure(run);
    }
    let [a, b, extra @ ..] = params else {
        return Err(USAGE.into());
    };
    let (a, b) = (a.parse::<usize>()?, b.parse::<usize>()?);
    match mode {
        "propose" if extra.is_empty() => fill::propose::<false>(run, a, b),
        "publish" if extra.is_empty() => fill::propose::<true>(run, a, b),
        "fill" | "fill-mixed" if extra.len() <= 1 => {
            let cap = extra.first().map(|x| x.parse()).transpose()?;
            fill::run(run, a, b, cap, mode == "fill-mixed")
        }
        "reserve" | "reserve-copy" if extra.len() <= 1 => {
            let budget = extra.first().map(|x| x.parse()).transpose()?;
            reserve::run(run, a, b, budget, mode == "reserve-copy")
        }
        "size" | "encode" | "decode" | "id" | "split" | "assemble" | "build" | "bind"
            if extra.is_empty() =>
        {
            payload::run(run, mode, a, b)
        }
        _ => Err(USAGE.into()),
    }
}

struct Run {
    verify: bool,
    loops: u64,
}

impl Run {
    fn measure(&self, mut cycle: impl FnMut(Option<&mut dyn Write>) -> Result<u64>) -> Result<()> {
        if self.verify {
            let mut out = io::BufWriter::new(io::stdout().lock());
            cycle(Some(&mut out))?;
            out.flush()?;
        } else {
            let mut sum = 0u64;
            let start = Instant::now();
            for _ in 0..self.loops {
                sum = sum.checked_add(cycle(None)?).ok_or("counter overflow")?;
            }
            let ns = start.elapsed().as_nanos();
            println!("{ns} {sum}");
        }
        Ok(())
    }
}
