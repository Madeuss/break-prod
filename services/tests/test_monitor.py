from game.monitor import source_partition


def test_the_partition_of_a_dead_lettered_message_comes_from_its_source_header():
    assert source_partition({"source": "orders/2/1534"}) == 2
    assert source_partition({}) is None
    assert source_partition({"source": "garbage"}) is None
