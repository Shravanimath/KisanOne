"""Local server for KisanOne (serves API + /frontend on localhost).

Usage:
    python scripts/run_local_demo.py

Uses LocalJsonStore for local accounts/fields and fetches live hourly weather
from Open-Meteo for each field's stored latitude and longitude.
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

os.environ.setdefault("USE_LOCAL_STORE", "true")
os.environ.setdefault("USE_SAMPLE_DATA", "false")

from api.handler import handle_request  # noqa: E402
from checker.handler import run_check  # noqa: E402

FRONTEND_DIR = ROOT / "frontend"
API_PREFIXES = (
    "/health",
    "/catalog",
    "/crop-suggestions",
    "/auth",
    "/me",
    "/fields",
    "/fields-with-crops",
    "/plantings",
    "/my-risk",
    "/my-alerts",
    "/farmers",
    "/risk",
    "/simulate-cold-wave",
    "/alerts",
    "/feedback",
    "/feedback-summary",
)


class LocalDemoHandler(BaseHTTPRequestHandler):
    def _send_lambda_response(self, resp: dict) -> None:
        self.send_response(resp["statusCode"])
        for k, v in resp.get("headers", {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(resp.get("body", "").encode("utf-8"))

    def _invoke_api(self, method: str) -> None:
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else None

        # Convenience route for local testing: trigger the checker Lambda from UI or curl
        if method == "POST" and parsed.path.rstrip("/") == "/run-checker":
            summary = run_check(use_sample_data=None, clear_simulation_after=True)
            self._send_lambda_response({
                "statusCode": 200,
                "headers": {
                    "Content-Type": "application/json",
                    "Access-Control-Allow-Origin": "*",
                },
                "body": json.dumps(summary, ensure_ascii=False),
            })
            return

        req_headers = {k.lower(): v for k, v in self.headers.items()}
        event = {
            "requestContext": {"http": {"method": method, "path": parsed.path}},
            "queryStringParameters": query,
            "headers": req_headers,
            "body": raw_body,
        }
        try:
            resp = handle_request(event)
        except Exception as exc:
            print(f"[ERROR] {method} {parsed.path}: {exc}", file=sys.stderr)
            resp = {
                "statusCode": 500,
                "headers": {
                    "Content-Type": "application/json",
                    "Access-Control-Allow-Origin": "*",
                },
                "body": json.dumps({"error": f"Server error: {exc}"}),
            }
        self._send_lambda_response(resp)

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
        file_path = (FRONTEND_DIR / rel).resolve()
        if not str(file_path).startswith(str(FRONTEND_DIR.resolve())) or not file_path.is_file():
            self.send_error(404, "Not found")
            return
        mime, _ = mimetypes.guess_type(str(file_path))
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.end_headers()
        self.wfile.write(file_path.read_bytes())

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._invoke_api("OPTIONS")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if any(path == p or path.startswith(p + "/") for p in API_PREFIXES):
            self._invoke_api("GET")
        else:
            self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        self._invoke_api("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._invoke_api("DELETE")

    def do_PUT(self) -> None:  # noqa: N802
        self._invoke_api("PUT")


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), LocalDemoHandler)
    mode_label = "OFFLINE SAMPLE MODE" if os.environ["USE_SAMPLE_DATA"].lower() in ("1", "true", "yes") else "LIVE OPEN-METEO WEATHER"
    print(f"KisanOne local server running at http://127.0.0.1:{port} ({mode_label})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping local demo server.")


if __name__ == "__main__":
    main()
