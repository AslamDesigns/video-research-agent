"""Local Video Research Agent — lightweight Flask web application."""

from __future__ import annotations

from flask import Flask, jsonify, render_template, request

from analysis import AnalysisPipeline
from config import DEFAULT_TARGET_COUNT, FFMPEG_BIN, FFPROBE_BIN, HOST, MAX_SEARCH_RESULTS, PORT
from downloader import DownloadManager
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


@app.get("/api/jobs/<job_id>")
def api_job_status(job_id: str):
    job = download_manager.get_job(job_id)
    if not job:
        return jsonify({"error": f"Job '{job_id}' not found."}), 404
    return jsonify(job)


@app.get("/api/library")
def api_library():
    return jsonify(store.summary())


@app.get("/api/analysis/capabilities")
def api_analysis_capabilities():
    return jsonify(analysis_pipeline.capabilities())


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
