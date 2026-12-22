"""Internal HTTP commands for the producer. Only the game server calls them, inside the
Docker network: the port is never published.

    POST /burst      {"session": "abc123", "count": 600}   ->  200 {"sent": 600}   (count is optional)
    POST /poison     {"session": "abc123"}                 ->  200 {"order": "<id>"}
    POST /duplicate  {"session": "abc123"}                 ->  200 {"order": "<id>"}
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from producer.producer import DEFAULT_BURST, Producer

MAX_BODY = 1024


def command_server(producer: Producer, host: str, port: int) -> ThreadingHTTPServer:
    routes = {
        "/burst": lambda body: {"sent": producer.burst(body.get("count", DEFAULT_BURST), session=body["session"])},
        "/poison": lambda body: {"order": producer.poison(body["session"]).id},
        "/duplicate": lambda body: {"order": producer.duplicate(body["session"]).id},
    }

    class Commands(BaseHTTPRequestHandler):
        def do_POST(self):
            route = routes.get(self.path)
            if route is None:
                return self.reply(404, {"error": "unknown command"})
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return self.reply(400, {"error": "missing or oversized body"})
            try:
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("body must be an object")  # noqa: TRY004 - answered as a 400, like any bad body
                result = route(body)
            except (ValueError, KeyError, TypeError) as error:
                return self.reply(400, {"error": str(error)})
            self.reply(200, result)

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
