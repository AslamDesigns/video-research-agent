"""Direct CLI client for the Video Research Agent Flask API (no browser required).

Examples:
  python ra_cli.py status
  python ra_cli.py search "Porsche GT3 RS edits" --max 10
  python ra_cli.py batch "Ferrari F40 cinematic" --max 10 --target 5 --min-dur 10 --max-dur 240 --new-only
  python ra_cli.py batch "Ferrari F40 cinematic" --target 5 --authorized --wait
  python ra_cli.py jobs
  python ra_cli.py library --collection porsche-gt3-rs-edits
  python ra_cli.py asset P7PcOMHXemc
  python ra_cli.py ingest "https://www.instagram.com/reel/EXAMPLE/" --collection ig-reels --authorized --direct
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_BASE = "http://127.0.0.1:5000"


def _req(base: str, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    url = base.rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": raw}
        return exc.code, payload


def _ingest_direct(urls: list[str], collection: str, authorized: bool, dry_run: bool) -> tuple[int, dict[str, Any]]:
    """Ingest URLs directly into the local library without needing the Flask server running."""
    from downloader import DownloadManager, extract_url_metadata
    from storage import default_store

    if not dry_run and not authorized:
        return 403, {
            "error": "Authorization confirmation is required before downloading.",
            "code": "AUTHORIZATION_REQUIRED",
        }

    store = default_store()
    videos: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for u in urls:
        try:
            videos.append(extract_url_metadata(u))
        except Exception as exc:
            errors.append({"url": u, "error": str(exc)})

    annotated = store.annotate_results(videos)
    if dry_run or not annotated:
        return (200 if dry_run else 400), {
            "mode": "dry_run" if dry_run else "failed",
            "extracted_count": len(annotated),
            "error_count": len(errors),
            "videos": annotated,
            "errors": errors,
        }

    default_col = (collection or "").strip() or f"{annotated[0].get('provider', 'url')}-refs"
    dm = DownloadManager(store)
    job = dm.start_job(
        videos=annotated,
        collection_name=default_col,
        query=", ".join(urls),
        authorized=authorized,
    )
    while True:
        current = dm.get_job(job["job_id"])
        if not current or current.get("status") == "completed":
            job = current or job
            break
        time.sleep(0.5)

    # Attach resolved local file paths for immediate agent/CLI consumption.
    assets: list[dict[str, Any]] = []
    for item in job.get("items", []):
        entry = store.get_asset_entry(item["video_id"])
        if entry:
            assets.append(entry)

    return 200, {
        "mode": "direct_completed",
        "collection_name": default_col,
        "extracted_count": len(annotated),
        "error_count": len(errors),
        "errors": errors,
        "job": job,
        "assets": assets,
    }


def _wait_job(base: str, job_id: str, poll: float = 1.5) -> dict[str, Any]:
    while True:
        code, job = _req(base, "GET", f"/api/jobs/{job_id}")
        if code != 200:
            return job
        status = job.get("status")
        pct = job.get("overall_percent", 0.0)
        print(
            f"[job {job_id}] {status} | {pct}% | done={job.get('completed')}/{job.get('total')} "
            f"(dl={job.get('downloaded')}, linked={job.get('linked')}, failed={job.get('failed')})",
            file=sys.stderr,
        )
        if status == "completed":
            return job
        time.sleep(poll)


def main() -> int:
    p = argparse.ArgumentParser(description="CLI client for Video Research Agent API")
    p.add_argument("--base", default=DEFAULT_BASE, help="Flask server base URL")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Get API, FFmpeg, and library status")

    ps = sub.add_parser("search", help="Search videos via /api/search")
    ps.add_argument("query")
    ps.add_argument("--provider", default="youtube")
    ps.add_argument("--max", dest="max_results", type=int, default=10)

    pb = sub.add_parser("batch", help="Search + filter + preview (dry-run) or authorized download")
    pb.add_argument("query")
    pb.add_argument("--provider", default="youtube")
    pb.add_argument("--collection", default="")
    pb.add_argument("--max", dest="max_results", type=int, default=10)
    pb.add_argument("--target", dest="target_count", type=int, default=5)
    pb.add_argument("--min-dur", type=int, default=None)
    pb.add_argument("--max-dur", type=int, default=None)
    pb.add_argument("--new-only", action="store_true")
    pb.add_argument("--authorized", action="store_true", help="Confirm ownership/permission to download")
    pb.add_argument("--execute", action="store_true", help="Actually start download instead of dry_run")
    pb.add_argument("--wait", action="store_true", help="Poll job until completed")

    pj = sub.add_parser("jobs", help="List all jobs or inspect one job_id")
    pj.add_argument("job_id", nargs="?")

    pl = sub.add_parser("library", help="Inspect full library or one collection slug")
    pl.add_argument("--collection", default="")

    pa = sub.add_parser("asset", help="Inspect canonical metadata.json for one video_id")
    pa.add_argument("video_id")

    pi = sub.add_parser("ingest", help="Download or preview direct URLs (Instagram Reels, TikTok, YouTube, etc.)")
    pi.add_argument("urls", nargs="+", help="One or more video URLs")
    pi.add_argument("--collection", default="", help="Collection name (default: <provider>-refs)")
    pi.add_argument("--authorized", action="store_true", help="Confirm ownership/permission to download")
    pi.add_argument("--dry-run", action="store_true", help="Extract metadata only without downloading")
    pi.add_argument("--direct", action="store_true", help="Run locally into library/ without requiring Flask server")
    pi.add_argument("--wait", action="store_true", help="Poll job until completed (when using Flask server)")

    args = p.parse_args()

    if args.cmd == "status":
        code, data = _req(args.base, "GET", "/api/status")
    elif args.cmd == "search":
        qs = urllib.parse.urlencode({"q": args.query, "provider": args.provider, "max_results": args.max_results})
        code, data = _req(args.base, "GET", f"/api/search?{qs}")
    elif args.cmd == "batch":
        body = {
            "q": args.query,
            "provider": args.provider,
            "collection_name": args.collection or args.query,
            "max_results": args.max_results,
            "target_count": args.target_count,
            "min_duration": args.min_dur,
            "max_duration": args.max_dur,
            "new_only": args.new_only,
            "authorized": args.authorized,
            "dry_run": not args.execute,
        }
        code, data = _req(args.base, "POST", "/api/search-and-download", body)
        if args.wait and code == 202 and "job" in data:
            data["job"] = _wait_job(args.base, data["job"]["job_id"])
    elif args.cmd == "jobs":
        path = f"/api/jobs/{args.job_id}" if args.job_id else "/api/jobs"
        code, data = _req(args.base, "GET", path)
    elif args.cmd == "library":
        path = f"/api/library/collections/{args.collection}" if args.collection else "/api/library"
        code, data = _req(args.base, "GET", path)
    elif args.cmd == "asset":
        code, data = _req(args.base, "GET", f"/api/library/assets/{args.video_id}")
    elif args.cmd == "ingest":
        if args.direct:
            code, data = _ingest_direct(args.urls, args.collection, args.authorized, args.dry_run)
        else:
            body = {
                "urls": args.urls,
                "collection_name": args.collection,
                "authorized": args.authorized,
                "dry_run": args.dry_run,
            }
            try:
                code, data = _req(args.base, "POST", "/api/ingest-url", body)
                if args.wait and code == 202 and "job" in data:
                    data["job"] = _wait_job(args.base, data["job"]["job_id"])
            except (urllib.error.URLError, ConnectionRefusedError, OSError):
                print("[ra_cli] Flask server unreachable; falling back to --direct mode.", file=sys.stderr)
                code, data = _ingest_direct(args.urls, args.collection, args.authorized, args.dry_run)
    else:
        return 2

    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0 if 200 <= code < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
