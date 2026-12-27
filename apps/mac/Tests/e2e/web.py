"""The page that stands in for the MATRIX web in run.sh."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TITLE = Path("/tmp/matrix-app-e2e/title")
PAGE = """<!doctype html><title>{0}</title><body style="background:#09090b;color:#e4e4e7;font:16px system-ui;padding:40px">
<h1>{0}</h1><p>Tela de teste no lugar da web.</p>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.format(TITLE.read_text().strip() if TITLE.exists() else "MATRIX").encode())


HTTPServer(("127.0.0.1", 3000), Handler).serve_forever()
