"""Serve the parts page and its parts workflow on one loopback origin."""

import gzip
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import re

DIRECTORY = Path(__file__).resolve().parent
READ = re.compile(r"/api/parts/(?:preview/(?:dashboard|orders|suppliers|inventory|evidence|performance)|entity/[a-zA-Z0-9_-]+)")


class PartsHandler(BaseHTTPRequestHandler):
    wbufsize = 65536
    server: ThreadingHTTPServer

    def do_GET(self) -> None:
        if self.headers.get("Host") not in {f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")}:
            self.send_error(403)
            return
        path = urlsplit(self.path)
        if path.path in {"/", "/parts_demo.html", "/cdk_demo.html"}:
            name = "cdk_demo.html" if path.path == "/cdk_demo.html" else "parts_demo.html"
            data = (DIRECTORY / name).read_bytes()
            if name == "parts_demo.html":
                data = data.replace(b"<script>", b"<script>window.PARTS_API ||= location.origin;</script><script>", 1)
            self.respond(200, "text/html; charset=utf-8", data)
        elif READ.fullmatch(path.path):
            backend = HTTPConnection("127.0.0.1", 8002, timeout=12)
            try:
                backend.request("GET", path.path + ("?" + path.query if path.query else ""))
                response = backend.getresponse()
                self.respond(response.status, "application/json", response.read())
            except OSError:
                self.send_error(502, "S2P service unavailable")
            finally:
                backend.close()
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        host = self.headers.get("Host")
        if host not in {f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")} or self.headers.get("Origin") != f"http://{host}":
            self.send_error(403)
            return
        if self.path not in {"/api/parts/score", "/api/parts/verify"}:
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= 65536:
            self.send_error(400, "Invalid JSON body length")
            return
        headers = {"Content-Type": "application/json"}
        if self.path.endswith("/score") and self.headers.get("Idempotency-Key"):
            headers["Idempotency-Key"] = self.headers["Idempotency-Key"]
        backend = HTTPConnection("127.0.0.1", 8002, timeout=12)
        try:
            backend.request("POST", self.path, self.rfile.read(length), headers)
            response = backend.getresponse()
            self.respond(response.status, "application/json", response.read())
        except OSError:
            self.send_error(502, "S2P service unavailable")
        finally:
            backend.close()

    def respond(self, status: int, mime: str, data: bytes) -> None:
        self.send_response(status)
        if "gzip" in self.headers.get("Accept-Encoding", "") and len(data) > 1024:
            data = gzip.compress(data, compresslevel=4)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 57359), PartsHandler) as http:
        print("Parts Intelligence at http://localhost:57359/parts_demo.html", flush=True)
        http.serve_forever()
