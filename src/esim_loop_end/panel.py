import asyncio
import os
import secrets
import time
from collections import deque
from pathlib import Path

from aiohttp import web

from .config import ConfigError
from .management import Manager
from .revisions import tunables
from .watchdog import termination

STATIC = Path(__file__).with_name("static")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                               "object-src 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def credentials():
    result: dict[str, str] = {}
    for role in ("operator", "viewer"):
        value = os.environ.get("ESIM_" + role.upper() + "_KEY", "")
        if not value and role == "viewer":
            continue
        if not 24 <= len(value) <= 256 or not value.isascii() or not value.isprintable() or not value.strip():
            raise ConfigError("set separate random ESIM_OPERATOR_KEY and optional ESIM_VIEWER_KEY")
        if value in result.values():
            raise ConfigError("operator and viewer must use different keys")
        result[role] = value
    return result


def app_for(manager, keys):
    authority = manager.reserved.authority
    sessions: dict[str, tuple[str, str, float]] = {}
    failures: deque[float] = deque()

    def reply(data, code=200):
        return web.json_response(data, status=code, headers=HEADERS)

    async def handle(request):
        if request.headers.getall("Host", []) != [authority] or request.query_string:
            return reply({"error": "Invalid host or query"}, 403)
        if request.method == "GET" and request.path in ("/", "/panel.js", "/panel.css"):
            name = request.path.lstrip("/") or "index.html"
            mime = {"html": "text/html", "js": "text/javascript", "css": "text/css"}
            return web.Response(body=(STATIC / name).read_bytes(), headers=HEADERS,
                                content_type=mime[name.split(".")[-1]])
        if (request.method != "POST" or request.headers.getall("Origin", []) != ["http://" + authority]
                or request.content_type != "application/json" or "Content-Encoding" in request.headers):
            return reply({"error": "Local JSON requests only"}, 403)
        try:
            async with asyncio.timeout(5):
                body = await request.json()
            if type(body) is not dict:
                raise ValueError
        except (ValueError, RecursionError, TimeoutError, web.HTTPException, LookupError):
            return reply({"error": "Invalid request"}, 400)
        now = time.monotonic()
        for token, (_, _, expires) in list(sessions.items()):
            if expires <= now:
                del sessions[token]
        if request.path == "/api/login":
            while failures and failures[0] <= now - 60:
                failures.popleft()
            if len(failures) >= 8:
                return reply({"error": "Too many attempts. Wait one minute."}, 429)
            key = body.get("key")
            if not isinstance(key, str) or not key.isascii():
                key = ""
            roles = [role for role, value in keys.items() if secrets.compare_digest(key, value)]
            if not roles:
                failures.append(now)
                return reply({"error": "Invalid access key"}, 401)
            while len(sessions) >= 32:
                sessions.pop(next(iter(sessions)))
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            sessions[token] = (roles[0], csrf, now + 1800)
            return reply({"role": roles[0], "token": token, "csrf": csrf})
        auth = request.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if token not in sessions:
            return reply({"error": "Sign in again"}, 401)
        role, csrf, _ = sessions[token]
        if request.headers.get("X-CSRF") != csrf:
            return reply({"error": "Invalid session proof"}, 403)
        if request.path == "/api/logout":
            del sessions[token]
            return reply({"ok": True})
        if request.path == "/api/status":
            return reply(manager.status())
        if role != "operator":
            return reply({"error": "Operator access required"}, 403)
        try:
            if request.path == "/api/config":
                return reply({"options": tunables(manager.storage.settings),
                                  "backups": await asyncio.to_thread(manager.storage.backups)})
            if request.path == "/api/action":
                job = asyncio.create_task(manager.change(body))
                manager.pending.add(job)
                job.add_done_callback(manager.pending.discard)
                return reply(await asyncio.shield(job))
            return reply({"error": "Unknown operation"}, 404)
        except (ValueError, TypeError, ConfigError, OSError, RuntimeError, OverflowError):
            return reply({"error": "Change rejected. Refresh, check values and port availability."}, 409)

    app = web.Application(client_max_size=16384)
    app.router.add_route("*", "/{path:.*}", handle)
    return app


async def serve(path, port, modem_index):
    manager = Manager(path, port, modem_index)
    runner = web.AppRunner(app_for(manager, credentials()), access_log=None, shutdown_timeout=5,
                           keepalive_timeout=10, auto_decompress=False)
    stop = asyncio.Event()
    with termination(stop):
        await runner.setup()
        try:
            await manager.start()
            await web.TCPSite(runner, "127.0.0.1", port).start()
            print(f"Dashboard http://127.0.0.1:{port}/", flush=True)
            await manager.watchdog(stop)
        finally:
            await runner.cleanup()
            await manager.close()
