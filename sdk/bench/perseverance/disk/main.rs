//! Optional storage benchmark. No user-specified database path is accepted.
#![forbid(unsafe_code)]

use anyhow::{ensure, Context};
use bincode::Options;
use mc_db::{
    rocksdb::{RocksDBConfig, RocksDBStorage},
    MadaraStorageRead, MadaraStorageWrite,
};
use mp_convert::Felt;
use mp_transactions::{
    validated::{TxTimestamp, ValidatedTransaction},
    InvokeTransactionV3, ResourceBounds, ResourceBoundsMapping,
};
use std::{
    env,
    hint::black_box,
    io::{self, Write},
    path::Path,
    time::Instant,
};

// Generated from the same fixture and the same mc-db serde helpers as the in-memory peer.
// Only fixture preparation and verification use these helpers. Timed writes call mc-db.
include!("fixture.rs");
include!("codec.rs");

const MAX_ROWS: usize = 65_536;
const MAX_WORDS: usize = 4_096;
const MAX_LOGICAL_BYTES: usize = 16 << 20;

struct Workload {
    verify: bool,
    rows: usize,
    words: usize,
    barrier: usize,
}

impl Workload {
    fn parse() -> anyhow::Result<Self> {
        let args = env::args().skip(1).collect::<Vec<_>>();
        let verify = args.first().is_some_and(|arg| arg == "verify");
        let [mode, rows, words, barrier] = &args[usize::from(verify)..] else {
            anyhow::bail!("usage: perseverance-disk-peer [verify] disk ROWS WORDS BARRIER");
        };
        ensure!(mode == "disk", "expected disk mode");
        let rows = rows.parse()?;
        let words = words.parse()?;
        ensure!(
            (1..=MAX_ROWS).contains(&rows),
            "ROWS must be 1..={MAX_ROWS}"
        );
        ensure!(words <= MAX_WORDS, "WORDS must not exceed {MAX_WORDS}");
        Ok(Self {
            verify,
            rows,
            words,
            barrier: barrier.parse()?,
        })
    }

    /// Every hash has a nonzero leading byte and distinct low eight bytes.
    /// Only this fixed-width suffix differs, so every encoded pair has the same length.
    fn prepare(&self) -> anyhow::Result<(Vec<ValidatedTransaction>, usize)> {
        let template = fixture(self.words, 251);
        let pair = serialize(&template.hash)?.len() + serialize(&template)?.len();
        let total = pair.checked_mul(self.rows).context("size overflow")?;
        ensure!(
            total <= MAX_LOGICAL_BYTES,
            "input exceeds 16 MiB of encoded key/value pairs"
        );
        let rows = (1..=self.rows)
            .map(|i| {
                let mut tx = template.clone();
                let mut hash = [2; 32];
                hash[24..].copy_from_slice(&(i as u64).to_be_bytes());
                tx.hash = Felt::from_bytes_be(&hash);
                tx
            })
            .collect();
        Ok((rows, total))
    }
}

fn write_rows(
    db: &RocksDBStorage,
    rows: &[ValidatedTransaction],
    barrier: usize,
) -> anyhow::Result<()> {
    for (index, tx) in rows.iter().enumerate() {
        db.write_mempool_transaction(tx)?;
        let written = index + 1;
        if barrier != 0 && (written % barrier == 0 || written == rows.len()) {
            // Default RocksDBConfig has a WAL. This reaches flush_wal(true).
            db.persist_canonical()?;
        }
    }
    Ok(())
}

/// Read through the public iterator, which returns decoded values in serialized-key order.
/// A clean reopen checks contents. It does not establish power-loss behavior.
fn read_back(
    path: &Path,
    expected: &[ValidatedTransaction],
    verify: bool,
) -> anyhow::Result<Vec<u8>> {
    let db = RocksDBStorage::open(path, RocksDBConfig::default())?;
    let mut stored = db.get_mempool_transactions();
    let mut output = Vec::new();
    for (i, tx) in expected.iter().enumerate() {
        let got = stored.next().context("missing mempool row")??;
        ensure!(got == *tx, "row {} differs after reopen", i + 1);
        if verify {
            output.extend_from_slice(&serialize(&got.hash)?);
            output.extend_from_slice(&serialize(&got)?);
        }
    }
    ensure!(stored.next().transpose()?.is_none(), "unexpected extra row");
    Ok(output)
}

fn main() -> anyhow::Result<()> {
    let work = Workload::parse()?;
    let (rows, bytes) = work.prepare()?;
    let scratch = tempfile::Builder::new()
        .prefix("perseverance-disk-")
        .tempdir()?;
    let path = scratch.path().join("db");
    let config = RocksDBConfig::default();
    ensure!(
        config.write_mode.wal && !config.write_mode.fsync,
        "unexpected write mode"
    );
    let db = RocksDBStorage::open(&path, config)?;

    let start = Instant::now();
    write_rows(&db, black_box(&rows), work.barrier)?;
    let elapsed = start.elapsed().as_nanos();

    drop(db);
    let output = read_back(&path, &rows, work.verify)?;
    scratch.close()?;
    if work.verify {
        ensure!(output.len() == bytes, "unexpected re-encoded size");
        io::stdout().lock().write_all(&output)?;
    } else {
        println!("{elapsed} {bytes}");
    }
    Ok(())
}
