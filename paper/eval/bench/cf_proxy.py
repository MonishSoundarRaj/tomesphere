"""Local relay to the Cloudflare API that always sends a fresh wrangler OAuth token, so
benchmark runs can outlive the token's one-hour lifetime. Point the model's base URL at
http://127.0.0.1:7901/client/v4/... (any API key; the relay replaces it)."""
import datetime as dt
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG = Path.home() / "Library/Preferences/.wrangler/config/default.toml"
UPSTREAM = "https://api.cloudflare.com"
lock = threading.Lock()


def token(stale: str | None = None) -> str:
    """The current token. wrangler only refreshes a token once it has expired, so a caller
    whose request got a 401 passes the token it used (`stale`) to wait for the new one."""
    with lock:
        for _ in range(30):
            text = CONFIG.read_text()
            tok = re.search(r'^oauth_token = "(.+)"', text, re.M).group(1)
            exp = re.search(r'^expiration_time = "(.+)"', text, re.M).group(1)
            if tok != stale and dt.datetime.fromisoformat(exp.replace("Z", "+00:00")) > dt.datetime.now(dt.timezone.utc):
                return tok
            subprocess.run(["npx", "wrangler", "whoami"], capture_output=True, timeout=120)  # refreshes an expired token
            time.sleep(5)
        return tok


class Relay(BaseHTTPRequestHandler):
    def _relay(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
        tok = None
        for _ in range(3):  # a 401 means the token expired in flight: wait for a fresh one and resend
            tok = token(stale=tok)
            req = urllib.request.Request(UPSTREAM + self.path, data=body, method=self.command, headers={
                "Authorization": f"Bearer {tok}", "Content-Type": self.headers.get("Content-Type", "application/json")})
            try:
                with urllib.request.urlopen(req, timeout=600) as r:
                    code, data, ctype = r.status, r.read(), r.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as e:
                code, data, ctype = e.code, e.read(), e.headers.get("Content-Type", "application/json")
            if code != 401:
                break
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _relay

    def log_message(self, *args) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 7901), Relay).serve_forever()
