#!/usr/bin/env python3
"""Crawler Surveillance Dashboard — localhost:2026"""

from __future__ import annotations

import json
import mimetypes
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from surveillance.analog_status import ANALOG_ROOT, collect_status as analog_status
from surveillance.digital_status import DIGITAL_ROOT, collect_status as digital_status
from surveillance.history import big_picture, get_timeline, ingest_logs
from surveillance.metrics import record_snapshot

PORT = 2026
SROOT = Path(__file__).resolve().parent
STATIC = SROOT / "static"
UPLOADS = SROOT / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)

MEDIA_ROOTS = {
    "digital": DIGITAL_ROOT,
    "analog": ANALOG_ROOT,
}


class SurveillanceHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        pass

    def _send_json(self, data: dict, code: int = 200) -> None:
        body = json.dumps(data, indent=2, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, cache: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        content = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        if not cache:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _serve_media(self, side: str, rel_path: str) -> None:
        root = MEDIA_ROOTS.get(side)
        if not root:
            self.send_error(404)
            return
        rel = unquote(rel_path).replace("\\", "/").lstrip("/")
        if ".." in rel.split("/"):
            self.send_error(403)
            return
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            self.send_error(403)
            return
        self._send_file(target, cache=True)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            return self._send_file(STATIC / "index.html")
        if path.startswith("/static/"):
            return self._send_file(STATIC / path.removeprefix("/static/"))
        if path.startswith("/api/media/digital/"):
            return self._serve_media("digital", path.removeprefix("/api/media/digital/"))
        if path.startswith("/api/media/analog/"):
            return self._serve_media("analog", path.removeprefix("/api/media/analog/"))
        if path == "/api/status":
            lines = int(parse_qs(parsed.query).get("log_lines", ["40"])[0])
            digital = digital_status()
            analog = analog_status()
            from surveillance.digital_status import LOG_FILE as DLOG
            from surveillance.analog_status import LOG_FILE as ALOG

            d_lines = (
                DLOG.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
                if DLOG.exists()
                else digital.get("log_tail", [])
            )
            a_lines = (
                ALOG.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
                if ALOG.exists()
                else analog.get("log_tail", [])
            )
            ingest_logs(d_lines, a_lines)
            digital["log_tail"] = d_lines[-lines:]
            analog["log_tail"] = a_lines[-lines:]
            bp = big_picture(digital, analog)
            sparklines = record_snapshot(digital, analog, bp)
            timeline = get_timeline(limit=60)
            return self._send_json({
                "server_time": datetime.now(timezone.utc).isoformat(),
                "big_picture": bp,
                "sparklines": sparklines,
                "timeline": timeline,
                "digital": digital,
                "analog": analog,
            })
        if path == "/api/timeline":
            limit = int(parse_qs(parsed.query).get("limit", ["60"])[0])
            return self._send_json({"timeline": get_timeline(limit=limit)})
        if path == "/api/health":
            return self._send_json({"ok": True, "port": PORT})
        self.send_error(404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return self._send_json({"error": "invalid JSON"}, 400)

        if parsed.path == "/api/upload/digital":
            dest = UPLOADS / "digital_overlay.json"
        elif parsed.path == "/api/upload/analog":
            dest = UPLOADS / "analog_overlay.json"
        elif parsed.path == "/api/upload/both":
            both = UPLOADS / "combined_overlay.json"
            both.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            if "digital" in payload:
                (UPLOADS / "digital_overlay.json").write_text(
                    json.dumps(payload["digital"], indent=2), encoding="utf-8"
                )
            if "analog" in payload:
                (UPLOADS / "analog_overlay.json").write_text(
                    json.dumps(payload["analog"], indent=2), encoding="utf-8"
                )
            return self._send_json({"ok": True, "saved": str(both)})
        else:
            return self._send_json({"error": "unknown endpoint"}, 404)

        payload["uploaded_at"] = datetime.now(timezone.utc).isoformat()
        dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self._send_json({"ok": True, "saved": str(dest)})


def main() -> None:
    STATIC.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), SurveillanceHandler)
    print(f"Crawler Surveillance -> http://localhost:{PORT}")
    print("  Left:  Digital (E:/Digital_KG)")
    print("  Right: Analog  (E:/Analog KG)")
    print("  API: GET /api/status | /api/media/{{digital|analog}}/path")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.shutdown()


if __name__ == "__main__":
    main()
