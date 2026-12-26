"""Abstract interfaces for the video reference analysis pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from analysis.models import FrameSample, PacingMetrics, SceneCut, StyleReport


class FrameExtractor(ABC):
    """Extracts sampled frames from a video asset using FFmpeg."""

    @abstractmethod
    def extract_frames(self, video_path: Path, output_dir: Path, fps: float = 1.0) -> list[FrameSample]:
        """Extract frames at the requested sampling rate and return their references."""


class SceneDetector(ABC):
    """Detects shot boundaries and transition types from a video or extracted frames."""

    @abstractmethod
    def detect_scenes(self, video_path: Path, frames: list[FrameSample]) -> list[SceneCut]:
        """Return ordered scene cuts with duration and transition metadata."""


class PacingAnalyzer(ABC):
    """Computes pacing statistics (cuts/min, shot duration distribution) from scenes."""

    @abstractmethod
    def analyze_pacing(self, scenes: list[SceneCut], total_duration_seconds: float) -> PacingMetrics:
        """Compute quantitative pacing metrics for the video."""


class StyleReportGenerator(ABC):
    """Synthesizes an editing-style report (camera movement, grading, effects, patterns)."""

    @abstractmethod
    def generate_report(
        self,
        video_metadata: dict[str, Any],
        scenes: list[SceneCut],
        pacing: PacingMetrics,
        frames: list[FrameSample],
    ) -> StyleReport:
        """Produce a structured StyleReport summarizing the reference video."""
