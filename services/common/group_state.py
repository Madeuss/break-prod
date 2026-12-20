"""Reads the consumer group the way the game shows it: who owns each partition, and the lag."""

from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

from common.order import TOPIC


def partition_owners(admin: AdminClient, group: str, topic: str = TOPIC, timeout: float | None = None) -> dict[int, str]:
    """Partition -> client.id of the member that owns it, as the group coordinator sees it.
    A member that died keeps its partitions here until the session timeout runs out."""
    description = admin.describe_consumer_groups([group])[group].result(timeout)
    return {tp.partition: member.client_id
            for member in description.members
            for tp in member.assignment.topic_partitions
            if tp.topic == topic}


def partition_offsets(admin: AdminClient, group: str, topic: str = TOPIC, partitions: int = 3,
                      timeout: float | None = None) -> dict[int, tuple[int, int]]:
    """Partition -> (end offset, offset committed by the group): how many messages were ever
    written to it, and how many of them the group has finished."""
    tps = [TopicPartition(topic, p) for p in range(partitions)]
    latest = admin.list_offsets({tp: OffsetSpec.latest() for tp in tps})
    end = {tp.partition: future.result(timeout).offset for tp, future in latest.items()}
    request = ConsumerGroupTopicPartitions(group, tps)
    committed = admin.list_consumer_group_offsets([request])[group].result(timeout).topic_partitions
    # A partition the group never committed counts from the start (auto.offset.reset is earliest).
    done = {tp.partition: max(tp.offset, 0) for tp in committed}
    return {p: (end[p], done.get(p, 0)) for p in range(partitions)}


def partition_lag(admin: AdminClient, group: str, topic: str = TOPIC, partitions: int = 3,
                  timeout: float | None = None) -> dict[int, int]:
    """Partition -> messages written but not yet committed by the group."""
    offsets = partition_offsets(admin, group, topic, partitions, timeout)
    return {p: end - committed for p, (end, committed) in offsets.items()}
