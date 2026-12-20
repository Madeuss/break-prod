"""Idempotent writes: an order id can only be processed once, whoever sends it again."""

import time

import psycopg

from common.order import Order

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_orders (
    id              uuid PRIMARY KEY,
    customer        text        NOT NULL,
    amount_cents    integer     NOT NULL,
    created_at      timestamptz NOT NULL,
    processed_at    timestamptz NOT NULL DEFAULT now(),
    kafka_partition integer     NOT NULL,
    kafka_offset    bigint      NOT NULL,
    consumer        text        NOT NULL
);
CREATE TABLE IF NOT EXISTS blocked_duplicates (
    id         bigserial   PRIMARY KEY,
    order_id   uuid        NOT NULL,
    session    text,
    blocked_at timestamptz NOT NULL DEFAULT now(),
    consumer   text        NOT NULL
);
-- The game server counts both tables per round, several times a second.
CREATE INDEX IF NOT EXISTS processed_orders_processed_at ON processed_orders (processed_at);
CREATE INDEX IF NOT EXISTS blocked_duplicates_blocked_at ON blocked_duplicates (blocked_at);
"""
SCHEMA_LOCK = 7_311  # any constant: makes three consumers starting together create the schema one at a time


class Database:
    def __init__(self, url: str, consumer: str):
        self.url = url
        self.consumer = consumer
        self.conn = None

    def connect(self):
        """Connects, waiting for Postgres if it is still starting or briefly down."""
        wait = 0.2
        while True:
            try:
                self.conn = psycopg.connect(self.url, autocommit=True)
                return
            except psycopg.OperationalError:
                time.sleep(wait)
                wait = min(wait * 2, 3)

    def ensure_schema(self):
        with self.conn.transaction():
            self.conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            self.conn.execute(SCHEMA)

    def record(self, order: Order, partition: int, offset: int, session: str | None) -> bool:
        """True if the order is new. False if it was already processed: the duplicate is blocked and logged."""
        with self.conn.transaction():
            row = self.conn.execute(
                """INSERT INTO processed_orders
                       (id, customer, amount_cents, created_at, kafka_partition, kafka_offset, consumer)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO NOTHING
                   RETURNING id""",
                (order.id, order.customer, order.amount_cents, order.created_at, partition, offset, self.consumer),
            ).fetchone()
            if row is None:
                self.conn.execute(
                    "INSERT INTO blocked_duplicates (order_id, session, consumer) VALUES (%s, %s, %s)",
                    (order.id, session, self.consumer),
                )
            return row is not None

    def close(self):
        if self.conn is not None:
            self.conn.close()
