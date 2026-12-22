# ADR 002: why Kafka, and not Redis or Postgres

- **Status:** accepted
- **Date:** 2026-12-22

## Context

The order system in this game handles 20 orders per second, with bursts of 600. At that scale, almost any queue works, and a table in Postgres would too. So the choice is not about throughput.

The system exists to be broken in front of the player, and each sabotage has to show one idea that holds in real systems:

- **Kill a consumer:** the dead consumer's work must move to a survivor, visibly, after a detection delay.
- **Send a burst:** the backlog must be measurable at any moment, per unit of work.
- **Poison message:** a message that always fails must leave the main flow without blocking what comes after it.
- **Duplicate an order:** the same order delivered twice must be caught.

The game also has to draw all of this. It needs a number it can read many times a second that says how much is waiting, and who is responsible for each part of the work.

## Decision

Use Kafka: one broker in KRaft mode, an `orders` topic with 3 partitions keyed by customer, an `orders.dlq` topic, and one consumer group with the new group protocol (KIP-848).

What makes it fit:

- **Partitions have owners.** Each partition belongs to exactly one consumer in the group, so the game can draw one belt per partition and one robot per owner. When a consumer dies, the group coordinator notices after the session timeout and hands its partitions to the others. That handover *is* the rebalancing lesson, and the broker reports it through the AdminClient.
- **Lag is arithmetic.** The log keeps every message and the group commits an offset per partition, so the backlog is `end offset − committed offset`. It is exact, cheap to read four times a second, and it is what the boxes on the belts are drawn from.
- **Ordering per key.** All orders of one customer land on one partition and are processed in order. A poison message is retried in place, then moved to the dead letter queue so the partition can move on.
- **At-least-once is the honest default.** Committing after processing means a crash replays messages. The duplicate sabotage turns that into the idempotency lesson, with a unique key in Postgres.

## Alternatives considered

### Postgres as the queue (`SELECT … FOR UPDATE SKIP LOCKED`)

**For a real order system of this size, this would be the right answer**: one database fewer, transactions shared with the orders table, and nothing new to operate.

It does not fit this game. Workers take rows, not partitions, so there is no ownership to lose and no rebalancing to watch. A dead worker's rows unlock when its transaction ends, with nothing in between to show. Lag is a `count(*)`, which works, but per-key ordering, dead-lettering and replay all have to be built by hand. The game would end up demonstrating our own queue instead of a common one.

### Redis Streams

Streams have consumer groups, acknowledgements and a pending list, which is close. But messages are handed out one by one to any consumer, not by partition. A dead consumer's pending messages stay put until someone claims them with `XAUTOCLAIM` after an idle time we choose. That shows recovery, but not a group deciding who owns what. Redis also keeps the stream in memory by default, and ordering per key would again need several streams managed by hand.

### RabbitMQ

RabbitMQ has competing consumers and dead letter exchanges built in, and would show the poison message well. Classic queues delete a message once it is acknowledged, so there is no offset to compute lag from and no replay. Ordering per key needs extra plugins. RabbitMQ Streams close part of the gap, but then we would be using RabbitMQ as a log.

## Consequences

### In favor

- Every sabotage maps to a mechanism Kafka really has, and the game reads it from the broker instead of inventing it.
- The skills shown, such as consumer groups, offsets, rebalancing, dead letter queues and idempotent consumers, are the ones teams that use Kafka need.

### Against

- **It is the heavier option.** A JVM broker needs more memory and care than a Postgres table or a Redis stream, which is one reason the game runs locally instead of being hosted.
- **The defaults had to change.** A dead consumer is noticed after 45 s by default. This stack lowers the session timeout to 3 s, on the broker, and that would be wrong in production (see the README).
- **One broker means no replication.** A "kill a broker" sabotage would need three brokers, so it is left for last.
- **Exactly-once is not shown.** Kafka transactions could avoid the duplicates, but the database is outside Kafka, so the idempotent write is needed anyway.
