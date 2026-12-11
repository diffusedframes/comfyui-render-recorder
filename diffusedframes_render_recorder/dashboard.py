"""Local archive browser with confirmed metadata-only cleanup."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.request import urlopen

from aiohttp import web
try:
    from .deletion import alias
except ImportError:  # Standalone companion and isolated module tests.
    from deletion import alias

PREFIX = "/df-render-recorder"
FILES = {"run-record.json", "prompts.txt", "api-prompt.json", "workflow.json", "resolved-inputs.json", "history.json"}
MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp", ".mp4", ".webm", ".mov", ".mkv", ".wav", ".mp3", ".flac", ".ogg"}
KEY = re.compile(r"\d{4}-\d{2}-\d{2}/[A-Za-z0-9._-]+\Z")


class Archive:
    def __init__(self, output):
        self.output = Path(output).resolve()
        self.root = self.output / "df_render_records"

    def directory(self, key):
        if not isinstance(key, str) or not KEY.fullmatch(key) or key.split("/")[-1] in {".", ".."}:
            raise web.HTTPNotFound(text="Record not found")
        if any(alias(path) for path in (self.root, self.root / key.split("/")[0], self.root / key)):
            raise web.HTTPNotFound(text="Linked record folders are not supported")
        path = (self.root / key).resolve()
        if not self.root.resolve().is_relative_to(self.output) or not path.is_relative_to(self.root.resolve()) or not path.is_dir():
            raise web.HTTPNotFound(text="Record not found")
        return path

    @staticmethod
    def read(path):
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Record exceeds browser size limit")
        return json.loads(path.read_text(encoding="utf-8"))

    def record(self, key):
        directory = self.directory(key)
        path = (directory / "run-record.json").resolve()
        if not path.is_relative_to(directory):
            raise web.HTTPNotFound()
        try:
            value = self.read(path)
            if not isinstance(value, dict):
                raise ValueError("Invalid record")
            return value
        except (OSError, ValueError):
            raise web.HTTPNotFound(text="Record unavailable or incomplete")

    def list(self):
        records, unavailable = [], 0
        if self.root.is_dir():
            for path in self.root.glob("*/*/run-record.json"):
                key = path.parent.relative_to(self.root).as_posix()
                try:
                    record = self.record(key)
                    text = record.get("text_inputs", {})
                    models = record.get("model_file_inputs", {})
                    records.append({"key": key, "prompt_id": record.get("prompt_id"), "started_at": record.get("started_at"),
                                    "record_status": record.get("record_status", "unknown"), "outputs": record.get("outputs", []),
                                    "settings": record.get("settings", {}).get("submitted", []),
                                    "models": models.get("submitted", []),
                                    "search_text": " ".join(row.get("text", "") for row in text.get("submitted", []) + text.get("resolved", [])),
                                    "elapsed": record.get("execution_observation_seconds"), "cached": record.get("cached_node_ids", [])})
                except (web.HTTPException, OSError, ValueError, TypeError, AttributeError):
                    unavailable += 1
        records.sort(key=lambda r: r.get("started_at") or "", reverse=True)
        return records, unavailable

    def artifact(self, key, index):
        record = self.record(key)
        try:
            artifact = record["outputs"][index]
            path = (self.output / artifact["relative_output_path"]).resolve()
        except (IndexError, KeyError, TypeError):
            raise web.HTTPNotFound()
        if not path.is_relative_to(self.output) or not path.is_file() or path.suffix.lower() not in MEDIA:
            raise web.HTTPNotFound()
        return path


def routes_for(archive, status_provider, deletion=None, mutation_proxy=None):
    routes = web.RouteTableDef()
    assets = Path(__file__).with_name("dashboard")

    @routes.get(PREFIX)
    async def redirect(_request):
        raise web.HTTPFound(PREFIX + "/")

    @routes.get(PREFIX + "/")
    async def index(_request):
        return web.FileResponse(assets / "index.html", headers={"Cache-Control": "no-store"})

    @routes.get(PREFIX + "/assets/{name}")
    async def asset(request):
        name = request.match_info["name"]
        if name not in {"app.js", "style.css"}:
            raise web.HTTPNotFound()
        return web.FileResponse(assets / name, headers={"Cache-Control": "no-store"})

    @routes.get(PREFIX + "/api/status")
    async def status(_request):
        import asyncio
        return web.json_response(await asyncio.to_thread(status_provider), headers={"Cache-Control": "no-store"})

    @routes.get(PREFIX + "/api/runs")
    async def runs(request):
        import asyncio
        rows, unavailable = await asyncio.to_thread(archive.list)
        q = request.query.get("q", "").casefold()
        kind = request.query.get("kind", "all")
        state = request.query.get("state", "all")
        image_ext = {"png", "jpg", "jpeg", "webp", "gif", "avif", "bmp"}
        video_ext = {"mp4", "webm", "mov", "mkv"}
        def category(row, exts):
            return any(str(x.get("relative_output_path", "")).rsplit(".", 1)[-1].lower() in exts for x in row["outputs"])
        counts = {"all": len(rows), "images": sum(category(r, image_ext) for r in rows), "videos": sum(category(r, video_ext) for r in rows)}
        matching = [r for r in rows if (not q or q in json.dumps(r, ensure_ascii=False).casefold())
                    and (kind == "all" or category(r, image_ext if kind == "images" else video_ext))
                    and (state == "all" or r["record_status"] == state)]
        try:
            offset = max(0, int(request.query.get("offset", "0")))
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid offset")
        for r in matching:
            r["excerpt"] = r.pop("search_text")[:160]
        return web.json_response({"runs": matching[offset:offset + 50], "total": len(matching), "counts": counts, "unavailable": unavailable}, headers={"Cache-Control": "no-store"})

    @routes.get(PREFIX + "/api/run")
    async def detail(request):
        key = request.query.get("key", "")
        record = archive.record(key)
        directory = archive.directory(key)
        graph = {}
        try:
            path = (directory / "api-prompt.json").resolve()
            if path.is_relative_to(directory):
                graph = archive.read(path)
        except (ValueError, OSError):
            pass
        return web.json_response({"record": record, "graph": graph, "files": [name for name in sorted(FILES) if (directory / name).is_file()]}, headers={"Cache-Control": "no-store"})

    @routes.get(PREFIX + "/api/file")
    async def file(request):
        directory = archive.directory(request.query.get("key", ""))
        name = request.query.get("name", "")
        path = (directory / name).resolve()
        if name not in FILES or not path.is_relative_to(directory) or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Disposition": 'attachment; filename="' + name + '"', "Cache-Control": "no-store"})

    @routes.get(PREFIX + "/api/media")
    async def media(request):
        try:
            index = int(request.query.get("index", "0"))
            if index < 0:
                raise ValueError()
        except ValueError:
            raise web.HTTPBadRequest()
        path = archive.artifact(request.query.get("key", ""), index)
        headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if request.query.get("download") == "1":
            from urllib.parse import quote
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(path.name)
        return web.FileResponse(path, headers=headers)

    async def mutate(request, action):
        from urllib.parse import urlparse
        import ipaddress
        import asyncio
        # Mutations are loopback-only even when ComfyUI itself is network-accessible.
        try:
            local = ipaddress.ip_address(request.remote or "").is_loopback
        except ValueError:
            local = False
        origin = request.headers.get("Origin")
        if not local or urlparse("//" + request.host).hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise web.HTTPForbidden(text="Record deletion is available only on this computer.")
        if origin and origin != request.scheme + "://" + request.host:
            raise web.HTTPForbidden(text="Cross-origin deletion is blocked.")
        if request.headers.get("Sec-Fetch-Site") == "cross-site" or request.headers.get("X-DF-Recorder-Client") != "dashboard" or request.content_type != "application/json":
            raise web.HTTPForbidden(text="Use the dashboard confirmation dialog.")
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError()
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(text="Invalid deletion request.")
        if mutation_proxy:
            result = await asyncio.to_thread(mutation_proxy, action, payload)
        elif deletion:
            if action == "prepare":
                result = await asyncio.to_thread(deletion.prepare, payload.get("scope"), payload.get("key"))
            else:
                result = await asyncio.to_thread(deletion.execute, payload.get("token"), payload.get("confirmation"))
        else:
            raise web.HTTPConflict(text="Restart ComfyUI with Render Recorder 0.3.0 to enable deletion.")
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    @routes.post(PREFIX + "/api/deletion/prepare")
    async def prepare_deletion(request):
        return await mutate(request, "prepare")

    @routes.post(PREFIX + "/api/deletion/execute")
    async def execute_deletion(request):
        return await mutate(request, "execute")

    return routes


def mount_routes(target, archive, status_provider, deletion=None):
    """ComfyUI exposes RouteTableDef, not an Application or mutable list."""
    for route in routes_for(archive, status_provider, deletion):
        target.route(route.method, route.path, **route.kwargs)(route.handler)


@web.middleware
async def local_headers(request, handler):
    from urllib.parse import urlparse
    if urlparse("//" + request.host).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise web.HTTPForbidden(text="Use the local dashboard address")
    response = await handler(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local render dashboard; deletion is confirmed by the running ComfyUI recorder")
    parser.add_argument("--output-directory", required=True)
    parser.add_argument("--port", type=int, default=8191)
    parser.add_argument("--status-url", default="http://127.0.0.1:8000/df-render-recorder/status")
    options = parser.parse_args()
    # The companion only queries a loopback ComfyUI endpoint, never a remote URL.
    from urllib.parse import urlparse
    parsed = urlparse(options.status_url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password:
        parser.error("The status address must be a local HTTP endpoint")
    store = Archive(options.output_directory)
    def current_status():
        try:
            with urlopen(options.status_url, timeout=1) as response:
                value = json.load(response)
            value["dashboard_mode"] = "companion"
            value["comfyui_url"] = f"http://{parsed.netloc}/"
            return value
        except (OSError, ValueError):
            return {"active": False, "version": "0.3.0", "deletion_available": False, "message": "ComfyUI is not responding. Saved records remain available.", "dashboard_mode": "companion"}
    def proxy_mutation(action, payload):
        # Delegate to the backend's recorder lock; never delete from a separate process.
        current = current_status()
        if not current.get("deletion_available") or Path(current.get("records_directory", "")).resolve() != store.root.resolve():
            raise web.HTTPConflict(text="Restart ComfyUI with Render Recorder 0.3.0 to enable deletion for this output folder.")
        from urllib.request import Request
        from urllib.error import HTTPError
        endpoint = "http://" + parsed.netloc + PREFIX + "/api/deletion/" + action
        try:
            request = Request(endpoint, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", "X-DF-Recorder-Client": "dashboard"})
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as error:
            message = error.read().decode("utf-8", errors="replace")
            if error.code >= 500:
                raise web.HTTPBadGateway(text=message)
            raise web.HTTPConflict(text=message)
        except OSError:
            raise web.HTTPConflict(text="The ComfyUI connection was interrupted. Refresh to check the records before retrying.")
    app = web.Application(middlewares=[local_headers])
    app.add_routes(routes_for(store, current_status, mutation_proxy=proxy_mutation))
    web.run_app(app, host="127.0.0.1", port=options.port, print=lambda s: print(s, flush=True))
