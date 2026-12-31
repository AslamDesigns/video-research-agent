"""Application configuration loaded from environment and local .env file."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Paths
_raw_library = os.getenv("LIBRARY_DIR", "library").strip() or "library"
LIBRARY_DIR = Path(_raw_library) if os.path.isabs(_raw_library) else BASE_DIR / _raw_library
ASSETS_DIR = LIBRARY_DIR / "assets"
COLLECTIONS_DIR = LIBRARY_DIR / "collections"
INDEX_PATH = LIBRARY_DIR / "index.json"

# Credentials
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()

# Server / App defaults
HOST = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
PORT = int(os.getenv("PORT", "5000"))
DEFAULT_TARGET_COUNT = int(os.getenv("DEFAULT_TARGET_COUNT", "50"))
MAX_SEARCH_RESULTS = int(os.getenv("MAX_SEARCH_RESULTS", "100"))

# External media binaries (resolved from PATH)
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "").strip() or shutil.which("ffmpeg") or "ffmpeg"
FFPROBE_BIN = os.getenv("FFPROBE_BIN", "").strip() or shutil.which("ffprobe") or "ffprobe"

# Optional yt-dlp authentication for platforms like Instagram that may require login
YTDLP_COOKIES_FILE = os.getenv("YTDLP_COOKIES_FILE", "").strip()
YTDLP_COOKIES_FROM_BROWSER = os.getenv("YTDLP_COOKIES_FROM_BROWSER", "").strip()


def ensure_library_dirs() -> None:
    """Create the structured library folders if they do not exist."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    COLLECTIONS_DIR.mkdir(parents=True, exist_ok=True)
