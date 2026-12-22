import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict

import pytest

from common.order import Order, header_dict, new_order
from conftest import read_all
from producer.commands import command_server, serve_in_background
from producer.producer import MAX_BURST, Producer


# --- without Kafka -------------------------------------------------------------

def test_an_order_survives_the_round_trip():
    order = new_order(random.Random(1))
    assert Order.from_bytes(order.to_bytes()) == order
    assert order.key == order.customer.encode()


def test_every_order_has_its_own_id():
    rng = random.Random(2)
    assert len({new_order(rng).id for _ in range(1000)}) == 1000


@pytest.mark.parametrize("count, session", [
    (0, "abc"), (MAX_BURST + 1, "abc"), (-5, "abc"), ("100", "abc"), (True, "abc"), (2.5, "abc"),
    (10, ""), (10, "a" * 65), (10, "abc; rm -rf /"), (10, None),
])
def test_a_burst_only_accepts_a_sane_size_and_session(count, session):
    # Validation runs before anything is sent, so no broker is needed.
    producer = Producer("127.0.0.1:1")
    with pytest.raises(ValueError):
        producer.burst(count, session=session)


# --- with a real Kafka (testcontainers, see conftest.py) ----------------------

def test_a_burst_arrives_whole_and_tagged_with_the_session(kafka, topic):
    Producer(kafka, topic).burst(300, session="session-1")
    messages = read_all(kafka, topic, 300)
    assert len(messages) == 300
    for m in messages:
        assert header_dict(m.headers()) == {"sabotage": "burst", "session": "session-1"}
        assert Order.from_bytes(m.value()).customer.encode() == m.key()


def test_the_same_customer_always_lands_on_the_same_partition(kafka, topic):
    Producer(kafka, topic).burst(600, session="session-2")
    partitions = defaultdict(set)
    for m in read_all(kafka, topic, 600):
        partitions[m.key()].add(m.partition())
    assert all(len(p) == 1 for p in partitions.values())
    assert set().union(*partitions.values()) == {0, 1, 2}  # and the customers spread over all three


def test_the_normal_pace_keeps_its_rate_and_carries_no_tags(kafka, topic):
    producer, stop = Producer(kafka, topic), threading.Event()
    thread = threading.Thread(target=producer.normal_pace, args=(50, stop))
    thread.start()
    time.sleep(2)
    stop.set()
    thread.join()
    messages = read_all(kafka, topic, 100, timeout=3)
    assert 90 <= len(messages) <= 110
    assert all(not m.headers() for m in messages)


def _post(port, path, body):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_the_burst_command_sends_and_rejects_bad_requests(kafka, topic):
    server = command_server(Producer(kafka, topic), "127.0.0.1", 0)
    serve_in_background(server)
    port = server.server_address[1]
    try:
        assert _post(port, "/burst", {"count": 50, "session": "s3"}) == (200, {"sent": 50})
        assert _post(port, "/burst", {"count": 10**9, "session": "s3"})[0] == 400
        assert _post(port, "/burst", {"count": 50})[0] == 400  # no session
        assert _post(port, "/burst", b"not json")[0] == 400
        assert _post(port, "/burst", b"x" * 5000)[0] == 400
        assert _post(port, "/kill", {"count": 1, "session": "s3"})[0] == 404
    finally:
        server.shutdown()
    assert len(read_all(kafka, topic, 50, timeout=3)) == 50


def test_poison_and_duplicate_are_tagged_and_shaped_as_promised(kafka, topic):
    server = command_server(Producer(kafka, topic), "127.0.0.1", 0)
    serve_in_background(server)
    port = server.server_address[1]
    try:
        status, poisoned = _post(port, "/poison", {"session": "s4"})
        assert status == 200
        status, duplicated = _post(port, "/duplicate", {"session": "s5"})
        assert status == 200
        assert _post(port, "/poison", {"session": "bad session!"})[0] == 400
        assert _post(port, "/duplicate", [])[0] == 400
    finally:
        server.shutdown()
    messages = read_all(kafka, topic, 3, timeout=5)
    by_kind = {}
    for m in messages:
        by_kind.setdefault(header_dict(m.headers())["sabotage"], []).append(m)
    [poison] = by_kind["poison"]
    assert json.loads(poison.value())["id"] == poisoned["order"]
    assert isinstance(json.loads(poison.value())["amount_cents"], str)
    assert [Order.from_bytes(m.value()).id for m in by_kind["duplicate"]] == [duplicated["order"]] * 2
