# ADR 001: one shared system, played in rounds

- **Status:** accepted
- **Date:** 2026-12-18

## Context

In this game, visitors sabotage a real order system: Kafka, a producer, three consumers and Postgres. Before building that system we had to decide whether every visitor plays on the same system or each one gets their own.

Four things weigh on the choice:

- **Cost.** The minimum is one Kafka broker, one Postgres and four Python processes. That takes about 2 GB of memory, and this is a portfolio project with a small hosting budget.
- **Isolation.** One visitor should not be able to ruin the visit for everyone else for good.
- **Security.** What a visitor can do must be limited to known actions. None of their text may reach the shell, Docker or Kafka.
- **The game.** It needs a beginning, an end and a fair scoreboard. It also has to show Kafka recovering, which is what recruiters and interviewers come to see.

## Decision

All visitors play on the same system, in rounds. The initial rules:

- A round lasts 3 minutes, with everyone on the same system.
- Each person can make 5 sabotages per round.
- Each kind of sabotage has a global cooldown, shared by all players. Killing a consumer has a 15 s cooldown.
- There are 20 s of recovery between rounds, with no sabotage allowed.
- The scoreboard counts the damage measured on the real system:
  - the lag caused;
  - the messages that went to quarantine;
  - the duplicates that idempotency blocked.
- There is no login. Each visitor gets a random nickname.
- Actions are limited per IP and per session, and visitors can only trigger actions from a closed list.

## Alternatives considered

### A whole system for each visitor

Each visitor would get their own Kafka, Postgres and consumers, created on the spot.

- Isolation would be total, and nobody would get in anyone's way.
- But the cost grows with every concurrent visitor.
- The broker takes several seconds to start, and the visitor would wait through that.
- The game server would have to create and destroy containers. That requires access to Docker, exactly what the security rule forbids exposing.

Rejected for cost and risk.

### One Kafka, with topics and groups per visitor

A logical split, with a topic and a consumer group for each person.

- Cheaper than the previous alternative.
- Even so, each visitor would need their own consumer processes, so there is something to kill. The cost grows per person again.
- There would also be topics to create and clean up, and the fun of seeing other people's sabotage would be lost.

Rejected for the complexity, with nothing gained for the game.

### A shared system without rounds

The same system, open all the time.

- One person could keep the system broken indefinitely.
- The next visitor would find a system that is always down and would never see it recover.
- With no start and no end, there would be no way to keep a fair score.

Rejected because recovery is what the game sets out to show.

### Simulation only, with no real Kafka

The current prototype already does this. It stays as an offline mode, but it doesn't work as the product: the whole point of the project is that a robot falling on screen is a process dying on the server.

## Consequences

### In favor

- The cost is fixed: one stack, however many visitors there are.
- Multiplayer comes for free. Each player sees the others' damage, and the map shows the real state of a single system.
- The scoreboard uses numbers from Kafka and Postgres, not numbers made up by the front end.
- The recovery break shows the system healing, the most instructive moment of the visit.

### Against, and what it demands

- **One player affects everyone.** Per-person limits and global cooldowns are not optional. Without them, a single person takes over the round.
- **Recovering in 20 s has to fit the system's capacity.** The consumers must drain a burst within that time. If they don't, the next round starts dirty. Throughput and burst size must be measured together in the load test.
- **A consumer going down has to show up quickly.** By default Kafka notices it after 45 s, more than the 15 s cooldown and a quarter of the round. The broker and the group must be configured with a session timeout of a few seconds.
- **Damage needs an owner.** Every message created by a sabotage carries the session that triggered it in a header, so the scoreboard credits lag, quarantine and duplicates to the right person. Killing a consumer creates no message, so that one is credited from the game server's own log.
- **There are no accounts, so abuse is contained by limits.** There are per-IP and per-session limits, a closed list of actions and random nicknames. Since visitors write no text, there is nothing to moderate.
- **The state is shared.** The game server is the only source of the round rules, such as the clock, quotas and cooldowns. If it restarts, the round in progress is lost, and that is acceptable.

### Settled later (2026-12-22)

- **Cooldowns of the other kinds:** 10 s for a burst, 5 s for a poison message and for a duplicate. A burst takes about 13 s to drain, so two can pile up, but not an endless stream.
- **Per-IP limit:** 10 sabotages per round, two sessions' worth. Opening more tabs gains nothing, and two people on the same network can still both play.
- **Scoring formula:** each kind is weighted so a typical sabotage is worth about 100 points. Measured on the stack, a burst of 600 adds about 590 of lag and a kill about 22. The weights are therefore burst lag ÷ 6, kill lag × 5, and 100 for each message in quarantine and each blocked duplicate. With raw damage alone, the burst would be the only sabotage worth playing, and the scoreboard would hide the other three lessons.
- **When nobody is playing:** rounds keep running back to back on the server's clock. Pausing saves nothing, because the producer sends 20 orders per second either way. Everyone who connects sees the same round.
