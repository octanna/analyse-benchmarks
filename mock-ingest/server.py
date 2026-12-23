"""Local stand-in for the hosted analytics APIs, used only by the benchmark.

Serves over HTTPS (both plugins refuse plain http):

  Analyse (useanalyse.com)   POST /api/v1/ingest -> 202 {accepted, batch_id}
  analyse.net (gateway)      GET  /v1/verify     -> 200 key accepted, default config
                             POST /v1/ingest     -> 200 {accepted}
                             GET  /v1/notices    -> 200 no notices
                             GET  /v1/categories -> 200 no categories

Every answer waits INGEST_DELAY_MS first, standing in for internet
round-trip time. Every request is logged to a JSONL file so egress can be
counted. It never forwards anything anywhere and holds no real account data.
"""
import gzip
import json
import os
import ssl
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG_PATH = os.environ.get("INGEST_LOG", "/out/ingest.jsonl")
DELAY_MS = int(os.environ.get("INGEST_DELAY_MS", "60"))
PORT = int(os.environ.get("INGEST_PORT", "8443"))
# ok: answer 202. error: answer 503 (API down behind a load balancer).
# hang: hold the request for HANG_S seconds before answering 503 (API stalled).
MODE = os.environ.get("INGEST_MODE", "ok")
HANG_S = float(os.environ.get("INGEST_HANG_S", "30"))
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep stdout quiet
        pass

    def _header_bytes(self):
        # Request line + headers as sent on the wire (approximately).
        return len(self.requestline) + 2 + sum(len(k) + len(v) + 4 for k, v in self.headers.items()) + 2

    def _record(self, body, status, resp_len):
        events = None
        online = None
        types = {}
        if body:
            try:
                doc = json.loads(body)
                evs = doc.get("events") or []
                events = len(evs)
                online = len(doc.get("online") or [])
                for e in evs:
                    t = e.get("type") or e.get("name") or "?"
                    types[t] = types.get(t, 0) + 1
            except Exception:
                pass
        row = {
            "t": time.time(),
            "method": self.command,
            "path": self.path,
            "header_bytes": self._header_bytes(),
            "body_bytes": getattr(self, "_wire_len", len(body)),  # as sent (compressed)
            "json_bytes": len(body),
            "gzip": (self.headers.get("Content-Encoding") or "").lower() == "gzip",
            "resp_bytes": resp_len,
            "status": status,
            "events": events,
            "online": online,
            "types": types,
        }
        with lock:
            with open(LOG_PATH, "a") as f:
                f.write(json.dumps(row) + "\n")

    def _send(self, status, payload):
        data = json.dumps(payload).encode()
        if DELAY_MS:
            time.sleep(DELAY_MS / 1000)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return len(data)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        wire = self.rfile.read(n) if n else b""
        body = wire
        if (self.headers.get("Content-Encoding") or "").lower() == "gzip" and wire:
            try:
                body = gzip.decompress(wire)
            except OSError:
                pass
        self._wire_len = len(wire)
        path = self.path.split("?")[0].rstrip("/")
        if MODE in ("error", "hang") and path in ("/api/v1/ingest", "/v1/ingest"):
            if MODE == "hang":
                time.sleep(HANG_S)
            resp = self._send(503, {"error": "unavailable"})
            self._record(body, 503, resp)
            return
        if self.path.rstrip("/") == "/api/v1/ingest":
            batch_id = str(uuid.uuid4())
            try:
                batch_id = json.loads(body).get("batch_id") or batch_id
            except Exception:
                pass
            accepted = 0
            try:
                accepted = len(json.loads(body).get("events") or [])
            except Exception:
                pass
            resp = self._send(202, {"accepted": accepted, "batch_id": batch_id})
            self._record(body, 202, resp)
        elif path == "/v1/ingest":
            accepted = 0
            try:
                accepted = len(json.loads(body).get("events") or [])
            except Exception:
                pass
            # Must be 200: the plugin treats any other status as a failed
            # delivery and sends the same batch again.
            resp = self._send(200, {"accepted": accepted})
            self._record(body, 200, resp)
        else:
            resp = self._send(404, {"error": "not found"})
            self._record(body, 404, resp)

    def do_GET(self):
        self._wire_len = 0
        path = self.path.split("?")[0].rstrip("/")
        if path == "/v1/verify":
            # A valid key for a benchmark game with no experiments. The two
            # intervals are the plugin's own built-in defaults.
            status, payload = 200, {
                "game": {"id": "bench", "name": "Benchmark"},
                "config": {"experiments": [], "heartbeat_s": 30, "session_grace_s": 30},
            }
        elif path == "/v1/notices":
            status, payload = 200, {"notices": [], "cursor": None}
        elif path == "/v1/categories":
            status, payload = 200, {"categories": []}
        elif path.startswith("/api/v1/server") or path.startswith("/v1/"):
            status, payload = 404, {"error": "not found"}
        else:
            status, payload = 200, {"ok": True}
        resp = self._send(status, payload)
        self._record(b"", status, resp)


def main():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    open(LOG_PATH, "a").close()
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("/certs/ingest.crt", "/certs/ingest.key")
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    print(f"mock ingest on :{PORT}, mode {MODE}, delay {DELAY_MS} ms, log {LOG_PATH}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
