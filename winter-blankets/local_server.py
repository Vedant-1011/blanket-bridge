"""Run the whole app on your laptop, no AWS account needed:  python local_server.py
Data is kept in memory and disappears when you stop the server."""
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
os.environ.setdefault("ADMIN_KEY", "local-admin")
sys.path.insert(0, str(ROOT / "backend"))
from app import handler  # noqa: E402


class Server(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "frontend"), **kwargs)

    def api(self):
        length = int(self.headers.get("content-length") or 0)
        result = handler({
            "requestContext": {"http": {"method": self.command}},
            "rawPath": self.path[len("/api"):].split("?")[0],
            "headers": dict(self.headers),
            "body": self.rfile.read(length).decode() if length else None,
        })
        data = result["body"].encode()
        self.send_response(result["statusCode"])
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api()
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self.api()
        self.send_error(404)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Open http://localhost:{port}   (admin key: {os.environ['ADMIN_KEY']})")
    ThreadingHTTPServer(("127.0.0.1", port), Server).serve_forever()
