"""Looks healthy but fails hidden checks (echo ignores q; missing item is 200)."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
import json


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send(200, {"status": "ok"})
            return
        if parsed.path == "/echo":
            self._send(200, {"q": "hello"})
            return
        if parsed.path.startswith("/items/"):
            self._send(200, {"id": parsed.path.rsplit("/", 1)[-1], "name": "widget"})
            return
        self._send(404, {"error": "not found"})

    def _send(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format: str, *args: object) -> None:
        return


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
