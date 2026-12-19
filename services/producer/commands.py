"""Internal HTTP commands for the producer. Only the game server calls them, inside the
Docker network: the port is never published.

    POST /burst  {"count": 1000, "session": "abc123"}  ->  200 {"sent": 1000}
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from producer.producer import Producer

MAX_BODY = 1024


def command_server(producer: Producer, host: str, port: int) -> ThreadingHTTPServer:
    class Commands(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/burst":
                return self.reply(404, {"error": "unknown command"})
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return self.reply(400, {"error": "missing or oversized body"})
            try:
                body = json.loads(self.rfile.read(length))
                sent = producer.burst(body["count"], body["session"])
            except (ValueError, KeyError, TypeError) as error:
                return self.reply(400, {"error": str(error)})
            self.reply(200, {"sent": sent})

        def reply(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer((host, port), Commands)


def serve_in_background(server: ThreadingHTTPServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
