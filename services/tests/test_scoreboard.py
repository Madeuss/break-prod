from game.monitor import Snapshot
from game.scoreboard import Scoreboard


def snapshot(lags, owners=("consumer-1", "consumer-2", "consumer-3"), down=(), dlq=None, duplicates=None):
    owners = list(owners)
    return Snapshot(
        sampled_at=0,
        partitions=[{"id": p, "lag": lag, "owner": owners[p]} for p, lag in enumerate(lags)],
        consumers=[{"name": f"consumer-{i}", "process_up": f"consumer-{i}" not in down,
                    "in_group": f"consumer-{i}" in owners, "partitions": []} for i in (1, 2, 3)],
        processed=0, duplicates_blocked=0, dlq_total=0,
        dlq_by_session=dlq or {}, duplicates_by_session=duplicates or {},
    )


def test_a_burst_is_credited_with_the_lag_it_added():
    board = Scoreboard()
    board.burst_sent(1, "s1", "Swift Armadillo", 600, snapshot([2, 2, 2]), now=0)
    for t, lags in enumerate([[150, 150, 150], [200, 210, 190], [100, 90, 80], [2, 2, 2]], start=1):
        board.observe(snapshot(lags), now=t * 3)
    [row] = board.standings(1, snapshot([2, 2, 2]))
    assert row["nickname"] == "Swift Armadillo" and row["burst_lag"] == 600 - 6 and row["bursts"] == 1
    assert row["score"] == 99 and row["kill_lag"] == 0  # 594 / 6: a typical burst is worth about 100
    assert board.bursts == []  # closed once the lag was back to where it started


def test_overlapping_bursts_split_the_lag_by_size():
    board = Scoreboard()
    board.burst_sent(1, "big", "A", 600, snapshot([0, 0, 0]), now=0)
    board.burst_sent(1, "small", "B", 200, snapshot([0, 0, 0]), now=0)
    board.observe(snapshot([300, 300, 200]), now=1)
    rows = {r["nickname"]: r["burst_lag"] for r in board.standings(1, None)}
    assert rows == {"A": 600, "B": 200}


def test_a_kill_is_credited_with_the_lag_on_the_victims_partitions_until_it_returns():
    board = Scoreboard()
    board.consumer_killed(1, "s1", "Lontra Sagaz", "consumer-1", snapshot([5, 0, 0]), now=0)
    board.observe(snapshot([20, 0, 0], down=("consumer-1",)), now=1)
    board.observe(snapshot([40, 1, 1], owners=("consumer-2", "consumer-2", "consumer-3"), down=("consumer-1",)), now=4)
    board.observe(snapshot([10, 1, 1], owners=("consumer-2", "consumer-2", "consumer-3"), down=("consumer-1",)), now=8)
    board.observe(snapshot([3, 1, 1]), now=12)  # back in the group
    [row] = board.standings(1, None)
    assert row["kill_lag"] == 35 and row["kills"] == 1
    assert row["score"] == 175 and row["burst_lag"] == 0  # 35 x 5: a typical kill (22) is worth about 100
    assert board.kills == []


def test_dlq_and_duplicates_come_from_the_measured_counts():
    board = Scoreboard()
    board.sabotaged(1, "s1", "Arara Livre")
    [row] = board.standings(1, snapshot([0, 0, 0], dlq={"s1": 1}, duplicates={"s1": 2, "someone-else": 9}))
    assert (row["dlq"], row["duplicates"], row["score"]) == (1, 2, 300)


def test_the_board_is_per_round():
    board = Scoreboard()
    board.sabotaged(1, "s1", "A")
    board.sabotaged(2, "s2", "B")
    assert [r["nickname"] for r in board.standings(2, None)] == ["B"]
    board.forget_before(3)
    assert board.standings(1, None) == [] and len(board.standings(2, None)) == 1
