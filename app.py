"""Local Video Research Agent — lightweight Flask web application."""

from __future__ import annotations

from flask import Flask, jsonify, render_template, request

from analysis import AnalysisPipeline
from config import DEFAULT_TARGET_COUNT, FFMPEG_BIN, FFPROBE_BIN, HOST, MAX_SEARCH_RESULTS, PORT
from downloader import DownloadManager, extract_url_metadata
from media_probe import is_binary_available
from providers import ProviderConfigError, ProviderError, get_provider, list_providers
from storage import default_store

app = Flask(__name__)
store = default_store()
download_manager = DownloadManager(store)
analysis_pipeline = AnalysisPipeline()


@app.get("/")
def index():
    return render_template("index.html", default_target=DEFAULT_TARGET_COUNT)


@app.get("/api/status")
def api_status():
    summary = store.summary()
    return jsonify(
        {
            "providers": list_providers(),
            "ffmpeg_available": is_binary_available(FFMPEG_BIN),
            "ffprobe_available": is_binary_available(FFPROBE_BIN),
            "asset_count": summary["total_assets"],
            "collection_count": len(summary["collections"]),
            "analysis": analysis_pipeline.capabilities(),
        }
    )


@app.get("/api/search")
def api_search():
    query = request.args.get("q", "").strip()
    provider_name = request.args.get("provider", "youtube").strip()
    if not query:
        return jsonify({"error": "Query parameter 'q' is required."}), 400

    try:
        max_results = int(request.args.get("max_results", MAX_SEARCH_RESULTS))
    except ValueError:
        max_results = MAX_SEARCH_RESULTS
    max_results = max(1, min(max_results, 100))

    try:
        provider = get_provider(provider_name)
        results = provider.search(query, max_results=max_results)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 400
    except ProviderConfigError as exc:
        return jsonify({"error": str(exc), "code": "PROVIDER_NOT_CONFIGURED"}), 400
    except ProviderError as exc:
        return jsonify({"error": str(exc), "code": "PROVIDER_ERROR"}), 502
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    serialized = store.annotate_results([r.to_dict() for r in results])
    return jsonify(
        {
            "query": query,
            "provider": provider.name,
            "count": len(serialized),
            "results": serialized,
        }
    )


@app.post("/api/download")
def api_download():
    payload = request.get_json(silent=True) or {}
    authorized = bool(payload.get("authorized"))
    query = str(payload.get("query", "")).strip()
    collection_name = str(payload.get("collection_name", query)).strip()
    videos = payload.get("videos") or []

    if not isinstance(videos, list):
        return jsonify({"error": "'videos' must be a list."}), 400

    try:
        job = download_manager.start_job(
            videos=videos,
            collection_name=collection_name,
            query=query,
            authorized=authorized,
        )
    except PermissionError as exc:
        return jsonify({"error": str(exc), "code": "AUTHORIZATION_REQUIRED"}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(job), 202


@app.get("/api/jobs")
def api_jobs():
    jobs = download_manager.list_jobs()
    return jsonify({"count": len(jobs), "jobs": jobs})


@app.get("/api/jobs/<job_id>")
def api_job_status(job_id: str):
    job = download_manager.get_job(job_id)
    if not job:
        return jsonify({"error": f"Job '{job_id}' not found."}), 404
    return jsonify(job)


def _filter_results(
    results: list[dict],
    min_duration: int | None = None,
    max_duration: int | None = None,
    new_only: bool = False,
) -> list[dict]:
    out = []
    for item in results:
        dur = int(item.get("duration_seconds") or 0)
        if min_duration is not None and dur < min_duration:
            continue
        if max_duration is not None and dur > max_duration:
            continue
        if new_only and item.get("already_in_library"):
            continue
        out.append(item)
    return out


@app.post("/api/search-and-download")
def api_search_and_download():
    """Automation endpoint: search, optionally filter, preview (dry_run) or start authorized batch download."""
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("q") or payload.get("query") or "").strip()
    if not query:
        return jsonify({"error": "Field 'q' (or 'query') is required."}), 400

    provider_name = str(payload.get("provider", "youtube")).strip()
    collection_name = str(payload.get("collection_name") or query).strip()
    authorized = bool(payload.get("authorized", False))
    dry_run = bool(payload.get("dry_run", True))
    new_only = bool(payload.get("new_only", False))

    try:
        max_results = max(1, min(int(payload.get("max_results", 10)), 100))
    except (TypeError, ValueError):
        max_results = 10
    try:
        target_count = max(1, min(int(payload.get("target_count", 5)), 100))
    except (TypeError, ValueError):
        target_count = 5

    min_dur = payload.get("min_duration")
    max_dur = payload.get("max_duration")
    min_duration = int(min_dur) if min_dur is not None and str(min_dur) != "" else None
    max_duration = int(max_dur) if max_dur is not None and str(max_dur) != "" else None

    try:
        provider = get_provider(provider_name)
        results = provider.search(query, max_results=max_results)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 400
    except ProviderConfigError as exc:
        return jsonify({"error": str(exc), "code": "PROVIDER_NOT_CONFIGURED"}), 400
    except ProviderError as exc:
        return jsonify({"error": str(exc), "code": "PROVIDER_ERROR"}), 502
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    annotated = store.annotate_results([r.to_dict() for r in results])
    filtered = _filter_results(annotated, min_duration=min_duration, max_duration=max_duration, new_only=new_only)
    selected = filtered[:target_count]

    if dry_run:
        return jsonify(
            {
                "mode": "dry_run",
                "query": query,
                "provider": provider.name,
                "collection_name": collection_name,
                "total_found": len(annotated),
                "total_after_filter": len(filtered),
                "selected_count": len(selected),
                "selected": selected,
            }
        )

    try:
        job = download_manager.start_job(
            videos=selected,
            collection_name=collection_name,
            query=query,
            authorized=authorized,
        )
    except PermissionError as exc:
        return jsonify({"error": str(exc), "code": "AUTHORIZATION_REQUIRED", "selected_count": len(selected)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            "mode": "download_started",
            "total_found": len(annotated),
            "total_after_filter": len(filtered),
            "selected_count": len(selected),
            "job": job,
        }
    ), 202


@app.post("/api/ingest-url")
def api_ingest_url():
    """Direct URL ingest for Instagram Reels, TikTok, X, YouTube, or any yt-dlp-supported link."""
    payload = request.get_json(silent=True) or {}
    raw_urls = payload.get("urls")
    if raw_urls is None:
        single = str(payload.get("url") or "").strip()
        raw_urls = [single] if single else []
    if not isinstance(raw_urls, list):
        return jsonify({"error": "'urls' must be a list of URL strings."}), 400

    urls = [str(u).strip() for u in raw_urls if str(u).strip()]
    if not urls:
        return jsonify({"error": "Provide 'url' or a non-empty 'urls' list."}), 400

    authorized = bool(payload.get("authorized", False))
    dry_run = bool(payload.get("dry_run", False))
    collection_name = str(payload.get("collection_name") or "").strip()

    if not dry_run and not authorized:
        return jsonify(
            {
                "error": "Authorization confirmation is required before downloading.",
                "code": "AUTHORIZATION_REQUIRED",
            }
        ), 403

    videos: list[dict] = []
    errors: list[dict] = []
    for u in urls:
        try:
            videos.append(extract_url_metadata(u))
        except Exception as exc:
            errors.append({"url": u, "error": str(exc)})

    annotated = store.annotate_results(videos)
    if dry_run or not annotated:
        status_code = 200 if dry_run else 400
        return jsonify(
            {
                "mode": "dry_run" if dry_run else "failed",
                "extracted_count": len(annotated),
                "error_count": len(errors),
                "videos": annotated,
                "errors": errors,
            }
        ), status_code

    default_col = collection_name or f"{annotated[0].get('provider', 'url')}-refs"
    try:
        job = download_manager.start_job(
            videos=annotated,
            collection_name=default_col,
            query=", ".join(urls),
            authorized=authorized,
        )
    except PermissionError as exc:
        return jsonify({"error": str(exc), "code": "AUTHORIZATION_REQUIRED"}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            "mode": "download_started",
            "collection_name": default_col,
            "extracted_count": len(annotated),
            "error_count": len(errors),
            "errors": errors,
            "videos": annotated,
            "job": job,
        }
    ), 202


@app.get("/api/library")
def api_library():
    return jsonify(store.summary())


@app.get("/api/library/assets/<video_id>")
def api_library_asset(video_id: str):
    import json
    from pathlib import Path

    entry = store.get_asset_entry(video_id)
    if not entry:
        return jsonify({"error": f"Asset '{video_id}' not found."}), 404
    meta_path = Path(entry.get("metadata_file", ""))
    if meta_path.is_file():
        with meta_path.open("r", encoding="utf-8") as fh:
            return jsonify(json.load(fh))
    return jsonify(entry)


@app.get("/api/library/collections/<slug>")
def api_library_collection(slug: str):
    import json
    from pathlib import Path

    summary = store.summary()
    col = next((c for c in summary["collections"] if c["slug"] == slug), None)
    if not col:
        return jsonify({"error": f"Collection '{slug}' not found."}), 404
    asset_map = {a["video_id"]: a for a in summary["assets"]}
    resolved = [asset_map[vid] for vid in col.get("video_ids", []) if vid in asset_map]
    return jsonify({**col, "assets": resolved})


@app.get("/api/analysis/capabilities")
def api_analysis_capabilities():
    return jsonify(analysis_pipeline.capabilities())


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
