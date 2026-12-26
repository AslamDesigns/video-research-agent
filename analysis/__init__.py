"""First-class reference video analysis package."""

from analysis.base import FrameExtractor, PacingAnalyzer, SceneDetector, StyleReportGenerator
from analysis.models import AnalysisResult, FrameSample, PacingMetrics, SceneCut, StyleReport
from analysis.pipeline import AnalysisPipeline, write_analysis_to_metadata

__all__ = [
    "AnalysisPipeline",
    "AnalysisResult",
    "FrameExtractor",
    "FrameSample",
    "PacingAnalyzer",
    "PacingMetrics",
    "SceneCut",
    "SceneDetector",
    "StyleReport",
    "StyleReportGenerator",
    "write_analysis_to_metadata",
]
