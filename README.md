# Kafkaesque

A 3D browser game where you sabotage a real order system and watch Kafka recover.

Every robot on screen is a real Kafka consumer. When a robot falls, a consumer process just died on the server; when another robot walks over to its belt, the consumer group really reassigned that partition. Nothing in live mode is simulated: the boxes, the counters and the scoreboard come from the broker's offsets and from Postgres.

![A consumer is killed and its partition moves to another robot, a burst fills the belts and drains, a poison message goes to the dead letter queue and a duplicate is blocked](docs/media/demo.gif)

The interface is in Portuguese, where the game is called *Quebre a Produção*. The code and docs are in English.

## The sabotages

| Sabotage | What really happens | The Kafka concept |
|---|---|---|
| **Kill a consumer** | The consumer process exits without leaving the group. Docker restarts it, and it stays out for 10 s. | Session timeout and rebalancing: its partition goes to another consumer after about 3 s. |
| **Send a burst** | 600 orders at once, keyed by customer. | Lag and throughput: three consumers drain it in about 13 s, two take about 35 to 60 s. |
| **Poison message** | An order with a malformed amount. | Retries and a dead letter queue: after 5 attempts, in under 2 s, it goes to `orders.dlq`. |
| **Duplicate an order** | The same order is sent twice. | Idempotency: at-least-once delivery, made safe by a unique key in Postgres. |

Players share one system in rounds of 3 minutes, with a quota per player and a global cooldown per sabotage. The scoreboard counts the damage measured on the real system, weighted so each typical sabotage is worth about 100 points. The reasoning is in [ADR 001](docs/adr/001-shared-system-with-rounds.md).

## Architecture

```mermaid
flowchart LR
    browser["Browser<br/>Three.js scene"]
    game["Game server<br/>FastAPI"]
    producer["Producer"]
    kafka[("Kafka 4.4<br/>orders: 3 partitions<br/>orders.dlq")]
    consumers["3 consumers<br/>one group"]
    pg[("Postgres")]

    browser -- "sabotage (closed list)" --> game
    game -- "state over WebSocket, 10 Hz" --> browser
    game -- "burst, poison, duplicate" --> producer
    game -- "kill" --> consumers
    producer -- "20 orders/s" --> kafka
    kafka --> consumers
    consumers -- "idempotent insert" --> pg
    consumers -- "after 5 failed attempts" --> kafka
    game -. "offsets and owners, 4 Hz" .-> kafka
    game -. "processed and duplicates" .-> pg
```

- **Producer:** a steady 20 orders per second, plus the burst, poison and duplicate commands. Each sabotaged message carries the player's session in a header, which is how the scoreboard credits it.
- **Consumers:** three members of the group `order-processors`, each handling a message in about 40 ms on purpose, so a burst builds visible lag. They commit after the database write, retry for less than 2 s, then dead-letter.
- **Game server:** the only service published to the host. It runs the round rules, sends the commands, samples Kafka and Postgres four times a second and streams the state. Visitors can only trigger actions from a closed list: none of their input reaches a shell, Docker or Kafka, and the kill goes through an internal HTTP command on each consumer, with no access to the Docker socket.
- **Browser:** plain ES modules and Three.js, no build step. It turns offsets into boxes: a box leaves the store when a partition's end offset moves and reaches the bank when the group commits.

## Decisions worth a look

Why Kafka at all, for 20 orders per second, is in [ADR 002](docs/adr/002-why-kafka.md). The rest:

**A 3 s session timeout instead of 45 s.** With the new consumer group protocol ([KIP-848](https://cwiki.apache.org/confluence/display/KAFKA/KIP-848%3A+The+Next+Generation+of+the+Consumer+Rebalance+Protocol)), the broker, not the client, owns the session timeout and the heartbeat interval. The defaults are 45 s and 5 s, so a killed consumer would keep its partition for 45 s, a quarter of a round. This stack sets 3 s and 1 s on the broker, and lowers the broker's floors to allow it. Production keeps 45 s for a reason: a GC pause or a network hiccup longer than the timeout gets a healthy consumer declared dead, and every false death costs two rebalances, one when it leaves and one when it returns. Here the failure is the show, and the system is small and controlled.

| Heartbeat | Session timeout | Partition moved after |
|---|---|---|
| 25 ms | 100 ms | 0.13 s |
| 250 ms | 1 s | 0.99 s |
| 1 s | 3 s | 2.36 s |

*Measured on Kafka 4.4.0 with three consumers ([measure_session.py](services/measure_session.py)); no false deaths at any setting.*

**No static membership.** With `group.instance.id`, a consumer that comes back within the session timeout gets its old partitions back without any rebalance. That is great in production and wrong here: the reassignment is exactly what the game shows.

**At-least-once plus idempotency.** Offsets are committed only after the order is written. A crash between the two replays the message, and the primary key on the order id turns the replay into a blocked duplicate instead of a double charge.

**Retries that give up quickly.** A message that fails is retried after 100, 200, 400 and 800 ms, then goes to the dead letter queue with the error and the source partition in its headers. A lost database connection is different: the consumer waits for Postgres to come back instead of dead-lettering good orders.

## Run it

You need Docker. The page loads Three.js from a CDN, so it also needs internet access.

```sh
cp .env.example .env          # then pick a Postgres password
docker compose up -d --build
```

Open http://127.0.0.1:8090/. Kafka is on `127.0.0.1:9094` and Postgres on `127.0.0.1:5433`, for poking around.

The page also has an offline mode that simulates everything in the browser, without the stack. It says so on screen:

```sh
python3 -m http.server 8000   # then open http://localhost:8000/web/
```

## Tests

```sh
pip install -r services/requirements-dev.txt
ruff check services
python -m pytest services                # about 40 s without the stack, 2 min with it
node --test "web/tests/*.test.js"        # the live mode of the page, no browser
```

The tests come in two layers:

- **Integration** tests start their own Kafka and Postgres with [testcontainers](https://testcontainers.com/). Both are built from `docker-compose.yml`, so the tests check the real broker settings and topics, not a copy. They only need Docker.
- **End-to-end** tests ([test_stack.py](services/tests/test_stack.py)) run against the running stack: they kill consumers, send bursts and poison messages through the game server, and time the recovery. They are skipped when the stack is down.

CI runs all of it on every push: lint, unit and integration tests, and the whole compose stack with the end-to-end tests.

## Layout

```
services/       producer, consumers and game server (Python 3.13), one image
web/            the 3D page: live mode, offline simulation, HUD
assets/modelos/ the 3D models (GLB)
docs/adr/       architecture decisions
ferramentas/    scripts that clean up and check the generated models
```

## Built with

Kafka 4.4 (KRaft, single broker) · Postgres 18 · Python with confluent-kafka, FastAPI and psycopg · Three.js · Docker Compose · GitHub Actions. The robot and most of the props were generated with [Tripo](https://www.tripo3d.ai/) from reference drawings, then cleaned up with the scripts in `ferramentas/`.

## License

[MIT](LICENSE). The 3D models in `assets/` are AI-generated and keep the AI-generated content label in their metadata.

Apache Kafka and Kafka are trademarks of the Apache Software Foundation. This project is not affiliated with or endorsed by it.
