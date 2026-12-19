"""Sends orders to Kafka: a steady normal pace, plus the sabotages players trigger."""

import json
import random
import re
import threading
import time
from dataclasses import asdict

from confluent_kafka import Producer as KafkaProducer

from common.order import SABOTAGE_HEADER, SESSION_HEADER, TOPIC, Order, new_order

MAX_BURST = 100_000
# Measured on 2026-12-19 with 40 ms per message and 20 orders/s of normal traffic: three
# consumers clear 600 in about 13 s (inside the 20 s recovery break); two take 33 to 61 s,
# depending on how the random customers spread over the partitions.
DEFAULT_BURST = 600
VALID_SESSION = re.compile(r"[A-Za-z0-9_-]{1,64}")


def check_session(session) -> str:
    if not isinstance(session, str) or not VALID_SESSION.fullmatch(session):
        raise ValueError("invalid session")
    return session


def sabotage_headers(kind: str, session: str) -> list[tuple[str, bytes]]:
    return [(SABOTAGE_HEADER, kind.encode()), (SESSION_HEADER, check_session(session).encode())]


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

    def send(self, headers: list[tuple[str, bytes]] | None = None, order: Order | None = None,
             value: bytes | None = None) -> Order:
        order = order or new_order(self.rng)
        value = value if value is not None else order.to_bytes()
        while True:
            try:
                self.kafka.produce(self.topic, key=order.key, value=value, headers=headers)
                break
            except BufferError:
                self.kafka.poll(0.05)  # the local queue is full: let it drain
        self.kafka.poll(0)
        return order

    def burst(self, count: int = DEFAULT_BURST, *, session: str) -> int:
        """Sends `count` orders as fast as possible, tagged with the player's session."""
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_BURST:
            raise ValueError(f"count must be between 1 and {MAX_BURST}")
        headers = sabotage_headers("burst", session)
        for _ in range(count):
            self.send(headers)
        self.kafka.flush(10)
        return count

    def poison(self, session: str) -> Order:
        """Sends an order no consumer can process: the amount is text, not cents."""
        order = new_order(self.rng)
        broken = asdict(order) | {"amount_cents": f"{order.amount_cents / 100:.2f}".replace(".", ",")}
        self.send(sabotage_headers("poison", session), order, json.dumps(broken).encode())
        self.kafka.flush(10)
        return order

    def duplicate(self, session: str) -> Order:
        """Sends the same order twice, like a client retrying after a timeout."""
        headers = sabotage_headers("duplicate", session)
        order = self.send(headers)
        self.send(headers, order)
        self.kafka.flush(10)
        return order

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
