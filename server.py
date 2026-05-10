"""Day 8. Local Flask server for the Personal Finance Categoriser.

Bound to 127.0.0.1:1008 by default. Day-N port = 1000 + N.

Routes:
  GET  /                            renders index.html, sets CSRF cookie
  POST /api/analyse                 upload or sample, returns analysis JSON
  POST /api/override                user-level category fix on a cached run
  GET  /api/runs                    cost-log entries with cached flag
  GET  /api/runs/<id>               re-open a cached run
  GET  /api/status                  env + samples + cost log summary
  GET  /api/download/<filename>     serves a file from outputs/
  GET  /api/charts/<run_id>/<name>  serves a chart PNG
  POST /api/shutdown                debug-only clean stop
  GET  /favicon.ico
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import secrets
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cost_log import CostLog
from flask import Flask, abort, jsonify, make_response, render_template, request, send_file
from pipeline import analyse
from run_cache import RunCache
from statement_schema import StatementParseError
from werkzeug.utils import safe_join, secure_filename

from shared.config import DEEPSEEK_API_KEY

HERE = Path(__file__).resolve().parent
SAMPLE_DIR = HERE / "sample_data"
OUTPUTS = HERE / "outputs"
CHART_OUTPUTS = OUTPUTS / "charts"
UPLOADS = HERE / "uploads"
LOGS = HERE / "logs"

SAMPLES: dict[str, dict] = {
    "typical": {
        "filename": "sample_typical.csv",
        "label": "Typical month. Salary, rent, groceries, transport, a few subscriptions. Generic CSV.",
    },
    "saver": {
        "filename": "sample_saver.csv",
        "label": "High earner saving aggressively. Big ISA transfer, pension top-up. Monzo format.",
    },
    "ambiguous": {
        "filename": "sample_ambiguous.csv",
        "label": "Lots of weird Amazon and PayPal merchants. Tests the AI batch fallback. Generic.",
    },
}

MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB cap; CSVs are tiny but PDFs can be larger
ALLOWED_EXTS = {".csv", ".pdf"}
CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"

app = Flask(
    __name__,
    template_folder=str(HERE / "templates"),
    static_folder=str(HERE / "static"),
)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

_analyse_lock = threading.Lock()
_cost_log = CostLog(OUTPUTS / "runs.jsonl")
_run_cache = RunCache(OUTPUTS / "runs")


# ---- Logging ---------------------------------------------------------

LOGS.mkdir(parents=True, exist_ok=True)
_handler = logging.handlers.RotatingFileHandler(
    LOGS / "server.log", maxBytes=512_000, backupCount=3, encoding="utf-8",
)
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler, logging.StreamHandler()])
log = logging.getLogger("day08.server")


# ---- helpers ---------------------------------------------------------

def _env_key_ok() -> bool:
    return bool(DEEPSEEK_API_KEY) and not DEEPSEEK_API_KEY.startswith("sk-placeholder")


def _ensure_csrf_cookie(resp):
    if not request.cookies.get(CSRF_COOKIE_NAME):
        resp.set_cookie(
            CSRF_COOKIE_NAME, secrets.token_urlsafe(24),
            samesite="Strict", httponly=False, secure=False, max_age=24 * 3600,
        )
    return resp


def _csrf_check() -> bool:
    cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
    header = request.headers.get(CSRF_HEADER_NAME, "")
    return bool(cookie) and secrets.compare_digest(cookie, header)


def _samples_for_template():
    out = []
    for sid, meta in SAMPLES.items():
        if (SAMPLE_DIR / meta["filename"]).exists():
            out.append({"id": sid, "filename": meta["filename"], "label": meta["label"]})
    return out


def _cost_log_dict() -> dict:
    s = _cost_log.summary()
    return {
        "runs": s.runs, "cost_usd_total": s.cost_usd_total,
        "rows_total": s.rows_total, "last_run_at": s.last_run_at,
        "cost_usd_30d": s.cost_usd_30d, "runs_30d": s.runs_30d,
    }


def _scrub_error(exc: Exception) -> str:
    """Strip absolute paths and keys from exception text."""
    raw = f"{type(exc).__name__}: {exc}".replace("\\", "/")
    import re
    raw = re.sub(r"sk-[a-zA-Z0-9_\-]{8,}", "sk-[redacted]", raw)
    raw = re.sub(r"[A-Za-z]:/[^\s]+", "[path]", raw)
    return raw[:300]


# ---- Routes ----------------------------------------------------------

@app.route("/")
def index():
    resp = make_response(render_template(
        "index.html",
        env_key_ok=_env_key_ok(),
        samples=_samples_for_template(),
        max_upload_mb=MAX_UPLOAD_BYTES // (1024 * 1024),
    ))
    return _ensure_csrf_cookie(resp)


@app.route("/api/status")
def api_status():
    return jsonify(
        env_key_ok=_env_key_ok(),
        samples=_samples_for_template(),
        max_upload_mb=MAX_UPLOAD_BYTES // (1024 * 1024),
        cost_log=_cost_log_dict(),
    )


@app.route("/api/runs")
def api_runs_list():
    entries = _cost_log.entries(limit=200)
    out = []
    for e in entries:
        eid = e.get("id")
        cached = bool(eid) and (_run_cache.root / f"{eid}.json").is_file()
        out.append({**e, "cached": cached})
    return jsonify(entries=out, summary=_cost_log_dict())


@app.route("/api/runs/<run_id>")
def api_run_get(run_id: str):
    if not run_id or len(run_id) > 64 or not run_id.replace("-", "").replace("_", "").isalnum():
        return jsonify(error="Invalid run id."), 400
    payload = _run_cache.get(run_id)
    if payload is None:
        return jsonify(error="Run not cached."), 404
    return jsonify(payload)


@app.route("/api/analyse", methods=["POST"])
def api_analyse():
    """Run the categoriser against either an uploaded CSV or a bundled sample."""
    if not _csrf_check():
        return jsonify(error="CSRF token missing or invalid."), 403
    if not _analyse_lock.acquire(blocking=False):
        return jsonify(error="Another analysis is already running. Wait for it to finish."), 429

    started = time.time()
    try:
        sample_id = (request.form.get("sample_id") or "").strip()
        skip_ai = request.form.get("skip_ai") == "true"
        account_label = (request.form.get("account_label") or "").strip() or None

        csv_bytes: bytes
        source_filename: str

        if sample_id:
            meta = SAMPLES.get(sample_id)
            if not meta:
                return jsonify(error=f"Unknown sample: {sample_id}"), 400
            sample_path = SAMPLE_DIR / meta["filename"]
            if not sample_path.is_file():
                return jsonify(error=f"Sample file missing: {meta['filename']}"), 404
            csv_bytes = sample_path.read_bytes()
            source_filename = meta["filename"]
        else:
            f = request.files.get("file")
            if f is None or not f.filename:
                return jsonify(error="No file uploaded and no sample selected."), 400
            ext = Path(f.filename).suffix.lower()
            if ext not in ALLOWED_EXTS:
                return jsonify(error=f"File type not allowed: {ext}. Upload a .csv or .pdf."), 400
            csv_bytes = f.read()
            if not csv_bytes:
                return jsonify(error="Uploaded file is empty."), 400
            source_filename = secure_filename(f.filename) or "statement.csv"

        try:
            result = analyse(
                csv_bytes,
                source_filename=source_filename,
                account_label=account_label,
                skip_ai=skip_ai,
            )
        except StatementParseError as e:
            return jsonify(error=str(e)), 422
        except Exception as e:
            log.exception("analyse failed")
            return jsonify(error=f"Internal error: {_scrub_error(e)}"), 500

        # persist run
        payload = result.to_dict()
        try:
            _run_cache.save(result.run_id, payload)
        except Exception:
            log.exception("run cache save failed")

        # cost log
        try:
            _cost_log.append(
                account_label=result.statement.metadata.account_label,
                period_label=result.statement.metadata.period_end.isoformat(),
                rows=result.statement.metadata.transaction_count,
                cost_usd=result.categorise.ai_cost_usd,
                model=result.categorise.ai_model or ("rules-only" if skip_ai else "no-ai"),
                skipped=skip_ai,
                elapsed_ms=result.elapsed_ms,
                source_filename=source_filename,
                total_outflow=result.headline.total_outflow,
                savings_rate=result.headline.savings_rate,
                ai_categorised=result.categorise.ai_count,
            )
        except Exception:
            log.exception("cost log write failed")

        return jsonify(payload)
    finally:
        try:
            _analyse_lock.release()
        except RuntimeError:
            pass


@app.route("/api/override", methods=["POST"])
def api_override():
    """Apply a category override to a cached run.

    Updates every transaction whose merchant matches and rewrites the
    cached payload (and the buckets) so the UI stays in sync after a
    page refresh.
    """
    if not _csrf_check():
        return jsonify(error="CSRF token missing or invalid."), 403
    run_id = (request.form.get("run_id") or "").strip()
    merchant = (request.form.get("merchant") or "").strip()
    category = (request.form.get("category") or "").strip()
    if not run_id or not merchant or not category:
        return jsonify(error="run_id, merchant, and category are all required."), 400
    payload = _run_cache.get(run_id)
    if payload is None:
        return jsonify(error="Run not cached."), 404

    # Mutate in place. We keep this all dict-based since the cached
    # payload is JSON; no need to round-trip through the dataclasses.
    n = 0
    for t in payload.get("transactions", []):
        if t.get("merchant") == merchant:
            t["category"] = category
            t["category_source"] = "user"
            t["confidence"] = 1.0
            n += 1
    if n == 0:
        return jsonify(updated=0, reason="No transactions match that merchant."), 200

    # Recompute buckets from the mutated transactions.
    buckets: dict[str, dict] = {}
    for t in payload.get("transactions", []):
        cat = t.get("category", "Uncategorised")
        b = buckets.setdefault(cat, {
            "category": cat, "transaction_count": 0,
            "outflow_total": 0.0, "inflow_total": 0.0, "net": 0.0,
        })
        b["transaction_count"] += 1
        amt = float(t.get("amount", 0.0))
        if amt > 0:
            b["outflow_total"] += amt
        else:
            b["inflow_total"] += -amt
    for b in buckets.values():
        b["outflow_total"] = round(b["outflow_total"], 2)
        b["inflow_total"] = round(b["inflow_total"], 2)
        b["net"] = round(b["outflow_total"] - b["inflow_total"], 2)
    payload["buckets"] = list(buckets.values())

    try:
        _run_cache.save(run_id, payload)
    except Exception:
        log.exception("override save failed")
        return jsonify(error="Could not save override."), 500
    return jsonify(updated=n, run_id=run_id, buckets=payload["buckets"])


@app.route("/api/charts/<run_id>/<name>")
def api_chart(run_id: str, name: str):
    """Serve a chart PNG by run id."""
    if not run_id.replace("-", "").replace("_", "").isalnum():
        abort(400)
    if name not in ("pie.png", "trend.png"):
        abort(400)
    safe = safe_join(str(CHART_OUTPUTS), run_id, name)
    if not safe or not Path(safe).is_file():
        abort(404)
    return send_file(safe, mimetype="image/png")


@app.route("/api/download/<filename>")
def api_download(filename: str):
    safe = safe_join(str(OUTPUTS), secure_filename(filename))
    if not safe or not Path(safe).is_file():
        abort(404)
    return send_file(safe, as_attachment=True)


@app.errorhandler(413)
def too_large(_e):
    return jsonify(
        error=f"Upload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB cap."
    ), 413


@app.route("/api/shutdown", methods=["POST"])
def api_shutdown():
    if not (app.debug or os.getenv("DAY08_ALLOW_SHUTDOWN") == "1"):
        return jsonify(error="Shutdown is disabled."), 403
    func = request.environ.get("werkzeug.server.shutdown")
    if func is None:
        # Werkzeug 3 removed the older shutdown hook; raise SystemExit instead.
        os._exit(0)
    func()
    return jsonify(stopped=True)


@app.route("/favicon.ico")
def favicon():
    p = HERE / "static" / "favicon.svg"
    if p.is_file():
        return send_file(p)
    return ("", 204)


# ---- Entry -----------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.getenv("DAY08_PORT", "1008")))
    p.add_argument("--debug", action="store_true")
    args = p.parse_args(argv)

    log.info("Day 8 categoriser starting on http://%s:%s", args.host, args.port)
    app.run(host=args.host, port=args.port, debug=args.debug, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
