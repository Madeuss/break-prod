import time
import uuid
from pathlib import Path

import psycopg
import pytest
from confluent_kafka import Consumer, KafkaException, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic

BOOTSTRAP = "127.0.0.1:9094"


@pytest.fixture(scope="session")
def admin():
    client = AdminClient({"bootstrap.servers": BOOTSTRAP})
    try:
        client.list_topics(timeout=5)
    except KafkaException:
        pytest.skip("Kafka is not running: docker compose up -d")
    return client


@pytest.fixture
def topic(admin):
    """A throwaway topic shaped like `orders` (3 partitions), deleted afterwards."""
    name = f"test-{uuid.uuid4().hex[:8]}"
    admin.create_topics([NewTopic(name, num_partitions=3, replication_factor=1)])[name].result()
    yield name
    admin.delete_topics([name])[name].result()


def read_all(topic, expected, timeout=15, partitions=3):
    """Reads every message of `topic` from the start, without joining a consumer group."""
    consumer = Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": "test-reader", "enable.auto.commit": False})
    consumer.assign([TopicPartition(topic, p, 0) for p in range(partitions)])
    messages, deadline = [], time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            messages += [m for m in consumer.consume(500, timeout=0.5) if not m.error()]
            if len(messages) >= expected:
                # wait a moment more, so a test also catches messages beyond the expected count
                messages += [m for m in consumer.consume(500, timeout=0.5) if not m.error()]
                break
    finally:
        consumer.close()
    return messages


@pytest.fixture
def make_topic(admin):
    """Creates throwaway topics with the given number of partitions; deletes them afterwards."""
    created = []

    def make(partitions=3):
        name = f"test-{uuid.uuid4().hex[:8]}"
        admin.create_topics([NewTopic(name, num_partitions=partitions, replication_factor=1)])[name].result()
        created.append(name)
        return name

    yield make
    for name, future in admin.delete_topics(created).items():
        future.result()


def postgres_url(database="orders"):
    """Built from the repo's .env, the same file docker compose reads."""
    env = {}
    for line in (Path(__file__).parents[2] / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return f"postgresql://{env['POSTGRES_USER']}:{env['POSTGRES_PASSWORD']}@127.0.0.1:5433/{database}"


@pytest.fixture
def database():
    """A throwaway Postgres database, dropped afterwards."""
    try:
        admin_conn = psycopg.connect(postgres_url(), autocommit=True, connect_timeout=3)
    except (psycopg.OperationalError, FileNotFoundError):
        pytest.skip("Postgres is not running: docker compose up -d")
    name = f"test_{uuid.uuid4().hex[:8]}"
    admin_conn.execute(f"CREATE DATABASE {name}")
    yield postgres_url(name)
    admin_conn.execute(f"DROP DATABASE {name} WITH (FORCE)")
    admin_conn.close()
