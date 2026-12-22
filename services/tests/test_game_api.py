"""The game server with a fake system behind it: no Kafka, no Docker."""

import json
import random
import time

import pytest
from fastapi.testclient import TestClient

from game.app import create_app
from game.commands import CommandFailed
from game.monitor import Snapshot
from game.rules import Referee, Rules
from game.settings import Settings

CONSUMERS = {f"consumer-{i}": f"http://consumer-{i}:8082" for i in (1, 2, 3)}


class FakeMonitor:
    def __init__(self):
        self.listeners = []
        self.latest = Snapshot(
            sampled_at=time.time(),
            partitions=[{"id": p, "lag": 3, "owner": f"consumer-{p + 1}"} for p in range(3)],
            consumers=[{"name": n, "process_up": True, "in_group": True, "partitions": [int(n[-1]) - 1]}
                       for n in CONSUMERS],
            processed=120, duplicates_blocked=0, dlq_total=0,
        )

    def start(self):
        pass

    def stop(self):
        pass


class FakeCommands:
    def __init__(self):
        self.calls = []
        self.fail = False

    async def _call(self, *call):
        if self.fail:
            raise CommandFailed("down")
        self.calls.append(call)

    async def burst(self, session):
        await self._call("burst", session)
        return 600

    async def poison(self, session):
        await self._call("poison", session)

    async def duplicate(self, session):
        await self._call("duplicate", session)

    async def kill(self, consumer):
        await self._call("kill", consumer)

    async def close(self):
        pass


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def game():
    clock, monitor, commands = Clock(), FakeMonitor(), FakeCommands()
    app = create_app(Settings(consumer_urls=CONSUMERS, requests_per_second=100), Referee(Rules(), start=clock.now),
                     monitor, commands, clock=clock, rng=random.Random(1))
    with TestClient(app) as client:
        yield client, clock, monitor, commands


def test_a_session_gives_a_nickname_and_a_cookie(game):
    client, *_ = game
    first = client.post("/api/session")
    assert first.status_code == 200 and first.json()["sabotages_left"] == 5
    assert "httponly" in first.headers["set-cookie"].lower() and "samesite=strict" in first.headers["set-cookie"].lower()
    assert client.post("/api/session").json()["nickname"] == first.json()["nickname"]  # same cookie, same player


def test_sabotage_needs_a_session(game):
    client, *_ = game
    assert client.post("/api/sabotage", json={"kind": "burst"}).json() == {"error": "no_session"}


def test_sabotages_reach_the_system_with_the_players_session(game):
    client, clock, _, commands = game
    client.post("/api/session")
    session = client.cookies["session"]
    for kind in ("burst", "poison", "duplicate"):
        response = client.post("/api/sabotage", json={"kind": kind})
        assert response.status_code == 200, response.json()
        clock.now += 20
    assert commands.calls == [("burst", session), ("poison", session), ("duplicate", session)]
    assert response.json()["sabotages_left"] == 2


def test_only_listed_sabotages_and_targets(game):
    client, *_ = game
    client.post("/api/session")
    assert client.post("/api/sabotage", json={"kind": "rm -rf"}).status_code == 422
    assert client.post("/api/sabotage", json={"kind": "kill_consumer", "target": "kafka"}).status_code == 422


def test_kill_hits_the_chosen_consumer_and_then_cools_down_for_everyone(game):
    client, clock, _monitor, commands = game
    client.post("/api/session")
    assert client.post("/api/sabotage", json={"kind": "kill_consumer", "target": "consumer-2"}).json()["target"] == "consumer-2"
    assert commands.calls == [("kill", "consumer-2")]
    other = TestClient(client.app)
    other.post("/api/session")
    clock.now += 5
    refused = other.post("/api/sabotage", json={"kind": "kill_consumer"})
    assert refused.status_code == 429 and refused.json() == {"error": "cooldown", "retry_after_ms": 10_000}


def test_a_consumer_that_is_already_down_cannot_be_killed(game):
    client, _, monitor, commands = game
    monitor.latest.consumers[0]["process_up"] = False
    client.post("/api/session")
    assert client.post("/api/sabotage", json={"kind": "kill_consumer", "target": "consumer-1"}).json() == {"error": "consumer_down"}
    assert commands.calls == []


def test_a_failed_command_does_not_spend_the_sabotage(game):
    client, _, _, commands = game
    client.post("/api/session")
    commands.fail = True
    assert client.post("/api/sabotage", json={"kind": "burst"}).json() == {"error": "system_unavailable"}
    commands.fail = False
    assert client.post("/api/sabotage", json={"kind": "burst"}).json()["sabotages_left"] == 4


def test_no_sabotage_during_recovery(game):
    client, clock, *_ = game
    client.post("/api/session")
    clock.now += 185
    assert client.post("/api/sabotage", json={"kind": "burst"}).json()["error"] == "recovery"


def test_new_sessions_are_limited_per_ip(game):
    client, *_ = game
    statuses = [TestClient(client.app).post("/api/session").status_code for _ in range(7)]
    assert statuses.count(200) == 5 and statuses[-1] == 429


def test_the_websocket_streams_the_state_ten_times_a_second(game):
    client, *_ = game
    client.post("/api/session")
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        started = time.monotonic()
        messages = [json.loads(ws.receive_text()) for _ in range(20)]
        elapsed = time.monotonic() - started
    assert 1.6 <= elapsed <= 2.6  # 20 messages at 10 Hz
    state = messages[-1]
    assert state["type"] == "state"
    assert state["round"]["phase"] == "playing" and state["round"]["number"] == 1
    assert [p["owner"] for p in state["partitions"]] == ["consumer-1", "consumer-2", "consumer-3"]
    assert {"name", "process_up", "in_group", "partitions"} <= set(state["consumers"][0])
    assert {"processed", "dlq_total", "duplicates_blocked", "cooldowns_ms", "scoreboard", "sampled_at"} <= set(state)
    assert state["you"]["sabotages_left"] == 5 and state["you"]["nickname"]


def test_spectators_get_the_state_without_a_you(game):
    client, *_ = game
    with client.websocket_connect("/ws") as ws:
        assert json.loads(ws.receive_text())["you"] is None


def test_every_screen_hears_who_sabotaged_what(game):
    client, clock, _, _ = game
    nickname = client.post("/api/session").json()["nickname"]
    client.post("/api/sabotage", json={"kind": "burst"})
    clock.now += 20
    client.post("/api/sabotage", json={"kind": "kill_consumer", "target": "consumer-3"})
    first, second = TestClient(client.app).get("/api/state").json()["events"]
    assert first | {"at": 0} == {"id": 1, "kind": "burst", "nickname": nickname, "target": None, "count": 600, "at": 0}
    assert (second["id"], second["kind"], second["target"]) == (2, "kill_consumer", "consumer-3")


def test_refused_sabotages_are_not_announced(game):
    client, *_ = game
    client.post("/api/session")
    client.post("/api/sabotage", json={"kind": "burst"})
    client.post("/api/sabotage", json={"kind": "burst"})  # cooldown
    assert len(client.get("/api/state").json()["events"]) == 1


def test_the_player_sees_their_own_score(game):
    client, *_ = game
    assert client.post("/api/session").json()["score"] == 0
    client.post("/api/sabotage", json={"kind": "burst"})
    assert client.get("/api/state").json()["you"]["score"] == 0  # the lag it causes is scored as it shows up


def test_the_server_serves_the_page_next_to_the_api(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<!doctype html><title>game</title>")
    settings = Settings(consumer_urls=CONSUMERS, web_dir=str(tmp_path))
    app = create_app(settings, Referee(Rules(), start=time.time()), FakeMonitor(), FakeCommands())
    with TestClient(app) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/web/"
        page = client.get("/web/")
        assert "<title>game</title>" in page.text and page.headers["cache-control"] == "no-cache"
        assert client.get("/api/state").json()["type"] == "state"
        assert client.get("/../.env").status_code == 404
        with client.websocket_connect("/ws") as ws:
            assert json.loads(ws.receive_text())["type"] == "state"
