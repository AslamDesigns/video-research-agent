"""FFprobe-based media inspection for downloaded video assets."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from config import FFPROBE_BIN


def _parse_fps(rate_str: str | None) -> float | None:
    if not rate_str or rate_str == "0/0":
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            return round(num / den, 3) if den != 0 else None
        except ValueError:
            return None
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return None


def is_binary_available(binary: str) -> bool:
    """Return True if the given executable exists on disk or PATH."""
    p = Path(binary)
    if p.is_file():
        return True
    return shutil.which(binary) is not None


def probe_video(file_path: str | Path, ffprobe_bin: str = FFPROBE_BIN) -> dict[str, Any]:
    """Run ffprobe on a video file and return normalized technical metadata."""
    path = Path(file_path)
    if not path.is_file():
        return {"error": f"File not found: {path}"}

    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except FileNotFoundError:
        return {"error": f"ffprobe binary not found: {ffprobe_bin}"}
    except subprocess.TimeoutExpired:
        return {"error": "ffprobe timed out"}

    if proc.returncode != 0:
        return {"error": proc.stderr.strip() or f"ffprobe exited with code {proc.returncode}"}

    try:
        raw = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"error": f"Failed to parse ffprobe JSON: {exc}"}

    fmt = raw.get("format", {})
    streams = raw.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})

    def _to_float(val: Any) -> float | None:
        try:
            return round(float(val), 3)
        except (TypeError, ValueError):
            return None

    def _to_int(val: Any) -> int | None:
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    return {
        "file_size_bytes": _to_int(fmt.get("size")) or path.stat().st_size,
        "format_name": fmt.get("format_name"),
        "duration_seconds": _to_float(fmt.get("duration")),
        "bit_rate": _to_int(fmt.get("bit_rate")),
        "width": _to_int(video_stream.get("width")),
        "height": _to_int(video_stream.get("height")),
        "fps": _parse_fps(video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate")),
        "video_codec": video_stream.get("codec_name"),
        "pixel_format": video_stream.get("pix_fmt"),
        "audio_codec": audio_stream.get("codec_name"),
        "audio_sample_rate": _to_int(audio_stream.get("sample_rate")),
        "audio_channels": _to_int(audio_stream.get("channels")),
    }
