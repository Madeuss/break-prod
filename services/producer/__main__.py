"""python -m producer  (from services/)

Environment:
  KAFKA_BOOTSTRAP   default 127.0.0.1:9094
  NORMAL_RATE       orders per second, default 20
  COMMANDS_HOST     default 127.0.0.1 (0.0.0.0 inside Docker, with the port unpublished)
  COMMANDS_PORT     default 8081
"""

import os
import signal
import threading

from producer.commands import command_server, serve_in_background
from producer.producer import Producer


def main():
    producer = Producer(os.environ.get("KAFKA_BOOTSTRAP", "127.0.0.1:9094"))
    server = command_server(producer, os.environ.get("COMMANDS_HOST", "127.0.0.1"),
                            int(os.environ.get("COMMANDS_PORT", "8081")))
    serve_in_background(server)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    print(f"producing; commands on {server.server_address}", flush=True)
    producer.normal_pace(float(os.environ.get("NORMAL_RATE", "20")), stop)
    server.shutdown()


if __name__ == "__main__":
    main()
