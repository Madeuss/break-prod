"""Internal HTTP commands for a consumer. Only the game server calls them, inside the
Docker network: the port is never published, and nothing here talks to Docker.

    GET  /health  ->  200 {"name": "consumer-1", "partitions": [0], "processed": 120, ...}
    POST /kill    ->  202, then the process exits at once, without leaving the group.
                      Docker restarts it; the kill marker keeps it away for the downtime.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from consumer.consumer import OrderConsumer, log
from consumer.downtime import mark_killed


def command_server(consumer: OrderConsumer, host: str, port: int, exit=os._exit) -> ThreadingHTTPServer:
    settings = consumer.settings

    class Commands(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/health":
                return self.reply(404, {"error": "unknown command"})
            self.reply(200, {"name": settings.name, "partitions": sorted(consumer.partitions), **consumer.counts})

        def do_POST(self):
            if self.path != "/kill":
                return self.reply(404, {"error": "unknown command"})
            mark_killed(settings.kill_marker_dir, settings.name)
            self.reply(202, {"killed": settings.name})
            self.wfile.flush()
            log("killed", consumer=settings.name)
            # Like a crash: no consumer.close(), so the group only notices after the session timeout.
            exit(1)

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
