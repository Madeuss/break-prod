"""The broker and topics exactly as docker-compose.yml configures them, started by testcontainers (conftest.py)."""

import uuid

import pytest
from confluent_kafka import KafkaException
from confluent_kafka.admin import AlterConfigOpType, ConfigEntry, ConfigResource, ResourceType


@pytest.fixture(scope="module")
def broker_config(admin):
    resource = ConfigResource(ResourceType.BROKER, "1")
    entries = admin.describe_configs([resource])[resource].result()
    return {name: int(entry.value) for name, entry in entries.items()
            if name.startswith("group.consumer.") and name.endswith(".ms")}


def test_topics_have_the_expected_partitions(admin):
    topics = admin.list_topics(timeout=5).topics
    assert len(topics["orders"].partitions) == 3
    assert len(topics["orders.dlq"].partitions) == 1


def test_topics_are_not_created_by_accident(admin):
    resource = ConfigResource(ResourceType.BROKER, "1")
    entries = admin.describe_configs([resource])[resource].result()
    assert entries["auto.create.topics.enable"].value == "false"


def test_a_dead_consumer_is_noticed_within_seconds(broker_config):
    session = broker_config["group.consumer.session.timeout.ms"]
    heartbeat = broker_config["group.consumer.heartbeat.interval.ms"]
    assert session <= 3000
    assert heartbeat < session
    assert broker_config["group.consumer.min.session.timeout.ms"] <= session
    assert broker_config["group.consumer.min.heartbeat.interval.ms"] <= heartbeat


def _set_group(admin, group, heartbeat, session):
    resource = ConfigResource(ResourceType.GROUP, group, incremental_configs=[
        ConfigEntry("consumer.heartbeat.interval.ms", str(heartbeat), incremental_operation=AlterConfigOpType.SET),
        ConfigEntry("consumer.session.timeout.ms", str(session), incremental_operation=AlterConfigOpType.SET)])
    admin.incremental_alter_configs([resource])[resource].result()


def test_group_timeouts_respect_the_broker_floors(admin, broker_config):
    group = f"test-{uuid.uuid4().hex[:8]}"
    min_heartbeat = broker_config["group.consumer.min.heartbeat.interval.ms"]
    min_session = max(broker_config["group.consumer.min.session.timeout.ms"], min_heartbeat + 1)
    _set_group(admin, group, min_heartbeat, min_session)
    with pytest.raises(KafkaException, match="INVALID_CONFIG"):
        _set_group(admin, group, min_heartbeat, broker_config["group.consumer.min.session.timeout.ms"] - 1)
    with pytest.raises(KafkaException, match="must be greater than"):
        _set_group(admin, group, min_session, min_session)
