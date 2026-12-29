//! A single-threaded driver for the node's per-commit progress path.
use super::decision::{BuildProgress, Progress};
use crate::{
    payload,
    streaming::{StreamContent, StreamMessage},
    v2::{self, Emitter, Part},
};
use candidate_value::CandidateId;
use consensus_profile::{Address, FrameContext, ProposalPart, SchemeId};
use std::{hint::black_box, io::Write};
use tokio::sync::mpsc::UnboundedReceiver;

include!("emission.rs");

pub(super) struct Publication {
    reports: UnboundedReceiver<Progress>,
    emission: Emission,
}

impl Publication {
    pub(super) fn start() -> (BuildProgress, Self) {
        let frames = FrameContext::new(SchemeId::Ed25519, payload::LIMITS).with_stream_v2(true);
        let mut emission = Emission::new(frames, (0, 0, Address([0; 48])));
        // One unheld attempt on an already-open stream. No inputs or Init
        // are sent. An empty token models the same inputs when closing.
        emission.inputs = Some(Vec::new());
        emission.emitter = Some(v2::after_init(frames));
        let (progress, reports) = BuildProgress::channel();
        (progress, Self { reports, emission })
    }

    pub(super) fn committed(&mut self) -> crate::Result<()> {
        let report = self.reports.try_recv()?;
        if !matches!(report, Progress::Committed(_)) {
            return Err("expected a committed transaction".into());
        }
        // The outgoing messages would go to the transport. Emission::on
        // retains their owned copies for restreaming.
        black_box(self.emission.on(report));
        Ok(())
    }

    pub(super) fn finish(self, frame: &[u8], out: Option<&mut dyn Write>) -> crate::Result<u64> {
        if !self.reports.is_empty() {
            return Err("undrained progress reports".into());
        }
        let (emitter, mut sent) = self
            .emission
            .closing(&[], frame)
            .ok_or("committed stream differs from final payload")?;
        // finish supplies the real count and byte length. Its caller-provided
        // identity and signature are inert. Retain only the Batch messages.
        let id = CandidateId::from_bytes(&[0; CandidateId::LEN]);
        let mut tail = emitter.finish(frame, (id, Vec::new()))?;
        let end = tail.pop().ok_or("missing stream end")?;
        let last = tail.pop().ok_or("missing StreamFin")?;
        sent.extend(tail);
        if let Some(writer) = out {
            let StreamContent::Data(Part(ProposalPart::StreamFin(fin))) = last.content else {
                return Err("expected StreamFin".into());
            };
            if !end.is_fin()
                || last.sequence != sent.len() as u64 + 1
                || end.sequence != last.sequence + 1
            {
                return Err("unexpected stream termination".into());
            }
            let mut batches = Vec::with_capacity(sent.len());
            for (position, message) in sent.iter().enumerate() {
                let StreamContent::Data(Part(ProposalPart::Batch { index, bytes })) =
                    &message.content
                else {
                    return Err("expected a Batch message".into());
                };
                if *index as usize != position || message.sequence != position as u64 + 1 {
                    return Err("out-of-order batch".into());
                }
                batches.push(bytes.as_slice());
            }
            if v2::assemble(&batches, &fin)? != frame {
                return Err("published bytes differ from payload".into());
            }
            payload::batches(writer, &batches)?;
        }
        Ok((frame.len() + black_box(&sent).len()) as u64)
    }
}
