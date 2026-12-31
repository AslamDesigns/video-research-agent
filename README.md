# Video Research Agent

A lightweight local web application for discovering, reviewing, authorizing, downloading, and organizing video references for research and editing workflows.

Built with **Python + Flask**, **YouTube Data API v3**, **yt-dlp**, and **FFmpeg / FFprobe** — no React, no external database server, and no Docker required.

## Two Ways to Collect Videos

1. **Bulk discovery & download (YouTube Data API v3):** Search a keyword and fetch up to **100 videos at once** (`search.list` pagination + batched `videos.list` enrichment), review them in the UI or filter via API/CLI, and batch-download them locally — no copy-pasting individual links one by one.
2. **Direct URL ingest (`yt-dlp`):** Paste one or more **Instagram Reels** (`/reel/`, `/p/`), TikTok, X, or YouTube URLs via `POST /api/ingest-url` or `ra_cli.py ingest`. Assets are stored in the same deduplicated `library/` with collision-safe IDs (`ig_<id>`, `tt_<id>`, `tw_<id>`, raw `<id>` for YouTube) and automatically probed with FFprobe.

## Features

- **Modular video discovery (`providers/`):** Bulk keyword discovery via YouTube Data API v3 (`search.list` pagination + batched `videos.list` enrichment). Designed around a `DiscoveryProvider` interface so additional platforms can be added later.
- **Direct URL ingest (`POST /api/ingest-url` & `ra_cli.py ingest`):** Ingest individual or batched URLs from Instagram, TikTok, X, YouTube, or any `yt-dlp`-supported site straight into the same library. Supports optional cookie auth (`YTDLP_COOKIES_FILE` / `YTDLP_COOKIES_FROM_BROWSER`) for login-gated links like Instagram Reels, and `--direct` CLI mode that works even when the Flask server is not running.
- **Review-before-download UI:** Browse thumbnails, titles, channels, durations, view counts, and YouTube links before selecting anything. Includes a configurable target count (default `50`) and quick-select helpers (`Select up to Target`, `Select New Only`, `Clear`).
- **Explicit authorization gate:** Downloads are blocked in both the UI and the backend (`403 AUTHORIZATION_REQUIRED`) until you confirm you own or have permission to download the selected videos. That attestation is recorded in each asset's metadata JSON.
- **Single-copy deduplicated library (`storage.py`):** Each video is physically stored once under `library/assets/<video_id>/`. Multiple keyword collections reference the same asset through `library/collections/<slug>/collection.json` instead of duplicating files on disk.
- **Live download progress (`downloader.py`):** Background `yt-dlp` worker with per-video status (`queued`, `downloading`, `probing`, `downloaded`, `linked`, `failed`), percentage, speed, and ETA.
- **FFmpeg / FFprobe media inspection (`media_probe.py`):** Automatically probes downloaded videos and saves resolution, FPS, duration, bit rate, codecs, pixel format, and audio details into `metadata.json`.
- **First-class analysis interface (`analysis/`):** Defines typed models and abstract interfaces for FFmpeg frame extraction, scene/transition detection, pacing analysis, and editing-style reports so concrete analyzers can plug straight into `metadata.json["analysis"]`.

## Project Structure

```text
├── app.py                   # Flask server and REST API endpoints
├── config.py                # Environment (.env) and path configuration
├── downloader.py            # yt-dlp background worker, URL metadata extractor, and cookie opts
├── media_probe.py           # FFprobe technical metadata inspection
├── ra_cli.py                # Direct CLI client (bulk search/batch + URL ingest with --direct mode)
├── storage.py               # Single-copy asset store and collection manifests
├── tests_verify.py          # Automated verification suite
├── requirements.txt         # Python dependencies
├── .env.example             # Environment variable template (no real secrets)
├── providers/               # Modular discovery provider layer
│   ├── __init__.py          # Provider registry
│   ├── base.py              # DiscoveryProvider ABC & DiscoveryResult model
│   └── youtube.py           # YouTube Data API v3 implementation
├── analysis/                # First-class future analysis module interface
│   ├── __init__.py
│   ├── base.py              # Stage interfaces (frames, scenes, pacing, report)
│   ├── models.py            # AnalysisResult & metric dataclasses
│   └── pipeline.py          # AnalysisPipeline orchestrator & JSON persistence
├── templates/
│   └── index.html           # Review, authorization, progress, and library UI
└── static/
    ├── app.js               # Client-side selection and progress polling
    └── styles.css           # Dark studio UI styling
```

### Runtime Library Layout (Git-ignored)

```text
library/
├── index.json               # Global asset catalog and collection index
├── assets/
│   └── <video_id>/
│       ├── video.mp4        # Single physical copy
│       ├── thumbnail.jpg    # Cached thumbnail
│       └── metadata.json    # Discovery + authorization + ffprobe + analysis slot
└── collections/
    └── <collection_slug>/
        └── collection.json  # References video IDs without duplicating files
```

## Requirements

- **Python** 3.11+
- **FFmpeg & FFprobe** installed and available on `PATH`
- **YouTube Data API v3 key** from Google Cloud Console (for live video discovery)

## Setup & Installation

### 1. Create a virtual environment and install dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

### 2. Configure credentials safely

Copy `.env.example` to `.env` and fill in your API key:

```powershell
Copy-Item .env.example .env
```

```env
YOUTUBE_API_KEY=your_youtube_data_api_v3_key_here
PORT=5000
DEFAULT_TARGET_COUNT=50
MAX_SEARCH_RESULTS=100
LIBRARY_DIR=library

# Optional: cookies for Instagram or other sites that block anonymous downloads
# YTDLP_COOKIES_FILE=cookies.txt
# YTDLP_COOKIES_FROM_BROWSER=chrome
```

> **Security:** Never commit `.env` or real API keys. `.gitignore` already excludes `.env`, `.env.*` (except `.env.example`), `.venv/`, and `library/`.

## Running the Application

```powershell
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Workflow
1. Enter a search keyword (e.g., `BMW M5 edits`), choose max results (up to `100`) and target count (e.g., `50`).
2. Review thumbnails and metadata; videos already in your local library are badged `In Library` and will be linked rather than re-downloaded.
3. Check the authorization confirmation box confirming you own or have permission to download the selected videos.
4. Click **Download / Add Selected** and monitor live progress.

### CLI Usage (`ra_cli.py`)

For terminal or AI-agent workflows without opening the browser:

```powershell
# Bulk YouTube keyword discovery & batch download (uses YouTube Data API v3)
.\.venv\Scripts\python.exe ra_cli.py batch "BMW M5 edits" --max 10 --target 5 --authorized --execute --wait

# Direct URL ingest for Instagram Reels / other yt-dlp links (works even if Flask is off)
.\.venv\Scripts\python.exe ra_cli.py ingest "https://www.instagram.com/reel/EXAMPLE/" --collection ig-reels --authorized --direct
```

## Running Tests

```powershell
.\.venv\Scripts\python.exe tests_verify.py
```

The test suite verifies discovery pagination, authorization enforcement, single-copy deduplication across collections, real FFmpeg/FFprobe inspection, and the pluggable `analysis/` pipeline interface using temporary directories (leaving `library/` clean).

## Current Limitations & Roadmap

- **Analysis pipeline implementations (planned):** The `analysis/` interfaces, data models, and metadata persistence are in place, but concrete implementations for FFmpeg frame extraction, scene/transition detection, pacing analysis, and editing-style reports are not yet implemented.
- **Additional discovery providers (planned):** Only YouTube Data API v3 is currently implemented for bulk keyword search; Instagram and other platforms are supported via direct URL ingest (`yt-dlp`).
- **Instagram login / rate limits:** Some Instagram Reels block unauthenticated requests or rate-limit downloads; configure `YTDLP_COOKIES_FILE` or `YTDLP_COOKIES_FROM_BROWSER` in `.env` if needed.
- **Live download testing:** Requires your own `YOUTUBE_API_KEY` in `.env` and explicit authorization for each video you download.

## Responsible Use

Use this tool only to download and archive videos that you own or have explicit permission to download, and follow the terms of service of YouTube and any other connected platform.
