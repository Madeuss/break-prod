"""Samples the real system about four times a second: Kafka (lag and partition owners),
Postgres (processed orders and blocked duplicates) and each consumer's /health.

Health runs apart from the rest, one thread per consumer, and a process counts as down as
soon as it has not answered for HEALTH_GRACE seconds. A robot must fall the moment its process
dies, even if a call hangs: while a container restarts, Docker's DNS can take seconds to
answer, and no HTTP timeout covers name resolution."""

import threading
import time
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

import httpx
import psycopg
from confluent_kafka import Consumer, KafkaException, TopicPartition
from confluent_kafka.admin import AdminClient

from common.group_state import partition_offsets, partition_owners
from common.order import DLQ_TOPIC, SESSION_HEADER, TOPIC, header_dict
from consumer.settings import GROUP_ID

PARTITIONS = 3
KAFKA_TIMEOUT = 1.0
HEALTH_GRACE = 0.6


@dataclass
class Snapshot:
    sampled_at: float
    # {"id", "lag", "owner", "end_offset", "committed_offset", "dead_lettered", "duplicates_blocked"}:
    # owner is None while nobody has it; dead_lettered counts ever, duplicates_blocked this round.
    partitions: list[dict]
    consumers: list[dict]  # {"name", "process_up", "in_group", "partitions"}
    processed: int  # orders written to Postgres this round
    duplicates_blocked: int  # this round
    dlq_total: int  # messages in the dead letter queue, ever
    dlq_by_session: dict[str, int] = field(default_factory=dict)  # this round
    duplicates_by_session: dict[str, int] = field(default_factory=dict)  # this round
    errors: list[str] = field(default_factory=list)

    @property
    def total_lag(self) -> int:
        return sum(p["lag"] for p in self.partitions)


def source_partition(headers: dict[str, str]) -> int | None:
    """The partition a dead-lettered message came from: the consumer writes `source` as topic/partition/offset."""
    try:
        return int(headers.get("source", "").split("/")[1])
    except (IndexError, ValueError):
        return None


class Monitor:
    def __init__(self, kafka_bootstrap: str, database_url: str, consumer_urls: dict[str, str],
                 round_started_at, interval: float = 0.25, group: str = GROUP_ID,
                 topic: str = TOPIC, dlq_topic: str = DLQ_TOPIC):
        self.admin = AdminClient({"bootstrap.servers": kafka_bootstrap})
        self.database_url = database_url
        self.consumer_urls = consumer_urls
        self.round_started_at = round_started_at  # callable: wall-clock start of the current round
        self.interval, self.group, self.topic = interval, group, topic
        self.dlq = Consumer({"bootstrap.servers": kafka_bootstrap, "group.id": "game-dlq-reader",
                             "enable.auto.commit": False})
        self.dlq.assign([TopicPartition(dlq_topic, 0, 0)])
        self.dlq_seen: list[tuple[float, str | None, int | None]] = []  # (timestamp, session, source partition)
        self.http = httpx.Client(timeout=0.2)
        self.db = None
        self.answered_at: dict[str, float] = {}  # monotonic time of each consumer's last good /health
        self._sampled: Snapshot | None = None
        self.listeners = []  # called with each new snapshot, from the sampling thread
        self._stop = threading.Event()

    @property
    def health(self) -> dict[str, bool]:
        now = time.monotonic()
        return {name: now - self.answered_at.get(name, -HEALTH_GRACE) < HEALTH_GRACE for name in self.consumer_urls}

    @property
    def latest(self) -> Snapshot | None:
        """The last Kafka and Postgres sample, with the freshest health of each process."""
        sampled = self._sampled
        if sampled is None:
            return None
        health = self.health
        return replace(sampled, consumers=[c | {"process_up": health.get(c["name"], False)}
                                           for c in sampled.consumers])

    def start(self):
        for name, url in self.consumer_urls.items():
            threading.Thread(target=self._every, args=(lambda n=name, u=url: self.check_health(n, u),),
                             daemon=True, name=f"health-{name}").start()
        threading.Thread(target=self._loop, daemon=True, name="monitor").start()

    def stop(self):
        self._stop.set()

    def _every(self, work):
        while not self._stop.is_set():
            started = time.monotonic()
            work()
            self._stop.wait(max(0.0, self.interval - (time.monotonic() - started)))

    def check_health(self, name: str, url: str):
        try:
            if self.http.get(f"{url}/health").status_code == 200:
                self.answered_at[name] = time.monotonic()
        except httpx.HTTPError:
            pass

    def _loop(self):
        def work():
            self._sampled = self.sample()
            snapshot = self.latest
            for listener in self.listeners:
                listener(snapshot)
        self._every(work)

    def sample(self) -> Snapshot:
        errors = []
        round_start = self.round_started_at()
        health = self.health
        try:
            owners = partition_owners(self.admin, self.group, self.topic, timeout=KAFKA_TIMEOUT)
            offsets = partition_offsets(self.admin, self.group, self.topic, PARTITIONS, timeout=KAFKA_TIMEOUT)
        except (KafkaException, FutureTimeout) as error:
            # Keep showing the last known picture instead of blanking the map; `healthy` goes false.
            previous = self._sampled.partitions if self._sampled else []
            owners = {p["id"]: p["owner"] for p in previous if p["owner"]}
            offsets = {p["id"]: (p["end_offset"], p["committed_offset"]) for p in previous}
            errors.append(f"kafka: {error or 'timed out'}")
        processed, duplicates, duplicates_by_session, duplicates_by_partition = self._database(round_start, errors)
        self._read_dlq()
        dlq_by_session: dict[str, int] = {}
        dlq_by_partition: dict[int, int] = {}
        for timestamp, session, partition in self.dlq_seen:
            dlq_by_partition[partition] = dlq_by_partition.get(partition, 0) + 1
            if timestamp >= round_start and session:
                dlq_by_session[session] = dlq_by_session.get(session, 0) + 1
        partitions = []
        for p in range(PARTITIONS):
            end, committed = offsets.get(p, (0, 0))
            partitions.append({"id": p, "lag": end - committed, "owner": owners.get(p),
                               "end_offset": end, "committed_offset": committed,
                               "dead_lettered": dlq_by_partition.get(p, 0),
                               "duplicates_blocked": duplicates_by_partition.get(p, 0)})
        return Snapshot(
            sampled_at=time.time(),
            partitions=partitions,
            consumers=[{"name": name,
                        "process_up": health[name],
                        "in_group": name in owners.values(),
                        "partitions": sorted(p for p, owner in owners.items() if owner == name)}
                       for name in self.consumer_urls],
            processed=processed,
            duplicates_blocked=duplicates,
            dlq_total=len(self.dlq_seen),
            dlq_by_session=dlq_by_session,
            duplicates_by_session=duplicates_by_session,
            errors=errors,
        )

    def _database(self, round_start: float, errors: list[str]):
        since = datetime.fromtimestamp(round_start, timezone.utc)
        try:
            if self.db is None or self.db.closed:
                self.db = psycopg.connect(self.database_url, autocommit=True, connect_timeout=2)
            processed = self.db.execute(
                "SELECT count(*) FROM processed_orders WHERE processed_at >= %s", (since,)).fetchone()[0]
            rows = self.db.execute(
                "SELECT session, count(*) FROM blocked_duplicates WHERE blocked_at >= %s GROUP BY session",
                (since,)).fetchall()
            # A duplicate goes to the same partition as the order it repeats: same customer, same key.
            by_partition = dict(self.db.execute(
                "SELECT p.kafka_partition, count(*) FROM blocked_duplicates b "
                "JOIN processed_orders p ON p.id = b.order_id WHERE b.blocked_at >= %s GROUP BY 1",
                (since,)).fetchall())
        except psycopg.Error as error:
            errors.append(f"postgres: {error}")
            if self.db is not None:
                self.db.close()
            return 0, 0, {}, {}
        by_session = {session: count for session, count in rows if session}
        return processed, sum(count for _, count in rows), by_session, by_partition

    def _read_dlq(self):
        for message in self.dlq.consume(1000, timeout=0):
            if not message.error():
                _, timestamp_ms = message.timestamp()
                headers = header_dict(message.headers())
                self.dlq_seen.append((timestamp_ms / 1000, headers.get(SESSION_HEADER), source_partition(headers)))
