#!/usr/bin/env python3
"""Serve the dashboard and rebuild it periodically.

Only the generated page is served: the token and cache in the state directory are never exposed.

Environment:
  PORT              port to listen on (default 8080)
  REFRESH_MINUTES   how often to fetch new data (default 60)
"""

from __future__ import annotations

import html
import os
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dashboard
import zonneplan_api as zp

PORT = int(os.environ.get("PORT", "8080"))
REFRESH = max(5, int(os.environ.get("REFRESH_MINUTES", "60"))) * 60
STATUS = {"error": None, "last_ok": None}
LOCK = threading.Lock()


def rebuild() -> None:
    with LOCK:
        try:
            dashboard.cmd_build(open_browser=False)
            STATUS.update(error=None, last_ok=datetime.now().isoformat(timespec="seconds"))
        except SystemExit as e:  # e.g. not logged in
            STATUS["error"] = str(e)
        except Exception as e:  # keep serving the last good page
            traceback.print_exc()
            STATUS["error"] = f"{type(e).__name__}: {e}"


def refresher() -> None:
    last = 0.0
    while True:
        waiting_for_login = not dashboard.OUTPUT.exists() and zp.TOKEN_FILE.exists()
        if time.time() - last >= REFRESH or (waiting_for_login and time.time() - last >= 30):
            last = time.time()
            rebuild()
        time.sleep(10)


MESSAGE_PAGE = """<!DOCTYPE html><html lang="nl"><head><meta charset="utf-8"><title>Zonneplan dashboard</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font:15px/1.5 -apple-system,system-ui,sans-serif;max-width:640px;margin:60px auto;padding:0 20px;color:#1a1a1a;background:#f5f5f4}}
code{{background:#e8e8e7;padding:2px 6px;border-radius:6px}}</style></head>
<body><h1>Zonneplan dashboard</h1>{body}</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._send(200, "ok", "text/plain")
        elif path in ("/", "/index.html"):
            if dashboard.OUTPUT.exists():
                self._send(200, dashboard.OUTPUT.read_text(), "text/html")
            else:
                self._send(503, self._message(), "text/html")
        else:
            self._send(404, "Not found", "text/plain")

    def _message(self) -> str:
        if not zp.TOKEN_FILE.exists():
            body = ("<p>Nog niet ingelogd. Log eenmalig in met je Zonneplan e-mailadres:</p>"
                    "<p><code>docker compose run --rm zonneplan login jij@example.com</code><br>"
                    "<code>docker compose run --rm zonneplan otp 123456</code></p>"
                    "<p>Het dashboard verschijnt daarna binnen een minuut op deze pagina.</p>")
        elif STATUS["error"]:
            body = f"<p>Het dashboard kon niet worden aangemaakt:</p><p><code>{html.escape(STATUS['error'])}</code></p>"
        else:
            body = "<p>Het dashboard wordt aangemaakt, ververs deze pagina over een minuut.</p>"
        return MESSAGE_PAGE.format(body=body)

    def _send(self, code: int, body: str, ctype: str) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt: str, *args) -> None:
        pass


def main() -> None:
    threading.Thread(target=refresher, daemon=True).start()
    print(f"Serving on port {PORT}, refreshing every {REFRESH // 60} minutes", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
