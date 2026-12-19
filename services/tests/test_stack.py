"""End-to-end checks against the containers from docker compose: the producer and the three
consumers must be running (docker compose up -d --build). Slow: about two minutes."""

import subprocess
import time
from pathlib import Path

import pytest
from confluent_kafka.admin import AdminClient

from common.group_state import partition_lag, partition_owners
from conftest import BOOTSTRAP
from consumer.settings import GROUP_ID
from producer.producer import DEFAULT_BURST, Producer

ROOT = Path(__file__).parents[2]
CONSUMERS = ("consumer-1", "consumer-2", "consumer-3")
RECOVERY_BREAK_S = 20


def compose(*args, check=True):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True,
                          check=check, timeout=60)


@pytest.fixture(scope="module")
def admin():
    try:
        running = compose("ps", "--status", "running", "--services", check=False).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("docker is not available")
    if not set(CONSUMERS) <= set(running):
        pytest.skip("the consumers are not running: docker compose up -d --build")
    return AdminClient({"bootstrap.servers": BOOTSTRAP})


def wait_until(condition, timeout, step=0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(step)
    return False


def all_three_working(admin):
    return wait_until(lambda: set(partition_owners(admin, GROUP_ID).values()) == set(CONSUMERS), 30, 0.5)


def wait_for_quiet_lag(admin, timeout=120):
    return wait_until(lambda: max(partition_lag(admin, GROUP_ID).values()) <= 5, timeout, 0.5)


def time_to_drain(admin, count):
    """Seconds from sending a burst until every partition is back to (almost) no lag."""
    assert wait_for_quiet_lag(admin), "the group was already behind before the burst"
    started = time.monotonic()
    Producer(BOOTSTRAP).burst(count, session="stack-test")
    time.sleep(2)  # let the lag show up before waiting for it to go
    assert wait_for_quiet_lag(admin, timeout=180)
    return time.monotonic() - started


def test_a_killed_consumer_loses_its_partitions_before_it_comes_back(admin):
    assert all_three_working(admin)
    owners = partition_owners(admin, GROUP_ID)
    victim = owners[0]
    kill = ("import urllib.request as u\n"
            "try: u.urlopen(u.Request('http://127.0.0.1:8082/kill', data=b'', method='POST'), timeout=5)\n"
            "except Exception: pass")
    killed_at = time.monotonic()
    compose("exec", "-T", victim, "python", "-c", kill, check=False)

    moved = wait_until(lambda: partition_owners(admin, GROUP_ID).get(0) not in (None, victim), 15)
    moved_after = time.monotonic() - killed_at
    back = wait_until(lambda: victim in partition_owners(admin, GROUP_ID).values(), 40)
    back_after = time.monotonic() - killed_at

    assert moved, "partition 0 never moved to another consumer"
    assert back, f"{victim} never came back"
    assert moved_after < back_after
    assert moved_after < 6  # session timeout of 3 s, plus heartbeats and the docker exec
    assert back_after >= 9  # it stayed away for the 10 s downtime
    print(f"\n{victim}: partition 0 moved after {moved_after:.1f} s, came back after {back_after:.1f} s")


def test_three_consumers_clear_a_burst_within_the_recovery_break(admin):
    assert all_three_working(admin)
    seconds = time_to_drain(admin, DEFAULT_BURST)
    print(f"\nthree consumers: {DEFAULT_BURST} cleared in {seconds:.1f} s")
    assert seconds < RECOVERY_BREAK_S


def test_two_consumers_take_much_longer_on_the_same_burst(admin):
    assert all_three_working(admin)
    three = time_to_drain(admin, DEFAULT_BURST)
    compose("stop", "consumer-3")
    try:
        assert wait_until(lambda: "consumer-3" not in partition_owners(admin, GROUP_ID).values(), 15)
        two = time_to_drain(admin, DEFAULT_BURST)
    finally:
        compose("start", "consumer-3")
    print(f"\n{DEFAULT_BURST} cleared in {three:.1f} s with three consumers, {two:.1f} s with two")
    assert two > 2 * three
    assert all_three_working(admin)
