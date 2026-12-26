"""Data models for the first-class video reference analysis module."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FrameSample:
    """Single extracted frame reference produced by FFmpeg frame extraction."""

    timestamp_seconds: float
    frame_index: int
    image_path: str


@dataclass
class SceneCut:
    """Detected edit boundary / transition between shots."""

    start_seconds: float
    end_seconds: float
    duration_seconds: float
    transition_type: str = "cut"  # cut, dissolve, whip, flash, unknown
    confidence: float = 0.0


@dataclass
class PacingMetrics:
    """Quantitative pacing summary derived from scene cuts."""

    total_duration_seconds: float
    shot_count: int
    cuts_per_minute: float
    average_shot_seconds: float
    median_shot_seconds: float
    shortest_shot_seconds: float
    longest_shot_seconds: float


@dataclass
class StyleReport:
    """High-level editing-style report for a reference video."""

    summary: str
    camera_movement_notes: list[str] = field(default_factory=list)
    color_grading_notes: list[str] = field(default_factory=list)
    effects_notes: list[str] = field(default_factory=list)
    editing_patterns: list[str] = field(default_factory=list)


@dataclass
class AnalysisResult:
    """Complete output of an analysis pipeline run."""

    video_id: str
    status: str  # not_run, completed, failed
    pipeline_version: str = "0.1.0"
    frames: list[FrameSample] = field(default_factory=list)
    scenes: list[SceneCut] = field(default_factory=list)
    pacing: PacingMetrics | None = None
    style_report: StyleReport | None = None
    raw_metrics: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
