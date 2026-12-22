import json
import urllib.request

import pytest

from common.group_state import partition_lag
from common.order import InvalidOrder, header_dict, new_order, parse_order
from conftest import read_all, wait_for
from consumer.commands import command_server, serve_in_background
from consumer.consumer import OrderConsumer
from consumer.downtime import clear_marker, mark_killed, remaining_downtime
from consumer.settings import Settings


# --- without Kafka -------------------------------------------------------------

def test_retries_must_add_up_to_under_two_seconds():
    Settings(name="c", kafka_bootstrap="x", database_url="x", retry_delays_ms=(100, 200, 400, 800))
    with pytest.raises(ValueError):
        Settings(name="c", kafka_bootstrap="x", database_url="x", retry_delays_ms=(1000, 1000))


def test_settings_come_from_the_environment():
    s = Settings.from_env({"CONSUMER_NAME": "consumer-2", "DATABASE_URL": "postgresql://x",
                           "PROCESSING_DELAY_MS": "25", "RETRY_DELAYS_MS": "50,100", "DOWNTIME_SECONDS": "4"})
    assert (s.name, s.processing_delay_ms, s.retry_delays_ms, s.downtime_seconds) == ("consumer-2", 25, (50, 100), 4)
    assert Settings.from_env({"CONSUMER_NAME": "c", "DATABASE_URL": "x"}).processing_delay_ms == 40


def test_a_valid_order_parses_and_a_poison_one_does_not():
    order = new_order()
    assert parse_order(order.to_bytes()) == order
    for bad in (b"not json", b"[]", b"{}", None,
                json.dumps({**json.loads(order.to_bytes()), "amount_cents": "12,50"}).encode(),
                json.dumps({**json.loads(order.to_bytes()), "amount_cents": -1}).encode(),
                json.dumps({**json.loads(order.to_bytes()), "id": "not-a-uuid"}).encode()):
        with pytest.raises(InvalidOrder):
            parse_order(bad)


def test_a_killed_consumer_stays_down_only_while_the_marker_is_recent(tmp_path):
    d = str(tmp_path)
    assert remaining_downtime(d, "consumer-1", 10, now=1000) == 0
    mark_killed(d, "consumer-1", now=1000)
    assert remaining_downtime(d, "consumer-1", 10, now=1003) == pytest.approx(7)
    assert remaining_downtime(d, "consumer-1", 10, now=1011) == 0
    assert remaining_downtime(d, "consumer-2", 10, now=1003) == 0  # each consumer has its own marker
    clear_marker(d, "consumer-1")
    assert remaining_downtime(d, "consumer-1", 10, now=1003) == 0


# --- with a real Kafka and Postgres (testcontainers, see conftest.py) ------

def test_orders_are_processed_once_even_when_sent_twice(running):
    consumer, producer, db = running
    for _ in range(30):
        producer.send()
    producer.duplicate("player-dup")
    producer.close()
    assert wait_for(lambda: consumer.counts["processed"] + consumer.counts["duplicates"] == 32)
    assert db.execute("SELECT count(*) FROM processed_orders").fetchone()[0] == 31
    assert db.execute("SELECT session FROM blocked_duplicates").fetchall() == [("player-dup",)]


def test_a_poison_message_goes_to_the_dlq_within_two_seconds(running):
    consumer, producer, db = running
    poisoned = producer.poison("player-poison")
    producer.send()
    assert wait_for(lambda: consumer.counts["dead_lettered"] == 1 and consumer.counts["processed"] == 1)
    [message] = read_all(consumer.settings.kafka_bootstrap, consumer.settings.dlq_topic, 1, timeout=5, partitions=1)
    headers = header_dict(message.headers())
    assert headers["sabotage"] == "poison" and headers["session"] == "player-poison"
    assert headers["attempts"] == "5"
    assert int(headers["failed_after_ms"]) < 2000
    assert "amount_cents" in headers["error"]
    assert json.loads(message.value())["id"] == poisoned.id
    assert db.execute("SELECT count(*) FROM processed_orders").fetchone()[0] == 1  # the poison never got in


def test_the_group_commits_what_it_processed(running, admin):
    consumer, producer, _ = running
    for _ in range(20):
        producer.send()
    producer.close()
    assert wait_for(lambda: sum(partition_lag(admin, consumer.settings.group_id, consumer.settings.topic).values()) == 0)


def test_the_kill_command_leaves_a_marker_and_exits(tmp_path):
    settings = Settings(name="consumer-9", kafka_bootstrap="x", database_url="x", kill_marker_dir=str(tmp_path))
    consumer = OrderConsumer(settings)
    exits = []
    server = command_server(consumer, "127.0.0.1", 0, exit=exits.append)
    serve_in_background(server)
    port = server.server_address[1]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            assert json.loads(r.read())["name"] == "consumer-9"
        request = urllib.request.Request(f"http://127.0.0.1:{port}/kill", data=b"", method="POST")
        with urllib.request.urlopen(request, timeout=5) as r:
            assert r.status == 202
    finally:
        server.shutdown()
    assert exits == [1]
    assert remaining_downtime(str(tmp_path), "consumer-9", 10) > 9
