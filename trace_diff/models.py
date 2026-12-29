"""Core data models for trace-diff."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class StepRecord:
    step: int
    tool: str
    target: str
    cache_read: int
    input_new: int
    cache_write: int
    output: int
    input_total: int = 0
    total: int = 0
    cum_tokens: int = 0
    cache_pct: float = 0.0
    duration_ms: int = 0
    status: str = "ok"
    timestamp: Optional[str] = None
    summary: str = ""
    error_message: Optional[str] = None
    prefix_hash: Optional[str] = None
    anomaly: Optional[str] = None

    def recompute(self, prev_cum: int = 0) -> None:
        self.cache_read = max(0, int(self.cache_read))
        self.input_new = max(0, int(self.input_new))
        self.cache_write = max(0, int(self.cache_write))
        self.output = max(0, int(self.output))
        self.input_total = self.cache_read + self.input_new + self.cache_write
        self.total = self.input_total + self.output
        self.cum_tokens = prev_cum + self.total
        self.cache_pct = (
            round((self.cache_read / self.input_total) * 100.0, 1)
            if self.input_total > 0
            else 0.0
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Anomaly:
    kind: str  # "cache_bust" | "thrashing" | "context_spike"
    step_start: int
    step_end: int
    severity: str  # "high" | "medium"
    wasted_tokens: int
    metric_summary: str
    tool: str
    cause_en: str
    cause_zh: str
    evidence: List[Dict[str, str]] = field(default_factory=list)

    @property
    def step_label(self) -> str:
        if self.step_start == self.step_end:
            return f"Step {self.step_start}"
        return f"Step {self.step_start}-{self.step_end}"

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["step_label"] = self.step_label
        return data


@dataclass
class SessionSummary:
    label: str
    file_name: str
    source_format: str
    steps: int
    total_tokens: int
    cache_read: int
    input_new: int
    cache_write: int
    input_total: int
    output_tokens: int
    cache_pct: float
    duration_sec: float
    estimated_cost_usd: float
    anomaly_count: int
    title: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SessionReport:
    summary: SessionSummary
    steps: List[StepRecord]
    anomalies: List[Anomaly]
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": "single",
            "summary": self.summary.to_dict(),
            "steps": [s.to_dict() for s in self.steps],
            "anomalies": [a.to_dict() for a in self.anomalies],
            "warnings": list(self.warnings),
        }


@dataclass
class DiffDelta:
    steps: int
    total_tokens: int
    cache_pct: float
    duration_sec: float
    estimated_cost_usd: float
    anomaly_count: int
    divergence_step: Optional[int]
    divergence_reason_en: str
    divergence_reason_zh: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DiffReport:
    run_a: SessionReport
    run_b: SessionReport
    delta: DiffDelta

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": "diff",
            "run_a": self.run_a.to_dict(),
            "run_b": self.run_b.to_dict(),
            "delta": self.delta.to_dict(),
        }
