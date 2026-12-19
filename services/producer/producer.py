"""Sends orders to Kafka: a steady normal pace, and bursts when a player sabotages."""

import random
import re
import threading
import time

from confluent_kafka import Producer as KafkaProducer

from common.order import SABOTAGE_HEADER, SESSION_HEADER, TOPIC, new_order

MAX_BURST = 100_000
VALID_SESSION = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Producer:
    def __init__(self, bootstrap: str, topic: str = TOPIC, rng: random.Random | None = None):
        self.topic = topic
        self.rng = rng or random.Random()
        self.kafka = KafkaProducer({
            "bootstrap.servers": bootstrap,
            # Kafka's own producer idempotence: a retried send is never written twice.
            # Duplicates the game shows come from the sabotage, not from the network.
            "enable.idempotence": True,
            "acks": "all",
            "linger.ms": 5,
        })

    def send(self, headers: list[tuple[str, bytes]] | None = None):
        order = new_order(self.rng)
        while True:
            try:
                self.kafka.produce(self.topic, key=order.key, value=order.to_bytes(), headers=headers)
                break
            except BufferError:
                self.kafka.poll(0.05)  # the local queue is full: let it drain
        self.kafka.poll(0)
        return order

    def burst(self, count: int, session: str) -> int:
        """Sends `count` orders as fast as possible, tagged with the player's session."""
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_BURST:
            raise ValueError(f"count must be between 1 and {MAX_BURST}")
        if not isinstance(session, str) or not VALID_SESSION.fullmatch(session):
            raise ValueError("invalid session")
        headers = [(SABOTAGE_HEADER, b"burst"), (SESSION_HEADER, session.encode())]
        for _ in range(count):
            self.send(headers)
        self.kafka.flush(10)
        return count

    def normal_pace(self, per_second: float, stop: threading.Event):
        """Sends orders at a steady pace until `stop` is set. Keeps to the schedule, without drift."""
        interval = 1 / per_second
        next_at = time.monotonic()
        while not stop.is_set():
            self.send()
            next_at += interval
            wait = next_at - time.monotonic()
            if wait > 0:
                stop.wait(wait)
            elif wait < -1:
                next_at = time.monotonic()  # fell far behind (paused): don't catch up in a burst
        self.kafka.flush(10)

    def close(self):
        self.kafka.flush(10)
