"""Core data types shared by every approach (A and B) and the app."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Speaker = Literal["Agent", "Customer", "Unknown"]


class TagLabel(str, Enum):
    """Utterance-level tags (Layer 2)."""

    PROFANE = "PROFANE"
    ABUSE_THREAT = "ABUSE_THREAT"
    REPORTED_ABUSE = "REPORTED_ABUSE"
    VERIFY_ASK = "VERIFY_ASK"
    VERIFY_GIVEN = "VERIFY_GIVEN"
    VERIFY_FAILED = "VERIFY_FAILED"
    READOUT_CONFIRM = "READOUT_CONFIRM"
    THIRD_PARTY = "THIRD_PARTY"
    SENSITIVE = "SENSITIVE"
    SAFE_DEFLECT = "SAFE_DEFLECT"
    # Plan addendum A3: named-borrower confirmation
    NAME_CONFIRMED = "NAME_CONFIRMED"
    IDENTITY_UNCONFIRMED = "IDENTITY_UNCONFIRMED"


class Utterance(BaseModel):
    """One cleaned utterance. ``idx`` is the position after sorting."""

    idx: int
    orig_idx: int
    speaker: Speaker
    raw_speaker: str
    text: str
    stime: float
    etime: float


class Call(BaseModel):
    """A cleaned call plus every auto-fix warning raised while loading it."""

    call_id: str
    utterances: list[Utterance]
    warnings: list[str] = Field(default_factory=list)


class Tag(BaseModel):
    """A Layer-2 label on one utterance (or a merged view of adjacent utterances)."""

    idx: int
    label: TagLabel
    confidence: float = 1.0
    span: Optional[tuple[int, int]] = None  # character span in the ORIGINAL utterance text
    attrs: dict[str, Any] = Field(default_factory=dict)  # e.g. factor, target, masked, weak
    source: str = "manual"  # regex | ml | llm | manual
    merged_idx: Optional[list[int]] = None  # set when the tag came from a merged view
    reason: str = ""


class Evidence(BaseModel):
    """A transcript line cited as support for a decision."""

    idx: int
    speaker: Speaker
    stime: float
    etime: float
    text: str
    span: Optional[tuple[int, int]] = None
    tags: list[str] = Field(default_factory=list)
    reason: str = ""


class StateStep(BaseModel):
    """One step of the compliance state machine trace."""

    idx: int
    stime: float
    state: str
    event: str


class DetectionResult(BaseModel):
    """Call-level output of any of the 7 systems."""

    call_id: str
    task: Literal["profanity", "compliance"]
    approach: Literal["A", "B"]
    method: Literal["regex", "ml", "llm", "cascade"]
    present: bool
    speakers: list[Speaker] = Field(default_factory=list)
    per_speaker: dict[str, dict[str, Any]] = Field(default_factory=dict)
    severity: Optional[str] = None
    target: Optional[str] = None
    evidence: list[Evidence] = Field(default_factory=list)
    state_trace: list[StateStep] = Field(default_factory=list)
    reason: str = ""
    confidence: Optional[float] = None
    confidence_type: str = ""
    degraded: bool = False
    chunked: bool = False
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    latency_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    warnings: list[str] = Field(default_factory=list)
