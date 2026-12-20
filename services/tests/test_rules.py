"""Round rules on a fake clock: no Kafka, no waiting."""

import pytest

from game.players import RateLimit, Players, random_nickname
from game.rules import Referee, Refused, Rules

START = 1_000.0


@pytest.fixture
def referee():
    return Referee(Rules(), start=START)


def refused(referee, session, ip, kind, now):
    with pytest.raises(Refused) as caught:
        referee.check(session, ip, kind, now)
    return caught.value


def play(referee, session, ip, kind, now):
    referee.check(session, ip, kind, now)
    referee.record(session, ip, kind, now)


def test_rounds_last_three_minutes_then_twenty_seconds_of_recovery(referee):
    assert referee.round(START).phase == "playing"
    assert referee.round(START + 179.9) == referee.round(START)
    recovery = referee.round(START + 180)
    assert (recovery.number, recovery.phase, recovery.ends_at) == (1, "recovery", START + 200)
    second = referee.round(START + 200)
    assert (second.number, second.phase, second.ends_at) == (2, "playing", START + 380)


def test_no_sabotage_during_recovery(referee):
    error = refused(referee, "s1", "ip1", "burst", START + 185)
    assert error.code == "recovery" and error.retry_after == pytest.approx(15)


def test_five_sabotages_per_person_per_round(referee):
    for i in range(5):
        play(referee, "s1", "ip1", "duplicate", START + i * 10)
    assert refused(referee, "s1", "ip1", "duplicate", START + 60).code == "session_quota"
    play(referee, "s2", "ip2", "duplicate", START + 60)  # someone else still can
    play(referee, "s1", "ip1", "duplicate", START + 200)  # and the quota is back next round
    assert referee.sabotages_left("s1", START + 200) == 4


def test_the_kill_cooldown_is_fifteen_seconds_for_everyone(referee):
    play(referee, "s1", "ip1", "kill_consumer", START)
    error = refused(referee, "s2", "ip2", "kill_consumer", START + 10)
    assert error.code == "cooldown" and error.retry_after == pytest.approx(5)
    play(referee, "s2", "ip2", "burst", START + 10)  # other kinds have their own cooldown
    play(referee, "s2", "ip2", "kill_consumer", START + 15)


def test_one_ip_cannot_get_around_the_quota_with_more_sessions(referee):
    now = START
    for session in ("a", "b"):
        for _ in range(5):
            play(referee, session, "same-ip", "duplicate", now)
            now += 6
    assert refused(referee, "c", "same-ip", "duplicate", now).code == "ip_quota"


def test_only_sabotages_from_the_list(referee):
    assert refused(referee, "s1", "ip1", "drop_table", START).code == "unknown_sabotage"


def test_a_refused_check_records_nothing(referee):
    refused(referee, "s1", "ip1", "burst", START + 190)
    assert referee.sabotages_left("s1", START + 200) == 5
    assert referee.cooldowns(START + 200)["burst"] == 0


def test_rate_limit_refills_over_time():
    now = [0.0]
    limit = RateLimit(rate=1, capacity=2, clock=lambda: now[0])
    assert [limit.allow("ip") for _ in range(3)] == [True, True, False]
    now[0] = 1.0
    assert limit.allow("ip") and not limit.allow("ip")
    assert limit.allow("other-ip")


def test_players_get_a_nickname_and_idle_ones_are_forgotten():
    players = Players()
    player = players.create("ip", now=0)
    assert " " in player.nickname and len(player.session) >= 32
    assert players.get(player.session, now=10) is player
    players.forget_idle(now=10 + 3 * 60 * 60)
    assert players.get(player.session, now=10 + 3 * 60 * 60) is None
    assert random_nickname() != ""
