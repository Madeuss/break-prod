"""The order consumer: one member of the group, writing idempotently to Postgres,
retrying failures briefly and sending what never works to the dead letter queue."""

import json
import threading
import time

import psycopg
from confluent_kafka import Consumer as KafkaConsumer
from confluent_kafka import Producer as KafkaProducer

from common.order import SESSION_HEADER, header_dict, parse_order
from consumer.database import Database
from consumer.settings import Settings


def log(event: str, **fields):
    print(json.dumps({"t": round(time.time(), 3), "event": event, **fields}), flush=True)


class OrderConsumer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.database = Database(settings.database_url, settings.name)
        self.partitions: set[int] = set()
        self.counts = {"processed": 0, "duplicates": 0, "dead_lettered": 0}

    def run(self, stop: threading.Event):
        s = self.settings
        self.database.connect()
        self.database.ensure_schema()
        self.dlq = KafkaProducer({"bootstrap.servers": s.kafka_bootstrap, "enable.idempotence": True, "acks": "all"})
        kafka = KafkaConsumer({
            "bootstrap.servers": s.kafka_bootstrap,
            "group.id": s.group_id,
            # The new consumer group protocol (KIP-848): the broker owns the session timeout
            # and heartbeat interval, and moves only the partitions that need to move.
            # No group.instance.id on purpose: static membership would hide the reassignment.
            "group.protocol": "consumer",
            "client.id": s.name,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        })
        kafka.subscribe([s.topic], on_assign=self._assigned, on_revoke=self._revoked, on_lost=self._revoked)
        log("started", consumer=s.name)
        try:
            while not stop.is_set():
                message = kafka.poll(0.2)
                if message is None:
                    continue
                if message.error():
                    log("kafka_error", error=str(message.error()))
                    continue
                self.handle(message)
                # Only after the database transaction (or the DLQ write): at-least-once delivery,
                # made safe by the idempotent write.
                kafka.commit(message=message, asynchronous=True)
        finally:
            kafka.close()  # a clean stop leaves the group at once; a kill does not get here
            self.dlq.flush(5)
            self.database.close()

    def handle(self, message):
        started = time.monotonic()
        time.sleep(self.settings.processing_delay_ms / 1000)
        headers = header_dict(message.headers())
        delays = list(self.settings.retry_delays_ms) + [None]
        for attempt, delay in enumerate(delays, start=1):
            try:
                order = parse_order(message.value())
                if self._record(order, message, headers.get(SESSION_HEADER)):
                    self.counts["processed"] += 1
                else:
                    self.counts["duplicates"] += 1
                    log("duplicate_blocked", order=order.id, session=headers.get(SESSION_HEADER))
                return
            except Exception as error:  # noqa: BLE001 - anything but a lost database connection is a failed attempt
                if delay is None:
                    self._dead_letter(message, error, attempt, started)
                    return
                time.sleep(delay / 1000)

    def _record(self, order, message, session) -> bool:
        while True:
            try:
                return self.database.record(order, message.partition(), message.offset(), session)
            except psycopg.OperationalError:
                # Postgres is unreachable: the order is fine, so wait instead of sending it to the DLQ.
                log("database_unavailable")
                self.database.connect()

    def _dead_letter(self, message, error, attempts, started):
        elapsed_ms = round((time.monotonic() - started) * 1000)
        headers = list(message.headers() or []) + [
            ("error", str(error)[:200].encode()),
            ("attempts", str(attempts).encode()),
            ("failed_after_ms", str(elapsed_ms).encode()),
            ("source", f"{message.topic()}/{message.partition()}/{message.offset()}".encode()),
            ("consumer", self.settings.name.encode()),
        ]
        self.dlq.produce(self.settings.dlq_topic, key=message.key(), value=message.value(), headers=headers)
        self.dlq.flush(5)
        self.counts["dead_lettered"] += 1
        log("dead_lettered", source=f"{message.partition()}/{message.offset()}", error=str(error)[:200],
            attempts=attempts, failed_after_ms=elapsed_ms)

    def _assigned(self, _, partitions):
        self.partitions |= {p.partition for p in partitions}
        log("assigned", partitions=sorted(self.partitions))

    def _revoked(self, _, partitions):
        self.partitions -= {p.partition for p in partitions}
        log("revoked", partitions=sorted(self.partitions))
