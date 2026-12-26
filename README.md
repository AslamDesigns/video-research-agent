# Video Research Agent

A lightweight local web application for discovering, reviewing, authorizing, downloading, and organizing video references for research and editing workflows.

Built with **Python + Flask**, **YouTube Data API v3**, **yt-dlp**, and **FFmpeg / FFprobe** — no React, no external database server, and no Docker required.

## Features

- **Modular video discovery (`providers/`):** Search up to 100 videos per keyword using the YouTube Data API v3 (`search.list` pagination + batched `videos.list` enrichment). Designed around a `DiscoveryProvider` interface so additional platforms can be added later.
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
├── downloader.py            # yt-dlp background worker and progress tracking
├── media_probe.py           # FFprobe technical metadata inspection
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

## Running Tests

```powershell
.\.venv\Scripts\python.exe tests_verify.py
```

The test suite verifies discovery pagination, authorization enforcement, single-copy deduplication across collections, real FFmpeg/FFprobe inspection, and the pluggable `analysis/` pipeline interface using temporary directories (leaving `library/` clean).

## Current Limitations & Roadmap

- **Analysis pipeline implementations (planned):** The `analysis/` interfaces, data models, and metadata persistence are in place, but concrete implementations for FFmpeg frame extraction, scene/transition detection, pacing analysis, and editing-style reports are not yet implemented.
- **Additional discovery providers (planned):** Only YouTube Data API v3 is currently implemented; the provider registry is ready for future platforms.
- **Live download testing:** Requires your own `YOUTUBE_API_KEY` in `.env` and explicit authorization for each video you download.

## Responsible Use

Use this tool only to download and archive videos that you own or have explicit permission to download, and follow the terms of service of YouTube and any other connected platform.
