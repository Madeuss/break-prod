"""python -m game  (from services/)

Environment: DATABASE_URL is required; KAFKA_BOOTSTRAP, PRODUCER_URL, CONSUMERS, TRUST_PROXY,
HOST (default 127.0.0.1) and PORT (default 8090) are optional.
"""

import os
import time

import uvicorn

from game.app import create_app
from game.commands import Commands
from game.monitor import Monitor
from game.rules import Referee, Rules
from game.settings import Settings


def build_app():
    settings = Settings.from_env()
    referee = Referee(Rules(), start=time.time())
    monitor = Monitor(settings.kafka_bootstrap, settings.database_url, settings.consumer_urls,
                      round_started_at=lambda: referee.round(time.time()).started_at,
                      interval=1 / settings.sample_hz)
    return create_app(settings, referee, monitor, Commands(settings.producer_url, settings.consumer_urls))


if __name__ == "__main__":
    uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8090")),
                proxy_headers=False, log_level="warning")
