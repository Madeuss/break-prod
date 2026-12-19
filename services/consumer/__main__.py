"""python -m consumer  (from services/)

Environment: CONSUMER_NAME and DATABASE_URL are required; see consumer/settings.py for the rest.
"""

import signal
import threading
import time

from consumer.commands import command_server, serve_in_background
from consumer.consumer import OrderConsumer, log
from consumer.downtime import clear_marker, remaining_downtime
from consumer.settings import Settings


def main():
    settings = Settings.from_env()
    wait = remaining_downtime(settings.kill_marker_dir, settings.name, settings.downtime_seconds)
    if wait > 0:
        # Killed a moment ago: stay out of the group (and unreachable) for the rest of the downtime.
        log("down", consumer=settings.name, seconds=round(wait, 1))
        time.sleep(wait)
    clear_marker(settings.kill_marker_dir, settings.name)

    consumer = OrderConsumer(settings)
    serve_in_background(command_server(consumer, settings.commands_host, settings.commands_port))
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    consumer.run(stop)


if __name__ == "__main__":
    main()
