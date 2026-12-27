"""Another program on the port of the MATRIX web, for run.sh."""

from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingTCPServer

PAGE = f"<!doctype html><title>{Path('/tmp/matrix-app-e2e/title').read_text().strip()}</title>"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())


# Not HTTPServer: it looks its own name up when it binds, which can take half a minute on macOS.
ThreadingTCPServer.allow_reuse_address = True
ThreadingTCPServer(("127.0.0.1", 3000), Handler).serve_forever()
