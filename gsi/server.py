"""Standard-library HTTP server and JSON/CSV API for the GSI dashboard."""
from __future__ import annotations

import json
import math
import os
import traceback
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from . import APP_NAME, __version__, archive, chart_api, db
from .config import load_configs, public_config
from .context import SOURCE_REGISTER, get_context
from .dashboard import LIMITATIONS, build_dashboard, build_history_rows, get_snapshot_detail
from .evidence import compute_evidence
from .export import history_json_payload, rows_to_csv
from .marketdata.base import MarketDataError
from .marketdata.candles import DEFAULT_MAX_SOURCE_AGE_SECONDS
from .marketdata.gold_api import GoldApiSnapshotProvider
from .pipeline import load_project_configs
from .timeutil import format_utc, now_utc, parse_utc

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
)


class AppContext:
    def __init__(
        self,
        root: Path,
        mode: str,
        configs: list[dict[str, Any]],
        context_fetchers=None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.root = Path(root)
        self.mode = mode
        self.configs = configs
        self.paths = db.paths_for_mode(root, mode)
        self.context_fetchers = context_fetchers
        self.now_fn = now_fn or now_utc
        self.web_dir = self.root / "web"
        limits = []
        for cfg in configs:
            quality = cfg.get("quality") if isinstance(cfg, dict) else None
            if isinstance(quality, dict):
                try:
                    value = float(quality.get("max_source_age_seconds"))
                except (TypeError, ValueError):
                    continue
                if value > 0:
                    limits.append(value)
        self.market_max_source_age_seconds = min(limits) if limits else DEFAULT_MAX_SOURCE_AGE_SECONDS

    def now(self) -> datetime:
        return parse_utc(self.now_fn())

    def market_provider(self) -> GoldApiSnapshotProvider:
        """Read-only market-data provider for the current LIVE/SIMULATED mode."""
        return GoldApiSnapshotProvider(
            self.paths["db"],
            expected_stored_mode=db.data_mode_for(self.mode),
            max_source_age_seconds=self.market_max_source_age_seconds,
        )


class GSIServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, app_ctx: AppContext):
        self.app_ctx = app_ctx
        super().__init__(server_address, GSIRequestHandler)


class GSIRequestHandler(BaseHTTPRequestHandler):
    server_version = f"GSI-Step0A/{__version__}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def version_string(self) -> str:
        return self.server_version

    # quiet request logging unless explicitly requested
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if os.environ.get("GSI_HTTP_LOG") == "1":
            super().log_message(fmt, *args)

    @property
    def ctx(self) -> AppContext:
        return self.server.app_ctx  # type: ignore[attr-defined]

    # ---- low-level response helpers ------------------------------------
    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict[str, str] | None = None, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _send_json(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra_headers)

    def _send_error_json(
        self,
        status: int,
        message: str,
        extra_headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        payload = {"ok": False, "error": message, "status": int(status)}
        payload.update(extra)
        try:
            self._send_json(status, payload, extra_headers=extra_headers)
        except Exception:  # noqa: BLE001
            self._send(status, message.encode("utf-8"), "text/plain; charset=utf-8")

    def _redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()

    # ---- common dispatch ------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._dispatch(head=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch(head=True)

    def do_POST(self) -> None:  # noqa: N802
        self._method_not_allowed("POST")

    def _method_not_allowed(self, method: str) -> None:
        self._send_error_json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            f"{method} is not supported: read-only prototype (use GET or HEAD)",
            extra_headers={"Allow": "GET, HEAD"},
        )

    def do_PUT(self) -> None:  # noqa: N802
        self._method_not_allowed("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._method_not_allowed("DELETE")

    def do_PATCH(self) -> None:  # noqa: N802
        self._method_not_allowed("PATCH")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._method_not_allowed("OPTIONS")

    def do_TRACE(self) -> None:  # noqa: N802
        self._method_not_allowed("TRACE")

    def do_CONNECT(self) -> None:  # noqa: N802
        self._method_not_allowed("CONNECT")

    def _dispatch(self, head: bool) -> None:
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query, keep_blank_values=True)
            if path in STATIC_FILES:
                self._serve_static(path)
            elif path.startswith("/configs/"):
                self._serve_config(path)
            elif path == "/api/health":
                self._handle_health()
            elif path == "/api/dashboard":
                self._handle_dashboard(query)
            elif path == "/api/history":
                self._handle_history(query)
            elif path == "/api/snapshot":
                self._handle_snapshot(query)
            elif path == "/api/evidence":
                self._handle_evidence(query)
            elif path == "/api/export":
                self._handle_export(query)
            elif path == "/api/context":
                self._handle_context(query)
            elif path == "/api/sources":
                self._handle_sources()
            elif path == "/api/config":
                self._handle_config()
            elif path == "/api/meta":
                self._handle_meta()
            elif path == "/api/market/status":
                self._handle_market_status(query)
            elif path == "/api/market/candles":
                self._handle_market_candles(query)
            elif path == "/api/archive/dates":
                self._handle_archive_dates()
            elif path == "/api/archive/day":
                self._handle_archive_day(query)
            elif path == "/api/archive/compare":
                self._handle_archive_compare(query)
            elif path == "/api/archive/export":
                self._handle_archive_export(query)
            elif path == "/favicon.ico":
                self._send(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
            elif path.startswith("/api/"):
                self._send_error_json(HTTPStatus.NOT_FOUND, f"unknown API endpoint: {path}")
            else:
                self._send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001
                pass

    # ---- connection helper ---------------------------------------------
    def _open_db(self):
        return db.connect(self.ctx.paths["db"], mode=self.ctx.mode)

    # ---- static/config --------------------------------------------------
    def _serve_static(self, route: str) -> None:
        filename, content_type = STATIC_FILES[route]
        path = self.ctx.web_dir / filename
        if not path.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, f"static file missing: {filename}")
            return
        body = path.read_bytes()
        self._send(HTTPStatus.OK, body, content_type, cache="no-cache")

    def _serve_config(self, path: str) -> None:
        name = path[len("/configs/"):]
        allowed = {cfg["_source_file"] for cfg in self.ctx.configs}
        if name not in allowed:
            self._send(HTTPStatus.NOT_FOUND, b"Unknown config", "text/plain; charset=utf-8")
            return
        cfg_path = self.ctx.root / "configs" / name
        body = cfg_path.read_bytes()
        self._send(HTTPStatus.OK, body, "application/json; charset=utf-8", cache="no-cache")

    # ---- API ------------------------------------------------------------
    def _handle_health(self) -> None:
        conn = self._open_db()
        try:
            summary = db.database_summary(conn)
        finally:
            conn.close()
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "app": APP_NAME,
                "version": __version__,
                "mode": db.data_mode_for(self.ctx.mode),
                "simulated": self.ctx.mode == db.MODE_SIMULATED,
                "time_utc": format_utc(self.ctx.now()),
                "database": summary,
                "configs": [
                    {"config_id": c["config_id"], "model_id": c["model_id"], "version": c["model_version"],
                     "config_sha256": c["_sha256"]}
                    for c in self.ctx.configs
                ],
            },
        )

    def _handle_dashboard(self, query: dict[str, list[str]]) -> None:
        conn = self._open_db()
        try:
            payload = build_dashboard(
                conn,
                self.ctx.configs,
                self.ctx.mode,
                now=self.ctx.now(),
                context_fetchers=self.ctx.context_fetchers,
                allow_context_fetch=False,
            )
            self._send_json(HTTPStatus.OK, payload)
        finally:
            conn.close()

    def _history_filtered(self, conn, query: dict[str, list[str]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        now_dt = self.ctx.now()
        # GET history is read-only: use stored outcomes and never resolve/write.
        rows = build_history_rows(conn, self.ctx.configs, now=now_dt)
        model = (query.get("model") or ["all"])[0] or "all"
        valid_ids = {c["config_id"] for c in self.ctx.configs}
        if model != "all" and model not in valid_ids:
            raise ValueError(f"unknown model filter: {model}")
        status = ((query.get("status") or ["all"])[0] or "all").lower()
        if status not in ("all", "scored", "suppressed"):
            raise ValueError(f"unknown status filter: {status}")
        session = ((query.get("session") or ["all"])[0] or "all").lower()
        if model != "all":
            rows = [r for r in rows if r["config_id"] == model]
        counts = {
            "all": len(rows),
            "scored": sum(1 for r in rows if r["evaluation_status"] == "SCORED"),
            "suppressed": sum(1 for r in rows if r["evaluation_status"] == "SUPPRESSED"),
        }
        if status != "all":
            want = "SCORED" if status == "scored" else "SUPPRESSED"
            rows = [r for r in rows if r["evaluation_status"] == want]
        if session != "all":
            rows = [r for r in rows if r["session"] == session]
        filters = {"model": model, "status": status, "session": session}
        return rows, {"counts": counts, "filters": filters, "now": now_dt}

    def _handle_history(self, query: dict[str, list[str]]) -> None:
        conn = self._open_db()
        try:
            try:
                rows, meta = self._history_filtered(conn, query)
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            try:
                page = max(1, int((query.get("page") or ["1"])[0]))
                page_size = int((query.get("page_size") or ["25"])[0])
            except ValueError:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "page and page_size must be integers")
                return
            page_size = max(1, min(200, page_size))
            total = len(rows)
            total_pages = max(1, math.ceil(total / page_size)) if total else 1
            page = min(page, total_pages)
            start = (page - 1) * page_size
            page_rows = rows[start:start + page_size]
            self._send_json(
                HTTPStatus.OK,
                {
                    "schema_version": "gsi.history/0.1",
                    "generated_at": format_utc(meta["now"]),
                    "mode": db.data_mode_for(self.ctx.mode),
                    "simulated": self.ctx.mode == db.MODE_SIMULATED,
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                    "total_pages": total_pages,
                    "counts": meta["counts"],
                    "filters": meta["filters"],
                    "horizons": [15, 30, 60],
                    "rows": page_rows,
                },
            )
        finally:
            conn.close()

    def _handle_snapshot(self, query: dict[str, list[str]]) -> None:
        try:
            cycle_id = int((query.get("cycle_id") or [""])[0])
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "cycle_id must be an integer")
            return
        config_id = (query.get("config_id") or [""])[0]
        conn = self._open_db()
        try:
            snap = get_snapshot_detail(
                conn, self.ctx.configs, cycle_id, config_id, self.ctx.mode, now=self.ctx.now()
            )
            if snap is None:
                self._send_error_json(HTTPStatus.NOT_FOUND, "snapshot not found")
                return
            # Include outcome rows as a list too.
            outcomes = snap.get("outcomes") or {}
            snap["outcomes_list"] = [outcomes[k] for k in sorted(outcomes, key=lambda x: int(x))]
            self._send_json(HTTPStatus.OK, snap)
        finally:
            conn.close()

    def _handle_evidence(self, query: dict[str, list[str]]) -> None:
        conn = self._open_db()
        try:
            # Read-only GET: report already-stored outcomes without resolving.
            evidence = compute_evidence(conn, self.ctx.configs, now=self.ctx.now(), resolve=False)
            self._send_json(HTTPStatus.OK, evidence)
        finally:
            conn.close()

    def _handle_export(self, query: dict[str, list[str]]) -> None:
        dataset = (query.get("dataset") or ["history"])[0].lower()
        fmt = (query.get("format") or ["json"])[0].lower()
        if dataset not in ("history", "latest", "evidence", "context"):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "dataset must be history, latest, evidence or context")
            return
        if fmt not in ("csv", "json"):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "format must be csv or json")
            return
        if fmt == "csv" and dataset != "history":
            self._send_error_json(HTTPStatus.BAD_REQUEST, "CSV export is available for dataset=history only")
            return
        conn = self._open_db()
        try:
            now_dt = self.ctx.now()
            stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
            mode_lower = self.ctx.mode.lower()
            model = (query.get("model") or ["all"])[0] or "all"
            if dataset == "history":
                try:
                    rows, meta = self._history_filtered(conn, query)
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                filename = f"gsi-history-{mode_lower}-{stamp}.{fmt}"
                if fmt == "csv":
                    body = rows_to_csv(rows).encode("utf-8")
                    ctype = "text/csv; charset=utf-8"
                else:
                    payload = history_json_payload(rows, self.ctx.mode, now_dt, self.ctx.configs)
                    payload["filters"] = meta["filters"]
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
                    ctype = "application/json; charset=utf-8"
            elif dataset == "latest":
                payload = build_dashboard(
                    conn,
                    self.ctx.configs,
                    self.ctx.mode,
                    now=now_dt,
                    context_fetchers=self.ctx.context_fetchers,
                    allow_context_fetch=False,
                )
                filename = f"gsi-dashboard-{mode_lower}-{stamp}.json"
                body = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            elif dataset == "evidence":
                payload = compute_evidence(conn, self.ctx.configs, now=now_dt, resolve=False)
                filename = f"gsi-evidence-{mode_lower}-{stamp}.json"
                body = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            else:  # context
                payload = {
                    "generated_at": format_utc(now_dt),
                    "mode": db.data_mode_for(self.ctx.mode),
                    "simulated": self.ctx.mode == db.MODE_SIMULATED,
                    "context": get_context(
                        conn, now=now_dt, fetchers=self.ctx.context_fetchers, allow_fetch=False
                    ),
                }
                filename = f"gsi-context-{mode_lower}-{stamp}.json"
                body = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            self._send(
                HTTPStatus.OK, body, ctype,
                extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
        finally:
            conn.close()

    def _handle_context(self, query: dict[str, list[str]]) -> None:
        refresh_values = [v.strip().lower() for v in (query.get("refresh") or ["0"])]
        if any(v in ("1", "true", "yes", "on") for v in refresh_values):
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "GET /api/context is read-only and cannot refresh or write cache; "
                "refresh=1 is not supported (use the local CLI/collector write path)",
            )
            return
        conn = self._open_db()
        try:
            payload = get_context(
                conn,
                now=self.ctx.now(),
                refresh=False,
                fetchers=self.ctx.context_fetchers,
                allow_fetch=False,
            )
            self._send_json(HTTPStatus.OK, payload)
        finally:
            conn.close()

    def _handle_sources(self) -> None:
        excluded = None
        for cfg in self.ctx.configs:
            if cfg.get("excluded_factors"):
                excluded = cfg["excluded_factors"]
                break
        self._send_json(
            HTTPStatus.OK,
            {
                "mode": db.data_mode_for(self.ctx.mode),
                "sources": SOURCE_REGISTER,
                "excluded_factors": excluded,
                "limitations": LIMITATIONS,
            },
        )

    def _handle_config(self) -> None:
        self._send_json(
            HTTPStatus.OK,
            {
                "mode": db.data_mode_for(self.ctx.mode),
                "models": [public_config(cfg) for cfg in self.ctx.configs],
                "synthetic_usd_disclosure": "Synthetic USD basket — not official ICE DXY.",
                "methodology_document": "specifications/GSI-browser-prototype-methodology.md",
            },
        )

    # ---- read-only market-data layer (Phase 1) ------------------------
    def _handle_market_status(self, query: dict[str, list[str]]) -> None:
        provider = self.ctx.market_provider()
        try:
            payload = chart_api.build_status_payload(provider, query, self.ctx.now())
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except MarketDataError as exc:
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                str(exc),
                error_code="MARKET_DATA_STORAGE_REJECTED",
            )
            return
        self._send_json(HTTPStatus.OK, payload)

    def _handle_market_candles(self, query: dict[str, list[str]]) -> None:
        provider = self.ctx.market_provider()
        try:
            payload = chart_api.build_candles_payload(provider, query, self.ctx.now())
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except MarketDataError as exc:
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                str(exc),
                error_code="MARKET_DATA_STORAGE_REJECTED",
            )
            return
        self._send_json(HTTPStatus.OK, payload)

    # ---- permanent daily archive (read-only file access) ----------------
    def _handle_archive_dates(self) -> None:
        self._send_json(
            HTTPStatus.OK,
            archive.list_archives(self.ctx.root, self.ctx.mode),
        )

    def _handle_archive_day(self, query: dict[str, list[str]]) -> None:
        date_value = (query.get("date") or [""])[0]
        try:
            archive.validate_date(date_value)
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        include_raw = any(
            v.strip().lower() in ("1", "true", "yes", "on")
            for v in (query.get("include_raw") or ["0"])
        )
        include_factors = any(
            v.strip().lower() in ("1", "true", "yes", "on")
            for v in (query.get("include_factors") or ["0"])
        )
        config_id = (query.get("config_id") or [None])[0] or None
        cycle_raw = (query.get("cycle_id") or [None])[0]
        cycle_id = None
        if cycle_raw not in (None, ""):
            try:
                cycle_id = int(cycle_raw)
            except ValueError:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "cycle_id must be an integer")
                return
        payload = archive.read_day(
            self.ctx.root,
            self.ctx.mode,
            date_value,
            include_raw=include_raw,
            include_factors=include_factors,
            config_id=config_id,
            cycle_id=cycle_id,
        )
        if not payload.get("available"):
            self._send_error_json(
                HTTPStatus.NOT_FOUND,
                f"archive not found for {date_value}",
                archive_date=date_value,
            )
            return
        self._send_json(HTTPStatus.OK, payload)

    def _handle_archive_compare(self, query: dict[str, list[str]]) -> None:
        date_a = (query.get("a") or [""])[0]
        date_b = (query.get("b") or [None])[0] or None
        try:
            archive.validate_date(date_a)
            if date_b:
                archive.validate_date(date_b)
            payload = archive.compare_archives(
                self.ctx.root,
                self.ctx.mode,
                date_a,
                date_b,
                session_a=(query.get("session_a") or [None])[0] or None,
                session_b=(query.get("session_b") or [None])[0] or None,
                model_a=(query.get("model_a") or [None])[0] or None,
                model_b=(query.get("model_b") or [None])[0] or None,
                config_sha_a=(query.get("config_sha_a") or [None])[0] or None,
                config_sha_b=(query.get("config_sha_b") or [None])[0] or None,
                version_a=(query.get("version_a") or [None])[0] or None,
                version_b=(query.get("version_b") or [None])[0] or None,
            )
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except FileNotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
            return
        except archive.ArchiveIntegrityError as exc:
            self._send_error_json(HTTPStatus.CONFLICT, str(exc), integrity=exc.details)
            return
        self._send_json(HTTPStatus.OK, payload)

    def _handle_archive_export(self, query: dict[str, list[str]]) -> None:
        date_value = (query.get("date") or [""])[0]
        fmt = (query.get("format") or ["json"])[0].lower()
        try:
            archive.validate_date(date_value)
            if fmt not in ("json", "csv", "zip"):
                raise ValueError("format must be json, csv or zip")
            body, filename, content_type = archive.export_day(
                self.ctx.root, self.ctx.mode, date_value, fmt
            )
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except FileNotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
            return
        except archive.ArchiveIntegrityError as exc:
            self._send_error_json(HTTPStatus.CONFLICT, str(exc), integrity=exc.details)
            return
        self._send(
            HTTPStatus.OK,
            body,
            content_type,
            extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def _handle_meta(self) -> None:
        self._send_json(
            HTTPStatus.OK,
            {
                "app": APP_NAME,
                "version": __version__,
                "mode": db.data_mode_for(self.ctx.mode),
                "simulated": self.ctx.mode == db.MODE_SIMULATED,
                "time_utc": format_utc(self.ctx.now()),
                "status_labels": {
                    "LIVE": "Latest real observation, fresh within the 90-second limit, all required inputs passing.",
                    "DELAYED": "Known-lag daily reference input (Frankfurter/ECB); context only, never in the live score.",
                    "HISTORICAL": "Stored older observation or prior-day official daily context; not a live reading.",
                    "STALE": "Real source but freshness/skew check failed or latest evaluation is older than 90s; score not shown as live.",
                    "UNAVAILABLE": "Required history, baseline or input is missing; score suppressed rather than imputed.",
                    "SIMULATED": "Synthetic demonstration data in an isolated database; never real market observations.",
                },
            },
        )


def create_server(
    root: Path,
    mode: str,
    host: str = "127.0.0.1",
    port: int = 8765,
    context_fetchers=None,
    now_fn: Callable[[], datetime] | None = None,
) -> GSIServer:
    root = Path(root)
    configs = load_configs(root / "configs")
    paths = db.paths_for_mode(root, mode)
    # Validates/initializes the DB and enforces its mode label.
    conn = db.connect(paths["db"], mode=mode)
    conn.close()
    ctx = AppContext(root, mode, configs, context_fetchers=context_fetchers, now_fn=now_fn)
    return GSIServer((host, int(port)), ctx)
