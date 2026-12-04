"""Serve the local dashboard and its task-generation API."""

import json
import logging
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from shutil import copyfileobj
from threading import Lock, Thread

from codeforge.events import recent
from codeforge.pipeline import _validated, collect_status, run_pipeline
from codeforge.settings import ROOT, get_settings, repositories

STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/styles.css": ("styles.css", "text/css")}
FILES = {"instruction.md": "instruction.md", "feature.patch": "solution/feature.patch",
         "test.sh": "tests/test.sh", "task.toml": "task.toml"}
IDENTITY = r"([a-z0-9][a-z0-9-]*)"
TASK_ROUTE = re.compile(rf"/api/tasks/{IDENTITY}/{IDENTITY}/(download|files/([a-z.]+))")
LOG_ROUTE = re.compile(rf"/api/logs/{IDENTITY}/{IDENTITY}/{IDENTITY}")


def run_generation(server, repository, limit):
    try:
        result = run_pipeline(repository, limit=limit)
        error = None if result["complete"] else "The run ended before meeting the validation target."
    except (OSError, RuntimeError, ValueError) as exc:
        result, error = None, str(exc)
    except Exception:
        logging.exception("Pipeline run failed")
        result, error = None, "Pipeline run failed. See the server output."
    with server.run_lock:
        server.run.update(running=False, result=result, error=error)


class DashboardHandler(BaseHTTPRequestHandler):
    def headers_for(self, status, content_type, size):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()

    def json_response(self, payload, status=HTTPStatus.OK):
        data = json.dumps(payload).encode()
        self.headers_for(status, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def send_file(self, path, content_type):
        with path.open("rb") as source:
            self.headers_for(HTTPStatus.OK, content_type, path.stat().st_size)
            copyfileobj(source, self.wfile)

    def allowed_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.allowed_host():
            return self.json_response({"error": "Invalid dashboard host."}, HTTPStatus.FORBIDDEN)
        if self.path in STATIC:
            filename, content_type = STATIC[self.path]
            return self.send_file(ROOT / "dashboard" / filename, content_type)
        if self.path == "/api/status":
            with self.server.run_lock:
                run = dict(self.server.run)
            return self.json_response({**collect_status(), "run": run})
        if self.path == "/api/events":
            return self.json_response(recent())
        if match := TASK_ROUTE.fullmatch(self.path):
            repository, slug, action, filename = match.groups()
            task = ROOT / "tasks" / repository / slug
            if action == "download":
                report = ROOT / "reports" / repository / "tasks" / f"{slug}.json"
                archive = task.with_suffix(".zip")
                if report.is_file() and _validated(json.loads(report.read_text()), task) and archive.is_file():
                    return self.send_file(archive, "application/zip")
            elif filename in FILES:
                file = task / FILES[filename]
                if file.is_file():
                    return self.json_response({"content": file.read_text(errors="replace")})
        if match := LOG_ROUTE.fullmatch(self.path):
            repository, slug, gate = match.groups()
            log_dir = ROOT / "logs" / repository / slug
            files = list(log_dir.glob(f"attempt-*/{gate}.log"))
            fallback = log_dir / f"{gate}.log"
            if files or fallback.is_file():
                file = max(files, key=lambda path: path.stat().st_mtime_ns) if files else fallback
                with file.open("rb") as source:
                    source.seek(max(0, file.stat().st_size - 65536))
                    return self.json_response({"content": source.read().decode(errors="replace")})
        self.json_response({"error": "Resource unavailable."}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if not self.allowed_host() or origin not in (None, f"http://{self.headers.get('Host')}"):
            return self.json_response({"error": "Invalid dashboard origin."}, HTTPStatus.FORBIDDEN)
        if self.path != "/api/run":
            return self.json_response({"error": "Unknown API route."}, HTTPStatus.NOT_FOUND)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            repository, limit = payload["repository"], payload["limit"]
            if (not isinstance(repository, str) or repository not in repositories()
                    or type(limit) is not int or not 1 <= limit <= get_settings().tasks_per_repo):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            return self.json_response({"error": "Invalid repository or task limit."}, HTTPStatus.BAD_REQUEST)
        with self.server.run_lock:
            if self.server.run.get("running"):
                return self.json_response({"error": "A generation run is active."}, HTTPStatus.CONFLICT)
            self.server.run = {"running": True, "repository": repository}
            Thread(target=run_generation, args=(self.server, repository, limit), daemon=True).start()
        self.json_response({"repository": repository}, HTTPStatus.ACCEPTED)


def serve(port=8765):
    with ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler) as server:
        server.run_lock = Lock()
        server.run = {"running": False}
        print(f"Dashboard at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
