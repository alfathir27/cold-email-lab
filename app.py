"""Cold Email Lab: local server on http://127.0.0.1:8772 (stdlib only)."""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import engine
import rubric

HOST, PORT = "127.0.0.1", 8772
ROOT = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(ROOT, "static", "index.html")
MAX_BODY = 64 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "ColdEmailLab/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, fmt % args))

    def _send(self, status, body, ctype, extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/api/rubric":
            self._json(200, {"signals": [
                {"key": k, "label": label, "rule": rule, "weight": w}
                for k, label, rule, w in rubric.SIGNALS
            ]})
        elif path == "/api/health":
            self._json(200, {"ok": True})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/generate", "/api/rewrite", "/api/export"):
            return self._json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._json(400, {"error": "bad Content-Length"})
        if length > MAX_BODY:
            return self._json(413, {"error": "payload too large"})
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"error": "body must be JSON"})
        if not isinstance(payload, dict):
            return self._json(400, {"error": "body must be a JSON object"})
        try:
            result = engine.run(payload, rewrite=(path == "/api/rewrite"))
        except engine.InputError as e:
            return self._json(400, {"error": str(e)})
        if path == "/api/export":
            self._send(200, rubric.to_csv(result["variants"]), "text/csv; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="cold-email-variants.csv"'})
        else:
            self._json(200, result)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Cold Email Lab on http://{HOST}:{PORT}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
