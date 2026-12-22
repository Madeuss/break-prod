import time

from common.order import header_dict
from conftest import read_all, wait_for
from game.monitor import Monitor, source_partition


def test_the_partition_of_a_dead_lettered_message_comes_from_its_source_header():
    assert source_partition({"source": "orders/2/1534"}) == 2
    assert source_partition({}) is None
    assert source_partition({"source": "garbage"}) is None


# --- with a real Kafka and Postgres (testcontainers, see conftest.py) ------

def test_the_monitor_sees_what_the_system_really_did(running, kafka):
    consumer, producer, db = running
    s = consumer.settings
    round_start = [time.time() - 60]
    # Nothing answers on this URL: the process counts as down, while the group still has the member.
    monitor = Monitor(kafka, s.database_url, {"consumer-test": "http://127.0.0.1:9"}, lambda: round_start[0],
                      group=s.group_id, topic=s.topic, dlq_topic=s.dlq_topic)
    try:
        for _ in range(20):
            producer.send()
        producer.poison("player-poison")
        duplicated = producer.duplicate("player-dup")  # the same order twice
        producer.close()
        assert wait_for(lambda: consumer.counts == {"processed": 21, "duplicates": 1, "dead_lettered": 1})

        samples = []
        settled = wait_for(lambda: samples.append(monitor.sample()) or
                           (samples[-1].total_lag == 0 and samples[-1].dlq_total == 1), timeout=10)
        snapshot = samples[-1]
        assert settled, snapshot
        [poison] = [m for m in read_all(kafka, s.topic, 23) if header_dict(m.headers()).get("sabotage") == "poison"]
        [(duplicate_partition,)] = db.execute("SELECT kafka_partition FROM processed_orders WHERE id = %s",
                                              (duplicated.id,)).fetchall()

        assert snapshot.errors == []
        assert sum(p["end_offset"] for p in snapshot.partitions) == 23
        for p in snapshot.partitions:
            assert p["owner"] == "consumer-test"
            assert p["lag"] == p["end_offset"] - p["committed_offset"] == 0
            assert p["dead_lettered"] == (1 if p["id"] == poison.partition() else 0)
            assert p["duplicates_blocked"] == (1 if p["id"] == duplicate_partition else 0)
        assert snapshot.consumers == [{"name": "consumer-test", "process_up": False, "in_group": True,
                                       "partitions": [0, 1, 2]}]
        assert (snapshot.processed, snapshot.duplicates_blocked, snapshot.dlq_total) == (21, 1, 1)
        assert snapshot.dlq_by_session == {"player-poison": 1}
        assert snapshot.duplicates_by_session == {"player-dup": 1}

        # A new round starts from zero, except the quarantine, which counts every message it ever got.
        round_start[0] = time.time() + 60
        fresh = monitor.sample()
        assert (fresh.processed, fresh.duplicates_blocked, fresh.dlq_total) == (0, 0, 1)
        assert fresh.dlq_by_session == {} and fresh.duplicates_by_session == {}
        assert sum(p["dead_lettered"] for p in fresh.partitions) == 1
        assert all(p["duplicates_blocked"] == 0 for p in fresh.partitions)
    finally:
        monitor.dlq.close()
        if monitor.db is not None:
            monitor.db.close()
