//! Imports used by the extracted v2, Outgoing and Part definitions.
use crate::{
    error::StreamError,
    streaming::{StreamContent, StreamId, StreamMessage},
};
use bytes::Bytes;
use candidate_value::{
    self as cv, CandidateId, CandidateInputs, Frame as _, PAYLOAD_HEADER_BYTES, PAYLOAD_MAGIC,
    PAYLOAD_VERSION_DEV, VERSION_1,
};
use consensus_profile::{
    Address, FrameContext, MAX_PART_BYTES, MAX_PAYLOAD_BYTES, MAX_ROUND, ProposalPart,
    StreamFinPart, StreamInitPart,
};

include!("stream_ops.rs");

/// Start publication immediately after Init. The 12-byte stream ID is
/// height zero, round zero, and shares its backing store across messages.
pub(crate) fn after_init(frames: FrameContext) -> Emitter {
    Emitter {
        out: Outgoing {
            id: StreamId::new(Bytes::from(vec![0; 12])),
            batches: 0,
        },
        frames,
        pushed: Vec::new(),
        sent: 0,
    }
}
