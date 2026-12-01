"""Known-correct fixture API. Trusted only; not agent-generated."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
import json


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send(200, {"status": "ok"})
            return
        if parsed.path == "/echo":
            q = parse_qs(parsed.query).get("q", [""])[0]
            self._send(200, {"q": q})
            return
        if parsed.path.startswith("/items/"):
            item_id = parsed.path.rsplit("/", 1)[-1]
            if item_id == "missing":
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"id": item_id, "name": "widget"})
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
