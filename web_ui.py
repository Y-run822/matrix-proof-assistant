"""Local, standard-library HTTP and event transport for the proof workbench."""

from datetime import datetime, timezone
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
from subprocess import TimeoutExpired
import tempfile
from threading import Condition, Thread
from urllib.parse import parse_qs, quote, unquote
from uuid import uuid4
import webbrowser

import prove as core


UI = core.ROOT / "ui"
OUTPUT = core.ROOT / "成果"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/assets/styles.css": ("styles.css", "text/css"),
    "/assets/app.js": ("app.js", "text/javascript"),
}
ARTIFACTS = {
    **{filename: ("lean_code", "text/plain") for filename in core.LEAN_FILENAMES},
    "证明说明.md": ("explanation_md", "text/markdown"),
    "运行记录.json": ("record", "application/json"),
}


THEOREM_FIELDS = (
    "id", "name", "short_label", "formula_html", "formula_aria",
    "dimensions_html", "output_filename", "statement",
)


def read_exports():
    record = core.read_export_record(OUTPUT)
    result = {"record": record, "lean_code": "", "explanation_md": ""}
    timestamp = None
    files = [core.exported_lean_filename(record), "证明说明.md"]
    if record is not None:
        files.insert(0, "运行记录.json")
    for name in files:
        path = OUTPUT / name
        key, _ = ARTIFACTS[name]
        try:
            if path.is_symlink():
                continue
            with path.open(encoding="utf-8") as source:
                if key != "record":
                    result[key] = source.read()
                if timestamp is None:
                    timestamp = datetime.fromtimestamp(os.fstat(source.fileno()).st_mtime, timezone.utc).isoformat()
        except (OSError, ValueError):
            pass
    return result, timestamp


class WorkSession:
    def __init__(self, model):
        self.condition = Condition()
        self.model = model
        self.events = []
        self.history = {}
        self.operation = None
        self.closing = False
        self.exports = {}
        self.export_id = None
        self.refresh_exports()
        record = self.exports["record"] or {}
        self.lean_version = record.get("lean_version")
        if not self.lean_version:
            try:
                probe = core.lake("env", "lean", "--version", timeout=2)
                self.lean_version = probe.stdout.strip() if probe.returncode == 0 else None
            except (OSError, RuntimeError, TimeoutExpired):
                pass
            if not self.lean_version:
                self.lean_version = (core.ROOT / "lean-toolchain").read_text(encoding="utf-8").strip()
        manifest = json.loads((core.ROOT / "lake-manifest.json").read_text(encoding="utf-8"))
        self.mathlib_commit = next(item["rev"] for item in manifest["packages"] if item["name"] == "mathlib")
        self.ollama_version = record.get("ollama_version")

    def refresh_exports(self):
        exports, timestamp = read_exports()
        if exports == self.exports:
            return
        self.exports = exports
        self.export_id = None
        if timestamp:
            self.export_id = f"exported-{uuid4().hex}" if self.history else "exported"
            record = exports["record"] or {}
            verified = (record.get("recheck") or {}).get("passed")
            self.history[self.export_id] = {
                "run_id": self.export_id, "timestamp": timestamp, "source": "exported",
                "theorem_id": record.get("theorem_id", core.DEFAULT_THEOREM_ID),
                "model": record.get("model", self.model), "fault_requested": record.get("fault_requested", False),
                "status": "available" if verified is None else "completed" if verified else "failed",
                "events": [], **exports,
            }

    def state(self, host, port):
        with self.condition:
            if not self.operation:
                self.refresh_exports()
            runs = [{**run, "events": run["events"][:]} for run in reversed(self.history.values())]
            return {
                "host": host, "port": port, "platform": core.HOST, "model_default": self.model,
                "model": self.model, "artifacts": self.exports, "runs": runs,
                "lean_version": self.lean_version, "ollama_version": self.ollama_version,
                "mathlib_commit": self.mathlib_commit, "output_exists": OUTPUT.is_dir(),
                "running": self.operation in self.history, "busy": self.operation is not None,
                "active_run_id": self.operation if self.operation in self.history else None,
                "latest_export_id": self.export_id, "event_id": len(self.events),
                "history": runs,
                "theorems": [
                    {field: getattr(spec, field) for field in THEOREM_FIELDS}
                    for spec in core.THEOREMS.values()
                ],
                "default_theorem_id": core.DEFAULT_THEOREM_ID,
                **self.exports,
            }

    def start(self, model, fault, spec=core.DEFAULT_THEOREM):
        with self.condition:
            if self.closing or self.operation:
                return None
            run_id = uuid4().hex
            self.operation = run_id
            self.history[run_id] = {
                "run_id": run_id, "source": "session", "status": "running", "events": [],
                "model": model, "fault_requested": fault, "theorem_id": spec.id, "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            try:
                Thread(
                    target=core.run_workbench_proof, name="lean-proof",
                    args=(model, fault, lambda message: self.publish(run_id, message), spec), daemon=False,
                ).start()
            except RuntimeError:
                del self.history[run_id]
                self.operation = None
                raise
            return run_id

    def publish(self, run_id, message):
        with self.condition:
            run = self.history[run_id]
            kind = message["type"]
            payload = {**message, "run_id": run_id}
            self.events.append(payload)
            if kind == "run_started":
                run["timestamp"] = message["timestamp"]
            elif kind in {"stage", "log"}:
                run["events"].append(payload)
                if message.get("stage") == "ollama_ready":
                    self.ollama_version = message["version"]
            elif kind == "run_completed":
                self.exports = {key: message[key] for key in self.exports}
                self.export_id = run_id
                self.lean_version = message["record"]["lean_version"]
                run.update(self.exports, status="completed")
                self.operation = None
            elif kind == "run_failed":
                run.update(record=message["record"], error=message["error"], status="failed")
                self.operation = None
            self.condition.notify_all()

    def check(self):
        with self.condition:
            if self.closing or self.operation:
                return None
            self.operation = "check"
        try:
            with core.project_lock(), tempfile.TemporaryDirectory(prefix="check-") as work:
                target = OUTPUT / core.exported_lean_filename(core.read_export_record(OUTPUT))
                if not target.is_file() or target.is_symlink():
                    raise FileNotFoundError("成果中没有可复验的Lean文件。")
                core.prepare_lean(Path(work), lambda message: None)
                result = core.verify(target)
            return {**result, "axioms": result["axioms"] or []}
        except (OSError, ValueError, RuntimeError, TimeoutExpired) as exc:
            return {"passed": False, "exit_code": 1, "axioms": [], "diagnostic": str(exc)}
        finally:
            with self.condition:
                self.operation = None
                self.condition.notify_all()

    def request_close(self):
        with self.condition:
            if self.operation:
                return False
            self.closing = True
            self.condition.notify_all()
            return True

    def finish(self):
        with self.condition:
            self.closing = True
            self.condition.notify_all()
            self.condition.wait_for(lambda: self.operation is None)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(35)

    def log_message(self, format, *args):
        pass

    @property
    def session(self):
        return self.server.session

    def send_headers(self, status, content_type, length=None, **extra):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Connection", "close")
        self.close_connection = True
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()

    def send_bytes(self, status, content_type, body, **extra):
        self.send_headers(status, content_type, len(body), **extra)
        self.wfile.write(body)

    def json_response(self, status, data):
        self.send_bytes(status, "application/json", json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def local_request(self):
        host, port = self.server.server_address
        authority = f"{host}:{port}"
        allowed = {authority, host} if port == 80 else {authority}
        origin = self.headers.get("Origin")
        if (
            self.headers.get("Host") not in allowed or
            (origin is not None and origin not in {f"http://{name}" for name in allowed}) or
            self.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            self.json_response(403, {"error": "请从本机工作台访问此服务。"})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        path, _, query = self.path.partition("?")
        if path in ASSETS:
            name, content_type = ASSETS[path]
            self.serve_file(UI / name, content_type)
        elif path == "/api/state":
            self.json_response(200, self.session.state(*self.server.server_address))
        elif path == "/api/events":
            cursor = self.headers.get("Last-Event-ID", parse_qs(query).get("after", ["0"])[0])
            if not re.fullmatch(r"[0-9]{1,12}", cursor):
                self.json_response(400, {"error": "事件编号无效。"})
                return
            self.stream(int(cursor))
        elif path.startswith("/api/artifact/"):
            name = unquote(path[len("/api/artifact/"):])
            if name not in ARTIFACTS:
                self.json_response(404, {"error": "找不到此成果。"})
                return
            self.serve_file(
                OUTPUT / name, ARTIFACTS[name][1],
                **{"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
            )
        else:
            self.json_response(404, {"error": "页面不存在。"})

    def serve_file(self, path, content_type, **extra):
        try:
            if path.is_symlink():
                raise FileNotFoundError
            content = path.read_bytes()
        except OSError:
            self.json_response(404, {"error": "文件不存在。"})
        else:
            self.send_bytes(200, content_type, content, **extra)

    def do_POST(self):
        if not self.local_request():
            return
        path = self.path.partition("?")[0]
        if path == "/api/run":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError("请提交大小不超过4096字节的JSON。")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict) or set(data) - {"inject_fault", "model", "theorem_id"}:
                    raise ValueError("运行设置无效。")
                fault = data.get("inject_fault", True)
                model = data.get("model", self.session.model)
                if not isinstance(fault, bool) or not isinstance(model, str) or len(model) > 256:
                    raise ValueError("运行模式或模型标签无效。")
                core.LocalOllama(model)
                spec = core.get_theorem(data.get("theorem_id", core.DEFAULT_THEOREM_ID))
            except (ValueError, TimeoutError) as exc:
                self.json_response(400, {"error": str(exc)})
                return
            run_id = self.session.start(model, fault, spec)
            if run_id:
                self.json_response(202, {"run_id": run_id, "status": "started"})
            else:
                self.conflict()
        elif path == "/api/check-export":
            result = self.session.check()
            if result is None:
                self.conflict()
            else:
                self.json_response(200, result)
        elif path == "/api/shutdown":
            if self.session.request_close():
                try:
                    self.json_response(200, {"status": "stopping"})
                finally:
                    Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.conflict()
        else:
            self.json_response(404, {"error": "接口不存在。"})

    def conflict(self):
        self.json_response(409, {"error": "工作台正在验证或关闭，请稍后再试。"})

    def stream(self, cursor):
        session = self.session
        with session.condition:
            cursor = min(cursor, len(session.events))
        self.send_headers(200, "text/event-stream", **{"X-Accel-Buffering": "no"})
        try:
            self.wfile.write(b"retry: 1500\nevent: heartbeat\ndata: {}\n\n")
            while True:
                with session.condition:
                    session.condition.wait_for(lambda: session.closing or len(session.events) > cursor, timeout=12)
                    messages = session.events[cursor:]
                    closing = session.closing
                for message in messages:
                    cursor += 1
                    body = json.dumps(message, ensure_ascii=False)
                    self.wfile.write(f"id: {cursor}\nevent: {message['type']}\ndata: {body}\n\n".encode("utf-8"))
                if closing:
                    break
                if not messages:
                    self.wfile.write(b"event: heartbeat\ndata: {}\n\n")
        except (ConnectionError, TimeoutError):
            pass


def serve(host, port, model, open_browser=True):
    if host != "127.0.0.1":
        raise ValueError("工作台只能监听127.0.0.1。")
    # Reuse the preferred port after shutdown, while avoiding shared binds on Windows.
    class Server(ThreadingHTTPServer):
        allow_reuse_address = os.name != "nt"

    choices = [port] if port is not None else [*range(8765, 8775), 0]
    for choice in choices:
        try:
            server = Server((host, choice), Handler)
            break
        except OSError as exc:
            if port is not None or exc.errno != errno.EADDRINUSE:
                raise
    with server:
        server.session = WorkSession(model)
        url = f"http://{host}:{server.server_port}"
        print(f"矩阵论证明工作台 {url}", flush=True)
        previous = signal.signal(signal.SIGTERM, lambda *_: Thread(target=server.shutdown, daemon=True).start())
        try:
            if open_browser:
                Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.session.finish()
            signal.signal(signal.SIGTERM, previous)
