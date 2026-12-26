"""Orchestrator interface for FFmpeg frame extraction, scene detection, pacing, and style reports."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analysis.base import FrameExtractor, PacingAnalyzer, SceneDetector, StyleReportGenerator
from analysis.models import AnalysisResult
from config import FFMPEG_BIN
from media_probe import is_binary_available


class AnalysisPipeline:
    """First-class pipeline orchestrating reference video analysis.

    Concrete implementations for each stage (FFmpeg frame extraction,
    scene/transition detection, pacing analysis, and editing-style reporting)
    can be plugged in independently without changing callers or metadata schemas.
    """

    version = "0.1.0"

    def __init__(
        self,
        frame_extractor: FrameExtractor | None = None,
        scene_detector: SceneDetector | None = None,
        pacing_analyzer: PacingAnalyzer | None = None,
        report_generator: StyleReportGenerator | None = None,
        ffmpeg_bin: str = FFMPEG_BIN,
    ) -> None:
        self.frame_extractor = frame_extractor
        self.scene_detector = scene_detector
        self.pacing_analyzer = pacing_analyzer
        self.report_generator = report_generator
        self.ffmpeg_bin = ffmpeg_bin

    def capabilities(self) -> dict[str, Any]:
        """Report which analysis stages are currently wired and ready."""
        return {
            "pipeline_version": self.version,
            "ffmpeg_available": is_binary_available(self.ffmpeg_bin),
            "stages": {
                "frame_extraction": self.frame_extractor is not None,
                "scene_detection": self.scene_detector is not None,
                "pacing_analysis": self.pacing_analyzer is not None,
                "style_report": self.report_generator is not None,
            },
            "ready": all(
                [
                    is_binary_available(self.ffmpeg_bin),
                    self.frame_extractor is not None,
                    self.scene_detector is not None,
                    self.pacing_analyzer is not None,
                    self.report_generator is not None,
                ]
            ),
        }

    def analyze(self, video_metadata: dict[str, Any], work_dir: Path, sample_fps: float = 1.0) -> AnalysisResult:
        """Execute all configured stages and return a structured AnalysisResult."""
        video_id = str(video_metadata.get("video_id", "unknown"))
        if not self.capabilities()["ready"]:
            return AnalysisResult(
                video_id=video_id,
                status="not_run",
                pipeline_version=self.version,
                error="Analysis pipeline interface is ready, but concrete stage implementations are not yet attached.",
            )

        video_path = Path(video_metadata["files"]["video_file"])
        duration = float(
            (video_metadata.get("media_info") or {}).get("duration_seconds")
            or video_metadata.get("duration_seconds")
            or 0.0
        )

        frames_dir = work_dir / "frames"
        frames = self.frame_extractor.extract_frames(video_path, frames_dir, fps=sample_fps)  # type: ignore[union-attr]
        scenes = self.scene_detector.detect_scenes(video_path, frames)  # type: ignore[union-attr]
        pacing = self.pacing_analyzer.analyze_pacing(scenes, duration)  # type: ignore[union-attr]
        report = self.report_generator.generate_report(video_metadata, scenes, pacing, frames)  # type: ignore[union-attr]

        return AnalysisResult(
            video_id=video_id,
            status="completed",
            pipeline_version=self.version,
            frames=frames,
            scenes=scenes,
            pacing=pacing,
            style_report=report,
        )


def write_analysis_to_metadata(metadata_path: Path, result: AnalysisResult) -> None:
    """Persist an AnalysisResult into the asset's canonical metadata.json."""
    with metadata_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)

    data["analysis"] = {
        "status": result.status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "report": result.to_dict(),
    }

    tmp = metadata_path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, metadata_path)
