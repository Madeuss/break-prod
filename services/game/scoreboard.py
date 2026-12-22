"""Credits each player with the damage measured on the real system.

- Burst: the lag it added. While a burst is being drained, the lag above the level it found
  is split among the open bursts in proportion to their size; each keeps its peak share.
- Consumer kill: the lag that piled up on the victim's partitions until it came back.
  A kill creates no message, so this comes from the server's own log of who killed whom.
- Poison: messages of that session in the dead letter queue (read from Kafka).
- Duplicate: duplicates of that session blocked by the database (read from Postgres).

Each kind is weighted so one typical sabotage is worth about 100 points (decided 2026-12-22): measured on
the stack, a 600-message burst adds about 590 of lag, a kill about 22, a poison message puts 1 in the DLQ
and a duplicate gets 1 blocked. Raw damage alone would make the burst the only sabotage worth playing.
"""

from dataclasses import dataclass

from game.monitor import Snapshot

QUIET_LAG = 10  # a burst is over once the lag is back to within this of where it started
MAX_WINDOW_SECONDS = 180
WEIGHTS = {"burst_lag": 1 / 6, "kill_lag": 5, "dlq": 100, "duplicates": 100}


@dataclass
class _Burst:
    round: int
    session: str
    count: int
    baseline: int
    started_at: float
    peak: int = 0


@dataclass
class _Kill:
    round: int
    session: str
    consumer: str
    partitions: list[int]
    lag_at_kill: int
    started_at: float
    peak: int = 0
    seen_down: bool = False


@dataclass
class Tally:
    nickname: str
    burst_lag: int = 0
    kill_lag: int = 0
    dlq: int = 0
    duplicates: int = 0
    kills: int = 0
    bursts: int = 0
    sabotages: int = 0

    @property
    def score(self) -> int:
        return round(self.burst_lag * WEIGHTS["burst_lag"] + self.kill_lag * WEIGHTS["kill_lag"]
                     + self.dlq * WEIGHTS["dlq"] + self.duplicates * WEIGHTS["duplicates"])


class Scoreboard:
    def __init__(self):
        self.bursts: list[_Burst] = []
        self.kills: list[_Kill] = []
        self.tallies: dict[tuple[int, str], Tally] = {}

    def _tally(self, round_number: int, session: str, nickname: str) -> Tally:
        return self.tallies.setdefault((round_number, session), Tally(nickname))

    def sabotaged(self, round_number: int, session: str, nickname: str):
        self._tally(round_number, session, nickname).sabotages += 1

    def burst_sent(self, round_number: int, session: str, nickname: str, count: int, snapshot: Snapshot | None, now: float):
        self._tally(round_number, session, nickname).bursts += 1
        baseline = snapshot.total_lag if snapshot else 0
        self.bursts.append(_Burst(round_number, session, count, baseline, now))

    def consumer_killed(self, round_number: int, session: str, nickname: str, consumer: str,
                        snapshot: Snapshot | None, now: float):
        self._tally(round_number, session, nickname).kills += 1
        partitions = [p["id"] for p in snapshot.partitions if p["owner"] == consumer] if snapshot else []
        lag = sum(p["lag"] for p in snapshot.partitions if p["id"] in partitions) if snapshot else 0
        self.kills.append(_Kill(round_number, session, consumer, partitions, lag, now))

    def observe(self, snapshot: Snapshot, now: float):
        """Called with every new snapshot: updates the open bursts and kills, closes the finished ones."""
        open_bursts = [b for b in self.bursts if now - b.started_at <= MAX_WINDOW_SECONDS]
        if open_bursts:
            excess = max(0, snapshot.total_lag - min(b.baseline for b in open_bursts))
            in_flight = sum(b.count for b in open_bursts)
            for burst in open_bursts:
                share = round(excess * burst.count / in_flight)
                if share > burst.peak:
                    self._credit(burst.round, burst.session, "burst_lag", share - burst.peak)
                    burst.peak = share
        self.bursts = [b for b in open_bursts
                       if not (now - b.started_at > 2 and snapshot.total_lag <= b.baseline + QUIET_LAG)]

        lag = {p["id"]: p["lag"] for p in snapshot.partitions}
        state = {c["name"]: c for c in snapshot.consumers}
        still_open = []
        for kill in self.kills:
            damage = max(0, sum(lag.get(p, 0) for p in kill.partitions) - kill.lag_at_kill)
            if damage > kill.peak:
                self._credit(kill.round, kill.session, "kill_lag", damage - kill.peak)
                kill.peak = damage
            victim = state.get(kill.consumer, {})
            kill.seen_down = kill.seen_down or not victim.get("process_up", True)
            back = kill.seen_down and victim.get("process_up") and victim.get("in_group")
            if not back and now - kill.started_at <= MAX_WINDOW_SECONDS:
                still_open.append(kill)
        self.kills = still_open

    def _credit(self, round_number: int, session: str, field: str, amount: int):
        tally = self.tallies.get((round_number, session))
        if tally is not None:
            setattr(tally, field, getattr(tally, field) + amount)

    def _refresh(self, session: str, tally: Tally, snapshot: Snapshot | None):
        if snapshot is not None:
            tally.dlq = snapshot.dlq_by_session.get(session, 0)
            tally.duplicates = snapshot.duplicates_by_session.get(session, 0)

    def score_of(self, round_number: int, session: str, snapshot: Snapshot | None) -> int:
        tally = self.tallies.get((round_number, session))
        if tally is None:
            return 0
        self._refresh(session, tally, snapshot)
        return tally.score

    def standings(self, round_number: int, snapshot: Snapshot | None, limit: int = 10) -> list[dict]:
        rows = []
        for (number, session), tally in self.tallies.items():
            if number != round_number:
                continue
            self._refresh(session, tally, snapshot)
            rows.append({"nickname": tally.nickname, "score": tally.score, "burst_lag": tally.burst_lag,
                         "kill_lag": tally.kill_lag, "dlq": tally.dlq,
                         "duplicates": tally.duplicates, "kills": tally.kills, "bursts": tally.bursts})
        rows.sort(key=lambda r: r["score"], reverse=True)
        return rows[:limit]

    def forget_before(self, round_number: int):
        """Keeps the previous round (shown during the recovery break) and drops older ones."""
        self.tallies = {k: v for k, v in self.tallies.items() if k[0] >= round_number - 1}
