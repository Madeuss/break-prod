"""End-to-end checks against the containers from docker compose: the producer and the three
consumers must be running (docker compose up -d --build). Slow: about two minutes.
Without the stack these tests are skipped, unless REQUIRE_STACK is set, as in the CI job that starts it."""

import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from confluent_kafka.admin import AdminClient
from websockets.sync.client import connect

from common.group_state import partition_lag, partition_owners
from consumer.settings import GROUP_ID
from producer.producer import DEFAULT_BURST, Producer

ROOT = Path(__file__).parents[2]
BOOTSTRAP = "127.0.0.1:9094"  # the broker of the compose stack, published on the host
CONSUMERS = ("consumer-1", "consumer-2", "consumer-3")
RECOVERY_BREAK_S = 20


def skip_or_fail(reason):
    if os.environ.get("REQUIRE_STACK"):
        pytest.fail(reason)
    pytest.skip(reason)


def compose(*args, check=True):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True,
                          check=check, timeout=60)


@pytest.fixture(scope="module")
def admin():
    try:
        running = compose("ps", "--status", "running", "--services", check=False).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        skip_or_fail("docker is not available")
    if not set(CONSUMERS) <= set(running):
        skip_or_fail("the consumers are not running: docker compose up -d --build")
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


def test_two_consumers_cannot_clear_the_same_burst_within_the_break(admin):
    # Three take about 13 s (measured above). Two must clearly miss the 20 s break.
    assert all_three_working(admin)
    compose("stop", "consumer-3")
    try:
        assert wait_until(lambda: "consumer-3" not in partition_owners(admin, GROUP_ID).values(), 15)
        two = time_to_drain(admin, DEFAULT_BURST)
    finally:
        compose("start", "consumer-3")
    print(f"\ntwo consumers: {DEFAULT_BURST} cleared in {two:.1f} s")
    assert two > RECOVERY_BREAK_S + 5
    assert all_three_working(admin)


# --- the game server container, on top of the real system ------------------------

GAME = "http://127.0.0.1:8090"


@pytest.fixture(scope="module")
def game(admin):
    try:
        httpx.get(f"{GAME}/health", timeout=2).raise_for_status()
    except httpx.HTTPError:
        skip_or_fail("the game server is not running: docker compose up -d --build")
    return GAME


def new_player():
    client = httpx.Client(base_url=GAME, timeout=10)
    client.post("/api/session").raise_for_status()
    return client


def sabotage(client, **body):
    """Sends a sabotage, waiting out the recovery break or a cooldown if one is in the way."""
    for _ in range(3):
        response = client.post("/api/sabotage", json=body)
        if response.status_code in (409, 429) and response.json().get("error") in ("recovery", "cooldown"):
            time.sleep(response.json()["retry_after_ms"] / 1000 + 0.5)
            continue
        response.raise_for_status()
        return response.json()
    raise AssertionError(f"sabotage {body} kept being refused")


def watch(client, until, timeout):
    """Reads the WebSocket until `until(state)` is true; returns (seconds, state)."""
    started = time.monotonic()
    cookie = f"session={client.cookies['session']}"
    with connect("ws://127.0.0.1:8090/ws", additional_headers={"Cookie": cookie}, open_timeout=5) as ws:
        while time.monotonic() - started < timeout:
            state = json.loads(ws.recv(timeout=5))
            if until(state):
                return time.monotonic() - started, state
    raise AssertionError("the expected state never showed up")


def test_the_game_streams_the_real_group(game):
    assert all_three_working(AdminClient({"bootstrap.servers": BOOTSTRAP}))
    # The game samples a fraction of a second behind the AdminClient above, so wait for it to catch up.
    _, _state = watch(new_player(), lambda s: s["healthy"] and
                     sorted(p["owner"] or "" for p in s["partitions"]) == list(CONSUMERS) and
                     all(c["process_up"] and c["in_group"] for c in s["consumers"]), 15)


def test_a_kill_from_the_game_shows_the_fall_then_the_new_owner(game):
    admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    assert all_three_working(admin)
    player = new_player()
    victim = sabotage(player, kind="kill_consumer", target="consumer-1")["target"]
    down_after, _ = watch(player, lambda s: not consumer(s, victim)["process_up"], 5)
    moved_after, state = watch(player, lambda s: victim not in [p["owner"] for p in s["partitions"]], 10)
    back_after, _ = watch(player, lambda s: consumer(s, victim)["in_group"], 30)
    print(f"\nvia the game: {victim} shown down after {down_after:.1f} s, its partition moved "
          f"{moved_after:.1f} s later, back in the group {back_after:.1f} s after that")
    assert down_after < 1.5  # the robot falls at once...
    assert moved_after > 1  # ...while its partition stays orphaned for a moment
    assert all(c["process_up"] for c in state["consumers"] if c["name"] != victim)


def test_a_burst_from_the_game_scores_the_lag_it_caused(game):
    assert all_three_working(AdminClient({"bootstrap.servers": BOOTSTRAP}))
    player = new_player()
    nickname = player.post("/api/session").json()["nickname"]
    sabotage(player, kind="burst")
    _, state = watch(player, lambda s: sum(p["lag"] for p in s["partitions"]) > 300, 10)
    _, state = watch(player, lambda s: max(p["lag"] for p in s["partitions"]) <= 5, 40)
    [row] = [r for r in state["scoreboard"] if r["nickname"] == nickname]
    print(f"\n{nickname}: burst scored {row['burst_lag']} of lag, {row['score']} points")
    assert row["burst_lag"] > 300 and row["bursts"] == 1


def consumer(state, name):
    return next(c for c in state["consumers"] if c["name"] == name)


def test_a_poison_message_from_the_game_lands_in_the_quarantine_of_its_partition(game):
    assert all_three_working(AdminClient({"bootstrap.servers": BOOTSTRAP}))
    player = new_player()
    nickname = player.post("/api/session").json()["nickname"]
    _, before = watch(player, lambda s: s["healthy"], 5)
    sabotage(player, kind="poison")
    dead = lambda s: [p["dead_lettered"] for p in s["partitions"]]
    took, state = watch(player, lambda s: sum(dead(s)) > sum(dead(before)), 10)
    print(f"\npoison: in the dead letter queue {took:.1f} s after the sabotage")
    assert sum(dead(state)) == sum(dead(before)) + 1
    assert all(p["lag"] == p["end_offset"] - p["committed_offset"] for p in state["partitions"])
    assert state["events"][-1]["kind"] == "poison" and state["events"][-1]["nickname"] == nickname


def test_the_game_serves_the_page_and_the_models_and_nothing_else(game):
    with httpx.Client(base_url="http://127.0.0.1:8090") as client:
        assert "scene.js" in client.get("/web/").text
        assert client.get("/assets/modelos/robo.glb").content[:4] == b"glTF"
        for private in ("/.env", "/docker-compose.yml", "/services/game/app.py", "/web/../.env"):
            assert client.get(private).status_code == 404, private
