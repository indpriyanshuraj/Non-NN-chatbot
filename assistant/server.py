"""Single-process aiohttp daemon exposing the protocol from build-plan §2."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from aiohttp import web

logger = logging.getLogger("assistant.server")

from assistant import __version__
from assistant.config import (
    Config,
    DEFAULT_RAM_PEAK_TARGET_MB,
    DEFAULT_RAM_STEADY_TARGET_MB,
)
from assistant.lm.loader import load_language_layer
from assistant.pipeline.engine import PipelineEngine
from assistant.profiles import ProfileStore
from assistant.sources.base import HttpSourceClient
from assistant.sources.dictionary import FreeDictionaryClient
from assistant.sources.geo import NominatimClient, OsrmClient, OverpassClient
from assistant.sources.open_meteo import OpenMeteoClient
from assistant.sources.keyless import KeylessClient
from assistant.sources.reference import (
    DuckDuckGoClient,
    JokeClient,
    CrossrefClient,
    FrankfurterClient,
    OpenLibraryClient,
    RssClient,
)
from assistant.sources.registry import SourceRegistry
from assistant.sources.wikidata import WikidataClient
from assistant.sources.wikipedia import WikipediaClient
from assistant.sources.wiktionary import WiktionaryClient
from assistant.storage.cache import CacheStore
from assistant.storage.extractors import extract_upload_bytes, extractor_status
from assistant.skills import SKILLS
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment, TraceEvent

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_SAFE_WEB_ORIGINS = frozenset({"localhost", "127.0.0.1", "[::1]"})
_THEME_INIT_SCRIPT = (
    'try{var t=localStorage.getItem("color-scheme");'
    'if(t==="light"||t==="dark")document.querySelector(\'meta[name="color-scheme"]\').content=t;}catch(e){}'
)
THEME_SCRIPT_CSP_HASH = (
    "sha256-"
    + __import__("base64").b64encode(hashlib.sha256(_THEME_INIT_SCRIPT.encode("utf-8")).digest()).decode("ascii")
)


def read_rss_mb() -> float | None:
    """Read resident set size from /proc/self/status on Linux/Android Termux."""
    status_path = Path("/proc/self/status")
    try:
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    except (OSError, ValueError, IndexError):
        return None
    return None


def _sse_frame(event_name: str, data: Any) -> bytes:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_name}\ndata: {payload}\n\n".encode("utf-8")


def _chunk_tokens(text: str, words_per_chunk: int = 4) -> list[str]:
    parts = re.findall(r"\S+\s*", text)
    if not parts:
        return [text] if text else []
    chunks: list[str] = []
    for i in range(0, len(parts), words_per_chunk):
        chunks.append("".join(parts[i : i + words_per_chunk]))
    return chunks


@dataclass
class _TaskStream:
    task_id: str
    created_at: float
    events: list[tuple[str, Any]] = field(default_factory=list)
    done: bool = False
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    bg_task: asyncio.Task[None] | None = None

    async def publish(self, event_name: str, data: Any) -> None:
        async with self.condition:
            self.events.append((event_name, data))
            self.condition.notify_all()

    async def finish(self) -> None:
        async with self.condition:
            self.done = True
            self.condition.notify_all()


class AssistantApp:
    """Container owning daemon lifetime, tiered resources, and HTTP routes."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.started_at = time.monotonic()
        self.cache = CacheStore(config.cache_db_path, max_bytes=config.cache_max_bytes)
        self.sessions = SessionStore(config.session_db_path, max_turns=config.max_turns_kept)
        self.profiles = ProfileStore(config.data_dir / "profiles.db")
        self.profiles.open()
        self.http_client = HttpSourceClient(
            self.cache, config.source_policies, user_agent=config.user_agent
        )
        offline = os.environ.get("ASSISTANT_OFFLINE", "").strip() == "1"
        if offline:
            self.sources = SourceRegistry()
        else:
            self.sources = SourceRegistry(
                wikipedia=WikipediaClient(self.http_client, self.cache),
                wikidata=WikidataClient(self.http_client),
                open_meteo=OpenMeteoClient(self.http_client),
                wiktionary=WiktionaryClient(self.http_client),
                dictionary=FreeDictionaryClient(self.http_client),
                nominatim=NominatimClient(self.http_client),
                overpass=OverpassClient(self.http_client),
                osrm=OsrmClient(self.http_client),
                frankfurter=FrankfurterClient(self.http_client),
                rss=RssClient(self.http_client),
                joke=JokeClient(self.http_client),
                crossref=CrossrefClient(self.http_client),
                open_library=OpenLibraryClient(self.http_client),
                duckduckgo=DuckDuckGoClient(self.http_client),
                keyless=KeylessClient(self.http_client),
            )
        self.engine = PipelineEngine(
            config, self.sessions, sources=self.sources, cache=self.cache
        )
        self._tasks: OrderedDict[str, _TaskStream] = OrderedDict()
        self._refresh_task: asyncio.Task[None] | None = None
        self.requests_total = 0
        self.request_errors = 0
        self.web_app = self._build_web_app()

    def _build_web_app(self) -> web.Application:
        app = web.Application(
            middlewares=[self._error_and_log_middleware, self._security_and_cors_middleware],
            client_max_size=self.config.max_request_bytes,
        )
        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)

        app.router.add_get("/", self.handle_index)
        app.router.add_get("/health", self.handle_health)
        app.router.add_post("/answer", self.handle_answer)
        app.router.add_post("/stream", self.handle_stream)
        app.router.add_post("/tasks", self.handle_create_task)
        app.router.add_get("/events/{task_id}", self.handle_events)
        app.router.add_get("/api/session/{session_id}", self.handle_get_session)
        app.router.add_delete("/api/session/{session_id}", self.handle_delete_session)
        app.router.add_get("/api/session/{session_id}/files", self.handle_list_session_files)
        app.router.add_post("/api/session/{session_id}/files", self.handle_upload_session_files)
        app.router.add_delete("/api/session/{session_id}/files/{filename}", self.handle_delete_session_file)
        app.router.add_get("/api/cache/stats", self.handle_cache_stats)
        app.router.add_get("/api/models", self.handle_models)
        app.router.add_get("/api/skills", self.handle_skills)
        app.router.add_get("/api/sessions", self.handle_list_sessions)
        app.router.add_patch("/api/sessions/{session_id}", self.handle_rename_session)
        app.router.add_get("/api/session/{session_id}/memory", self.handle_get_memory)
        app.router.add_post("/api/session/{session_id}/memory", self.handle_set_memory)
        app.router.add_delete("/api/session/{session_id}/memory/{key}", self.handle_delete_memory)
        app.router.add_get("/api/profiles", self.handle_list_profiles)
        app.router.add_post("/api/profiles", self.handle_create_profile)
        app.router.add_post("/api/profiles/{profile_id}/activate", self.handle_activate_profile)
        app.router.add_post("/api/profiles/{profile_id}/rename", self.handle_rename_profile)
        app.router.add_delete("/api/profiles/{profile_id}", self.handle_delete_profile)
        app.router.add_post("/api/profiles/{profile_id}/password", self.handle_set_password)
        app.router.add_delete("/api/profiles/{profile_id}/password", self.handle_clear_password)
        app.router.add_post("/api/profiles/{profile_id}/lock", self.handle_lock_profile)
        app.router.add_post("/api/profiles/{profile_id}/unlock", self.handle_unlock_profile)
        app.router.add_post("/mcp", self.handle_mcp)
        app.router.add_get("/mcp", self.handle_mcp_get)
        app.router.add_post("/api/session/{session_id}/fork", self.handle_fork_session)
        app.router.add_post("/api/session/{session_id}/truncate", self.handle_truncate_session)
        app.router.add_get("/api/session/{session_id}/export", self.handle_export_session)

        if self.config.web_dir.is_dir():
            app.router.add_get("/static/{filename:.+}", self.handle_static)
            app.router.add_get("/sw.js", self.handle_service_worker)
            app.router.add_get("/manifest.webmanifest", self.handle_manifest)
            app.router.add_get("/icons/{filename:.+}", self.handle_icon)
            # Catch-all for the built Aira UI (assets/, locales/, plugins/, ...).
            # Registered last so the API routes above always win.
            app.router.add_get("/{tail:.+}", self.handle_web_asset)
        return app

    @web.middleware
    async def _error_and_log_middleware(
        self, request: web.Request, handler: Any
    ) -> web.StreamResponse:
        """Catch unhandled errors, return a JSON error shape, log every request."""
        request_id = uuid.uuid4().hex[:8]
        started = time.perf_counter()
        self.requests_total += 1
        try:
            resp = await handler(request)
        except web.HTTPException:
            raise
        except asyncio.TimeoutError:
            self.request_errors += 1
            logger.warning("request timeout id=%s %s %s", request_id, request.method, request.path)
            return web.json_response(
                {"error": "request_timeout", "request_id": request_id},
                status=504,
                headers={"X-Request-Id": request_id},
            )
        except Exception:
            self.request_errors += 1
            logger.exception("unhandled error id=%s %s %s", request_id, request.method, request.path)
            return web.json_response(
                {"error": "internal_error", "request_id": request_id},
                status=500,
                headers={"X-Request-Id": request_id},
            )
        if (
            isinstance(resp, web.Response)
            and not isinstance(resp, web.FileResponse)
            and isinstance(resp.body, (bytes, bytearray))
            and len(resp.body) > 512
            and "gzip" in (request.headers.get("Accept-Encoding") or "")
            and (resp.content_type or "").startswith(
                ("text/", "application/json", "application/javascript")
            )
        ):
            resp.enable_compression()

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        resp.headers["X-Request-Id"] = request_id
        if request.path not in {"/health"}:
            logger.info(
                "%s %s -> %s in %.1f ms (id=%s)",
                request.method,
                request.path,
                resp.status,
                elapsed_ms,
                request_id,
            )
        return resp

    @web.middleware
    async def _security_and_cors_middleware(
        self, request: web.Request, handler: Any
    ) -> web.StreamResponse:
        origin = request.headers.get("Origin")
        allow_origin: str | None = None
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme in {"http", "https"} and parsed.hostname in _SAFE_WEB_ORIGINS:
                allow_origin = origin

        if request.method == "OPTIONS":
            resp = web.Response(status=204)
        else:
            resp = await handler(request)

        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if allow_origin:
            resp.headers["Access-Control-Allow-Origin"] = allow_origin
            resp.headers["Vary"] = "Origin"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        return resp

    async def _on_startup(self, _app: web.Application) -> None:
        # Tiered loading (build-plan §2): open core cache & session stores immediately;
        # FTS5 initializes lazily on first retrieval; PPM/vectors defer until built/loaded.
        self.cache.open()
        self.sessions.open()
        await self.http_client.start()
        self._refresh_task = asyncio.create_task(self._maintenance_loop())

    async def _maintenance_loop(self) -> None:
        """Non-blocking periodic cache eviction & expiring-entry inspection (Milestone 6)."""
        interval_s = 900  # 15 minutes
        try:
            while True:
                await asyncio.sleep(interval_s)
                self.cache.purge_expired()
                self.cache.evict_if_needed()
                renewed = self.cache.renew_popular_entries(within_seconds=600, limit=5)
                if renewed:
                    logger.info("renewed %d popular cache entries", renewed)
        except asyncio.CancelledError:
            return

    async def _on_cleanup(self, _app: web.Application) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
        for stream in list(self._tasks.values()):
            if stream.bg_task is not None and not stream.bg_task.done():
                stream.bg_task.cancel()
        await self.http_client.close()
        self.sessions.close()
        self.profiles.close()
        self.cache.close()

    def _prune_tasks(self) -> None:
        now = time.monotonic()
        expired = [
            tid
            for tid, stream in self._tasks.items()
            if stream.done and now - stream.created_at > self.config.sse_task_ttl_seconds
        ]
        for tid in expired:
            self._tasks.pop(tid, None)
        while len(self._tasks) > self.config.max_sse_tasks:
            oldest_id, oldest = self._tasks.popitem(last=False)
            if oldest.bg_task is not None and not oldest.bg_task.done():
                oldest.bg_task.cancel()

    async def _parse_request(self, request: web.Request) -> AnswerRequest:
        try:
            body = await request.json()
        except json.JSONDecodeError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": f"Invalid JSON: {exc}"}),
                content_type="application/json",
            ) from exc
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "JSON body must be an object"}),
                content_type="application/json",
            )
        session_id = str(body.get("session_id") or "default").strip()
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        raw_text = body.get("text", "")
        if not isinstance(raw_text, str):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Field 'text' must be a string"}),
                content_type="application/json",
            )
        if len(raw_text) > self.config.max_input_chars:
            raise web.HTTPRequestEntityTooLarge(
                max_size=self.config.max_input_chars,
                actual_size=len(raw_text),
                text=json.dumps(
                    {
                        "error": f"Input exceeds max_input_chars ({self.config.max_input_chars})"
                    }
                ),
                content_type="application/json",
            )
        options = body.get("options") if isinstance(body.get("options"), dict) else {}
        raw_attachments = body.get("attachments")
        attachments: list[Attachment] = []
        if isinstance(raw_attachments, list):
            if len(raw_attachments) > 5:
                raise web.HTTPBadRequest(
                    text=json.dumps({"error": "Maximum 5 attachments per request"}),
                    content_type="application/json",
                )
            total_att_chars = 0
            for item in raw_attachments:
                if not isinstance(item, dict):
                    continue
                raw_name = str(item.get("name") or "").strip()
                clean_name = Path(raw_name.replace("\\", "/")).name[:120]
                if not clean_name:
                    continue
                text_val = item.get("text", "")
                if not isinstance(text_val, str):
                    text_val = ""
                b64_val = item.get("content_b64")
                if not text_val and isinstance(b64_val, str) and b64_val:
                    try:
                        raw_bytes = base64.b64decode(b64_val, validate=True)
                    except Exception:
                        raw_bytes = b""
                    if raw_bytes:
                        ext = extract_upload_bytes(clean_name, raw_bytes, str(item.get("mime") or ""))
                        if not ext.ok:
                            raise web.HTTPBadRequest(
                                text=json.dumps({"error": f"{clean_name}: {ext.error}"}),
                                content_type="application/json",
                            )
                        text_val = ext.text
                total_att_chars += len(text_val)
                if total_att_chars > 120_000:
                    raise web.HTTPRequestEntityTooLarge(
                        max_size=120_000,
                        actual_size=total_att_chars,
                        text=json.dumps({"error": "Total attachment text exceeds 120 KB limit"}),
                        content_type="application/json",
                    )
                attachments.append(
                    Attachment(
                        name=clean_name,
                        mime=str(item.get("mime") or "text/plain")[:80],
                        size=int(item.get("size") or len(text_val.encode("utf-8"))),
                        text=text_val,
                    )
                )
        return AnswerRequest(
            session_id=session_id,
            text=raw_text,
            options=options or {},
            attachments=attachments,
        )

    async def handle_index(self, _request: web.Request) -> web.Response:
        index_path = self.config.web_dir / "index.html"
        if not index_path.is_file():
            return web.Response(
                text="Frontend not found. Build web/index.html.", status=404
            )
        resp = web.Response(
            text=index_path.read_text(encoding="utf-8"),
            content_type="text/html",
            charset="utf-8",
        )
        html = index_path.read_text(encoding="utf-8")
        is_aira_ui = 'id="nojs"' in html
        if is_aira_ui:
            # The Aira build ships its own inline boot script, so it needs
            # 'unsafe-inline' for scripts and styles.
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "connect-src 'self' http://127.0.0.1:* http://localhost:*; "
                "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
            )
        else:
            resp.headers["Content-Security-Policy"] = (
                f"default-src 'self'; script-src 'self' '{THEME_SCRIPT_CSP_HASH}'; "
                "style-src 'self'; img-src 'self' data:; connect-src 'self' http://127.0.0.1:* http://localhost:*; "
                "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
            )
        return resp

    def _serve_web_file(
        self, request: web.Request, candidate: Path, *, cache_control: str
    ) -> web.StreamResponse:
        """Serve one file from web/ with an ETag, 304 support and cache headers."""
        if not candidate.is_file():
            raise web.HTTPNotFound(text="Not found")
        stat = candidate.stat()
        etag = f'W/"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        headers = {"ETag": etag, "Cache-Control": cache_control}
        if request.headers.get("If-None-Match") == etag:
            return web.Response(status=304, headers=headers)
        return web.FileResponse(candidate, headers=headers)

    async def handle_static(self, request: web.Request) -> web.StreamResponse:
        web_root = self.config.web_dir.resolve()
        rel = request.match_info["filename"]
        candidate = (web_root / rel).resolve()
        try:
            candidate.relative_to(web_root)
        except ValueError:
            raise web.HTTPForbidden(text="Forbidden")
        return self._serve_web_file(request, candidate, cache_control="public, max-age=300")

    async def handle_web_asset(self, request: web.Request) -> web.StreamResponse:
        """Serve any built asset under web_dir; API paths never reach here."""
        web_root = self.config.web_dir.resolve()
        candidate = (web_root / request.match_info["tail"]).resolve()
        try:
            candidate.relative_to(web_root)
        except ValueError:
            raise web.HTTPForbidden(text="Forbidden")
        if not candidate.is_file():
            raise web.HTTPNotFound(text="Not found")
        return self._serve_web_file(request, candidate, cache_control="public, max-age=300")

    async def handle_service_worker(self, request: web.Request) -> web.StreamResponse:
        web_root = self.config.web_dir.resolve()
        return self._serve_web_file(
            request, web_root / "sw.js", cache_control="no-cache, must-revalidate"
        )

    async def handle_manifest(self, request: web.Request) -> web.StreamResponse:
        web_root = self.config.web_dir.resolve()
        return self._serve_web_file(
            request, web_root / "manifest.webmanifest", cache_control="public, max-age=3600"
        )

    async def handle_icon(self, request: web.Request) -> web.StreamResponse:
        web_root = self.config.web_dir.resolve()
        rel = request.match_info["filename"]
        candidate = (web_root / "icons" / rel).resolve()
        try:
            candidate.relative_to(web_root / "icons")
        except ValueError:
            raise web.HTTPForbidden(text="Forbidden")
        return self._serve_web_file(request, candidate, cache_control="public, max-age=86400")

    async def handle_health(self, _request: web.Request) -> web.Response:
        cache_stats = self.cache.stats()
        lex_dir = Path(__file__).resolve().parent.parent / "data" / "lexicon"
        payload = {
            "status": "ok",
            "ready": True,
            "version": __version__,
            "uptime_seconds": round(time.monotonic() - self.started_at, 2),
            "rss_mb": read_rss_mb(),
            "budgets": {
                "ram_steady_target_mb": DEFAULT_RAM_STEADY_TARGET_MB,
                "ram_peak_target_mb": DEFAULT_RAM_PEAK_TARGET_MB,
                "cache_max_bytes": self.config.cache_max_bytes,
            },
            "tiers_loaded": {
                "core_tables": True,
                "fts5_index": cache_stats["fts_loaded"],
                "ppm_model": load_language_layer().ppm_model is not None,
                "kneser_ney": load_language_layer().kn_model is not None,
                "word_vectors": load_language_layer().vectors is not None,
                "dictionary_mini": (lex_dir / "dictionary_mini.json.gz").is_file(),
                "pos_lexicon": (lex_dir / "pos_lexicon.json.gz").is_file(),
                "wordnet_graph": (lex_dir / "wordnet_graph.json.gz").is_file(),
                "models_disk_bytes": load_language_layer().disk_bytes,
            },
            "adapters": self.sources.status(),
            "event_loop": __import__("assistant.uvloop_setup", fromlist=["uvloop_status"]).uvloop_status(),
            "models": __import__("assistant.models", fromlist=["list_model_profiles"]).list_model_profiles(),
            "extractors": extractor_status(),
            "cache": cache_stats,
            "metrics": {
                "requests_total": self.requests_total,
                "request_errors": self.request_errors,
                "cache_hits": self.cache.hits,
                "cache_misses": self.cache.misses,
                "cache_hit_rate": self.cache.hit_rate(),
            },
            "mcp": {
                "endpoint": "/mcp",
                "protocol": "2025-06-18",
                "tools": [
                    "maths",
                    "text_tool",
                    "define",
                    "search",
                    "news",
                    "joke",
                    "weather",
                    "time",
                    "lookup",
                    "toolbox",
                ],
            },
            "streaming": {
                "fetch_post_stream": "/stream",
                "eventsource_get_stream": "/events/{task_id}",
            },
        }
        return web.json_response(payload)

    async def handle_answer(self, request: web.Request) -> web.Response:
        req = await self._parse_request(request)
        resp = await self.engine.run(req)
        return web.json_response(resp.to_dict())

    async def handle_stream(self, request: web.Request) -> web.StreamResponse:
        """POST SSE stream consumed via fetch() ReadableStream (build-plan §2)."""
        req = await self._parse_request(request)
        stream_resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
        await stream_resp.prepare(request)

        async def on_trace(ev: TraceEvent) -> None:
            await stream_resp.write(_sse_frame("trace", ev.to_dict()))

        async def on_event(name: str, payload: dict[str, Any]) -> None:
            await stream_resp.write(_sse_frame(name, payload))

        try:
            result = await self.engine.run(req, on_trace=on_trace, on_event=on_event)
            for chunk in _chunk_tokens(result.answer):
                await stream_resp.write(_sse_frame("token", {"text": chunk}))
                await asyncio.sleep(0)
            await stream_resp.write(_sse_frame("done", result.to_dict()))
            await stream_resp.write_eof()
        except ConnectionResetError:
            pass
        return stream_resp

    async def handle_create_task(self, request: web.Request) -> web.Response:
        """Create a background pipeline run for GET /events/{task_id} EventSource."""
        req = await self._parse_request(request)
        self._prune_tasks()
        task_id = uuid.uuid4().hex
        stream = _TaskStream(task_id=task_id, created_at=time.monotonic())
        self._tasks[task_id] = stream

        async def runner() -> None:
            try:
                async def on_trace(ev: TraceEvent) -> None:
                    await stream.publish("trace", ev.to_dict())

                async def on_event(name: str, payload: dict[str, Any]) -> None:
                    await stream.publish(name, payload)

                result = await self.engine.run(req, on_trace=on_trace, on_event=on_event)
                for chunk in _chunk_tokens(result.answer):
                    await stream.publish("token", {"text": chunk})
                    await asyncio.sleep(0)
                await stream.publish("done", result.to_dict())
            except Exception as exc:  # pragma: no cover - defensive SSE error path
                await stream.publish("error", {"error": str(exc)})
            finally:
                await stream.finish()

        stream.bg_task = asyncio.create_task(runner())
        return web.json_response(
            {"task_id": task_id, "events_url": f"/events/{task_id}"}, status=202
        )

    async def handle_events(self, request: web.Request) -> web.StreamResponse:
        """GET SSE stream compatible with browser-native EventSource (build-plan §2)."""
        task_id = request.match_info["task_id"]
        stream = self._tasks.get(task_id)
        if stream is None:
            raise web.HTTPNotFound(
                text=json.dumps({"error": "Unknown or expired task_id"}),
                content_type="application/json",
            )

        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
        await resp.prepare(request)
        cursor = 0
        try:
            while True:
                async with stream.condition:
                    while cursor >= len(stream.events) and not stream.done:
                        await stream.condition.wait()
                    batch = stream.events[cursor:]
                    cursor = len(stream.events)
                    finished = stream.done
                for ev_name, data in batch:
                    await resp.write(_sse_frame(ev_name, data))
                if finished and cursor >= len(stream.events):
                    break
            await resp.write_eof()
        except ConnectionResetError:
            pass
        return resp

    async def handle_get_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        state = self.sessions.load(session_id)
        payload = state.to_dict()
        payload["title"] = self.sessions.get_title(session_id)
        return web.json_response(payload)

    async def handle_delete_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        self.sessions.clear(session_id)
        return web.json_response({"cleared": True, "session_id": session_id})

    async def handle_list_session_files(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        files = self.sessions.list_files(session_id, include_text=False)
        return web.json_response({"session_id": session_id, "files": files, "extractors": extractor_status()})

    async def handle_upload_session_files(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        try:
            body = await request.json()
        except json.JSONDecodeError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": f"Invalid JSON: {exc}"}),
                content_type="application/json",
            ) from exc
        raw_files = body.get("files") if isinstance(body, dict) else None
        if not isinstance(raw_files, list) or not raw_files:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Field 'files' must be a non-empty list"}),
                content_type="application/json",
            )
        saved: list[dict[str, Any]] = []
        errors: list[str] = []
        for item in raw_files[:10]:
            if not isinstance(item, dict):
                continue
            clean_name = Path(str(item.get("name") or "").replace("\\", "/")).name[:120].strip()
            if not clean_name:
                continue
            mime = str(item.get("mime") or "text/plain")[:80]
            extractor_used = "utf8_stdlib"
            text_val = item.get("text")
            b64_val = item.get("content_b64")
            if isinstance(b64_val, str) and b64_val:
                if len(b64_val) > 400_000:
                    errors.append(f"{clean_name}: encoded upload exceeds size limit.")
                    continue
                try:
                    raw_bytes = base64.b64decode(b64_val, validate=True)
                except Exception:
                    errors.append(f"{clean_name}: invalid base64 payload.")
                    continue
                ext = extract_upload_bytes(clean_name, raw_bytes, mime)
                if not ext.ok:
                    errors.append(f"{clean_name}: {ext.error}")
                    continue
                text_val = ext.text
                extractor_used = ext.extractor
            elif not isinstance(text_val, str):
                errors.append(f"{clean_name}: missing text or content_b64.")
                continue
            try:
                meta = self.sessions.upsert_file(
                    session_id,
                    clean_name,
                    text_val,
                    mime=mime,
                    size=int(item.get("size") or len(text_val.encode("utf-8"))),
                    extractor=extractor_used,
                )
                saved.append(meta)
            except ValueError as exc:
                errors.append(str(exc))
        status = 201 if saved else 400
        return web.json_response(
            {
                "session_id": session_id,
                "saved": saved,
                "errors": errors,
                "files": self.sessions.list_files(session_id, include_text=False),
            },
            status=status,
        )

    async def handle_delete_session_file(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        filename = Path(request.match_info["filename"].replace("\\", "/")).name
        if not _SESSION_ID_RE.match(session_id) or not filename:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id or filename"}),
                content_type="application/json",
            )
        deleted = self.sessions.delete_file(session_id, filename)
        if not deleted:
            raise web.HTTPNotFound(
                text=json.dumps({"error": f"File '{filename}' not found in session"}),
                content_type="application/json",
            )
        return web.json_response({"deleted": True, "name": filename, "session_id": session_id})

    async def handle_list_sessions(self, request: web.Request) -> web.Response:
        limit = request.query.get("limit", "50")
        try:
            limit_int = int(limit)
        except ValueError:
            limit_int = 50
        query = request.query.get("q") or None
        return web.json_response({"sessions": self.sessions.list_sessions(limit_int, query)})

    async def handle_rename_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid JSON body"}), content_type="application/json"
            )
        title = str(body.get("title") or "").strip()
        if not title:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "A non-empty title is required"}),
                content_type="application/json",
            )
        saved = self.sessions.set_title(session_id, title)
        return web.json_response({"session_id": session_id, "title": saved})

    async def handle_fork_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        body: dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        from_turn = body.get("turn_id") or None
        try:
            fork = self.sessions.fork_session(session_id, str(from_turn) if from_turn else None)
        except ValueError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            )
        return web.json_response(fork)

    async def handle_truncate_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid JSON body"}), content_type="application/json"
            )
        turn_id = str(body.get("turn_id") or "").strip()
        if not turn_id:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "turn_id is required"}), content_type="application/json"
            )
        try:
            removed = self.sessions.truncate_after(session_id, turn_id)
        except ValueError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            )
        state = self.sessions.load(session_id)
        return web.json_response(
            {"session_id": session_id, "removed": removed, "turns": [t.to_dict() for t in state.turns]}
        )

    async def handle_export_session(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        state = self.sessions.load(session_id)
        fmt = (request.query.get("format") or "md").lower()
        if fmt == "json":
            return web.json_response(
                {
                    "session_id": session_id,
                    "title": self.sessions.get_title(session_id),
                    "turns": [t.to_dict() for t in state.turns],
                    "profile": state.profile,
                }
            )
        title = self.sessions.get_title(session_id) or session_id
        lines = [f"# {title}", ""]
        for turn in state.turns:
            who = "You" if turn.role == "user" else "Assistant"
            lines += [f"**{who}:**", "", turn.text, ""]
        body = "\n".join(lines)
        return web.Response(
            text=body,
            content_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="chat-{session_id}.md"'},
        )

    # ------------------------------------------------------------ profiles
    async def _profile_json(self, request: web.Request) -> dict[str, object]:
        try:
            return await request.json()
        except Exception:
            return {}

    async def handle_list_profiles(self, _request: web.Request) -> web.Response:
        active = self.profiles.active()
        return web.json_response(
            {"profiles": [p.to_dict() for p in self.profiles.list()], "active": active.id if active else None}
        )

    async def handle_create_profile(self, request: web.Request) -> web.Response:
        body = await self._profile_json(request)
        name = str(body.get("name") or "")
        created = self.profiles.create(name)
        return web.json_response(created.to_dict(), status=201)

    async def handle_activate_profile(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        body = await self._profile_json(request)
        token = str(request.headers.get("X-Profile-Token") or body.get("token") or "")
        profile = self.profiles.get(pid)
        if profile is None:
            raise web.HTTPNotFound(text="No such profile")
        if profile.locked and not self.profiles.check_token(pid, token):
            return web.json_response({"error": "locked", "message": "Unlock this profile first"}, status=403)
        active = self.profiles.activate(pid)
        return web.json_response(active.to_dict() if active else {})

    async def handle_rename_profile(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        body = await self._profile_json(request)
        profile = self.profiles.rename(pid, str(body.get("name") or ""))
        if profile is None:
            raise web.HTTPNotFound(text="No such profile")
        return web.json_response(profile.to_dict())

    async def handle_delete_profile(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        if not self.profiles.delete(pid):
            return web.json_response({"error": "cannot_delete", "message": "At least one profile must remain"}, status=409)
        return web.json_response({"deleted": pid})

    async def handle_set_password(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        body = await self._profile_json(request)
        password = str(body.get("password") or "")
        if len(password) < 4:
            return web.json_response({"error": "weak_password", "message": "Use at least 4 characters"}, status=400)
        if not self.profiles.set_password(pid, password):
            raise web.HTTPNotFound(text="No such profile")
        return web.json_response({"ok": True, "locked": True})

    async def handle_clear_password(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        body = await self._profile_json(request)
        profile = self.profiles.get(pid)
        if profile is None:
            raise web.HTTPNotFound(text="No such profile")
        if profile.has_password:
            token = str(request.headers.get("X-Profile-Token") or body.get("token") or "")
            password = str(body.get("password") or "")
            if not (self.profiles.check_token(pid, token) or (password and self.profiles.unlock(pid, password))):
                return web.json_response({"error": "unauthorized", "message": "Password or token required"}, status=403)
        self.profiles.clear_password(pid)
        return web.json_response({"ok": True, "has_password": False})

    async def handle_lock_profile(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        if self.profiles.get(pid) is None:
            raise web.HTTPNotFound(text="No such profile")
        self.profiles.lock(pid)
        return web.json_response({"ok": True, "locked": self.profiles.is_locked(pid)})

    async def handle_unlock_profile(self, request: web.Request) -> web.Response:
        pid = request.match_info["profile_id"]
        body = await self._profile_json(request)
        token = self.profiles.unlock(pid, str(body.get("password") or ""))
        if token is None:
            return web.json_response({"error": "bad_password", "message": "Wrong password"}, status=401)
        return web.json_response({"token": token, "expires_in": 12 * 3600})

    async def handle_mcp(self, request: web.Request) -> web.Response:
        """MCP over HTTP: one JSON-RPC request in, one JSON response out."""
        try:
            payload = await request.json()
        except Exception:
            return web.json_response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                status=400,
            )
        from assistant.mcp import handle_jsonrpc

        if isinstance(payload, list):
            results = []
            for item in payload:
                out = await handle_jsonrpc(item, sources=self.sources)
                if out is not None:
                    results.append(out)
            if not results:
                return web.Response(status=204)
            return web.json_response(results)
        out = await handle_jsonrpc(payload, sources=self.sources)
        if out is None:
            return web.Response(status=204)
        return web.json_response(out)

    async def handle_mcp_get(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "error": "method_not_allowed",
                "message": "POST JSON-RPC requests to /mcp (MCP Streamable HTTP, no SSE stream).",
            },
            status=405,
        )

    async def handle_models(self, _request: web.Request) -> web.Response:
        from assistant.models import list_model_profiles

        return web.json_response(list_model_profiles())

    async def handle_skills(self, _request: web.Request) -> web.Response:
        return web.json_response({"skills": SKILLS})

    async def handle_get_memory(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        state = self.sessions.load(session_id)
        return web.json_response({"session_id": session_id, "profile": dict(state.profile)})

    async def handle_set_memory(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid JSON body"}), content_type="application/json"
            )
        key = str(body.get("key") or "").strip()
        value = str(body.get("value") or "").strip()
        if not key or not value:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Both key and value are required"}),
                content_type="application/json",
            )
        state = self.sessions.set_profile_fact(session_id, key[:60], value[:200])
        return web.json_response({"session_id": session_id, "profile": dict(state.profile)})

    async def handle_delete_memory(self, request: web.Request) -> web.Response:
        session_id = request.match_info["session_id"]
        key = request.match_info["key"]
        if not _SESSION_ID_RE.match(session_id):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid session_id format"}),
                content_type="application/json",
            )
        state = self.sessions.delete_profile_fact(session_id, key)
        return web.json_response({"session_id": session_id, "profile": dict(state.profile)})

    async def handle_cache_stats(self, _request: web.Request) -> web.Response:
        return web.json_response(self.cache.stats())


def create_app(config: Config | None = None) -> web.Application:
    return AssistantApp(config or Config.from_env()).web_app
