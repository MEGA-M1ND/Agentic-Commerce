"""Experiment 2D — per-run log schema.

A separate model from historical 2B/2C `MissionReport`/`llm_log` — this extends
logging for 2D specifically without touching how 2B/2C write their own results, so
nothing here can retroactively change a historical output file's shape.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.memory.models import RetrievedLesson


class Experiment2DRunLog(BaseModel):
    experiment: Literal["2D"] = "2D"
    mission_id: str
    arm: str
    repeat: int

    memory_version: Optional[str] = None
    memory_sha256: Optional[str] = None
    threshold: Optional[float] = None

    retrieved_lessons: list[RetrievedLesson] = Field(default_factory=list)
    prompt_hash: Optional[str] = None
    memory_block_present: bool = False

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[float] = None

    structured_output_anomaly: bool = False
    planning_failed: bool = False

    run_status: Literal["ok", "error"] = "ok"
    error: Optional[str] = None
