"""Integration fixtures: a real Kafka broker and a real Postgres, started with testcontainers
once per test run, only if a test asks for them.

Both are built from docker-compose.yml itself (the images, the broker settings and the script
that creates the topics), so these tests check the configuration the game runs with, not a copy.
They need Docker and nothing else: not the compose stack, not a .env. test_stack.py is different,
it checks the running compose stack end to end."""

import os
import re
import socket
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest
import yaml
from confluent_kafka import Consumer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic

from consumer.consumer import OrderConsumer
from consumer.settings import Settings
from producer.producer import Producer

COMPOSE_FILE = Path(__file__).parents[2] / "docker-compose.yml"
STARTUP_TIMEOUT = 90


def compose_file() -> dict:
    return yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))


def resolve(value) -> str:
    """Applies compose's ${NAME:-default} with the default, and turns $$ back into $."""
    value = re.sub(r"\$\{[A-Z_]+:-([^}]*)\}", r"\1", str(value))
    return value.replace("$$", "$")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(condition, timeout=STARTUP_TIMEOUT, what="the container"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.5)
    raise TimeoutError(f"{what} did not get ready in {timeout} s")


@pytest.fixture(scope="session")
def docker():
    try:
        from testcontainers.core.container import DockerContainer
        from testcontainers.core.docker_client import DockerClient
        DockerClient().client.ping()
    except Exception as error:  # no daemon, no socket, no permission: all mean the same here
        # Locally a missing Docker skips these tests; in CI it must fail, or the run would pass on nothing.
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Docker is not available for the integration tests: {error}")
    return DockerContainer


@pytest.fixture(scope="session")
def kafka(docker):
    """The broker from docker-compose.yml, with the topics its `topics` service creates.
    Returns the bootstrap address for clients on this machine."""
    compose = compose_file()["services"]
    env = {name: resolve(value) for name, value in compose["kafka"]["environment"].items()}
    # Inside the compose network the broker is called "kafka"; alone in its container it is localhost.
    env = {name: value.replace("kafka:", "localhost:") for name, value in env.items()}
    # The advertised address must be the one the tests dial, so the host port is chosen up front.
    port = free_port()
    env["KAFKA_ADVERTISED_LISTENERS"] = f"INTERNAL://localhost:9092,EXTERNAL://127.0.0.1:{port}"

    container = docker(compose["kafka"]["image"]).with_envs(**env).with_bind_ports(9094, port)
    container.start()
    try:
        ready = compose["kafka"]["healthcheck"]["test"][-1]
        wait_until(lambda: container.exec(["bash", "-c", ready]).exit_code == 0, what="Kafka")
        topics = resolve(compose["topics"]["command"][0]).replace("kafka:9092", "localhost:9092")
        result = container.exec(["bash", "-c", topics])
        assert result.exit_code == 0, result.output.decode()
        yield f"127.0.0.1:{port}"
    finally:
        container.stop()


@pytest.fixture(scope="session")
def postgres(docker):
    """The Postgres image from docker-compose.yml, with throwaway credentials.
    Returns a function that builds the URL of one of its databases."""
    compose = compose_file()["services"]
    user, password, port = "test", uuid.uuid4().hex, free_port()
    container = (docker(compose["postgres"]["image"])
                 .with_envs(POSTGRES_DB="orders", POSTGRES_USER=user, POSTGRES_PASSWORD=password)
                 .with_bind_ports(5432, port))
    container.start()

    def url(database="orders"):
        return f"postgresql://{user}:{password}@127.0.0.1:{port}/{database}"

    def accepts_connections():
        # The image first runs a setup server on a socket only, so a TCP connection means the real one is up.
        try:
            psycopg.connect(url(), connect_timeout=2).close()
            return True
        except psycopg.OperationalError:
            return False

    try:
        wait_until(accepts_connections, what="Postgres")
        yield url
    finally:
        container.stop()


@pytest.fixture(scope="session")
def admin(kafka):
    client = AdminClient({"bootstrap.servers": kafka})
    client.list_topics(timeout=10)
    return client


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
    for future in admin.delete_topics(created).values():
        future.result()


@pytest.fixture
def topic(make_topic):
    """A throwaway topic shaped like `orders` (3 partitions), deleted afterwards."""
    return make_topic(3)


@pytest.fixture
def database(postgres):
    """A throwaway Postgres database, dropped afterwards."""
    name = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(postgres(), autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")
    yield postgres(name)
    with psycopg.connect(postgres(), autocommit=True) as conn:
        conn.execute(f"DROP DATABASE {name} WITH (FORCE)")


def read_all(bootstrap, topic, expected, timeout=15, partitions=3):
    """Reads every message of `topic` from the start, without joining a consumer group."""
    consumer = Consumer({"bootstrap.servers": bootstrap, "group.id": "test-reader", "enable.auto.commit": False})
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


def wait_for(condition, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def running(kafka, make_topic, database, tmp_path):
    """One order consumer running in a thread against throwaway topics and a throwaway database.
    Yields the consumer, a producer for its topic and a connection to its database."""
    topic, dlq = make_topic(3), make_topic(1)
    settings = Settings(name="consumer-test", kafka_bootstrap=kafka, database_url=database,
                        group_id=f"test-group-{uuid.uuid4().hex[:8]}", topic=topic, dlq_topic=dlq,
                        processing_delay_ms=5, kill_marker_dir=str(tmp_path))
    consumer = OrderConsumer(settings)
    stop = threading.Event()
    thread = threading.Thread(target=consumer.run, args=(stop,))
    thread.start()
    producer, db = Producer(kafka, topic), None
    try:
        assert wait_for(lambda: len(consumer.partitions) == 3), "the consumer never got its partitions"
        db = psycopg.connect(database, autocommit=True)
        yield consumer, producer, db
    finally:
        stop.set()
        thread.join(10)
        producer.close()
        if db is not None:
            db.close()
