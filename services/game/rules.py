"""Round rules (ADR 001). Pure: every method takes `now`, so tests run on a fake clock."""

from collections import defaultdict
from dataclasses import dataclass, field

SABOTAGES = ("kill_consumer", "burst", "poison", "duplicate")


@dataclass(frozen=True)
class Rules:
    round_seconds: float = 180
    recovery_seconds: float = 20
    sabotages_per_session: int = 5
    # Two sessions' worth: stops one person opening many tabs, still lets two people share a network.
    sabotages_per_ip: int = 10
    # Global cooldowns, shared by every player. A burst takes about 13 s to drain, so two can pile up, not more.
    cooldowns: dict[str, float] = field(default_factory=lambda: {
        "kill_consumer": 15, "burst": 10, "poison": 5, "duplicate": 5})


@dataclass(frozen=True)
class RoundState:
    number: int
    phase: str  # "playing" or "recovery"
    started_at: float
    ends_at: float  # end of the current phase

    @property
    def playing(self) -> bool:
        return self.phase == "playing"


class Refused(Exception):
    def __init__(self, code: str, retry_after: float | None = None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class Referee:
    """Keeps the round clock, the quotas and the cooldowns. Rounds run back to back from `start`."""

    def __init__(self, rules: Rules, start: float):
        self.rules = rules
        self.start = start
        self.used_by_session: dict[tuple[int, str], int] = defaultdict(int)
        self.used_by_ip: dict[tuple[int, str], int] = defaultdict(int)
        self.last_used: dict[str, float] = {}

    def round(self, now: float) -> RoundState:
        cycle = self.rules.round_seconds + self.rules.recovery_seconds
        elapsed = max(0.0, now - self.start)
        number = int(elapsed // cycle) + 1
        started_at = self.start + (number - 1) * cycle
        playing_until = started_at + self.rules.round_seconds
        if now < playing_until:
            return RoundState(number, "playing", started_at, playing_until)
        return RoundState(number, "recovery", started_at, started_at + cycle)

    def check(self, session: str, ip: str, kind: str, now: float):
        """Raises Refused if this sabotage is not allowed right now. Does not record anything."""
        if kind not in SABOTAGES:
            raise Refused("unknown_sabotage")
        state = self.round(now)
        if not state.playing:
            raise Refused("recovery", retry_after=state.ends_at - now)
        if self.used_by_session[(state.number, session)] >= self.rules.sabotages_per_session:
            raise Refused("session_quota", retry_after=state.ends_at - now)
        if self.used_by_ip[(state.number, ip)] >= self.rules.sabotages_per_ip:
            raise Refused("ip_quota", retry_after=state.ends_at - now)
        left = self.cooldown_left(kind, now)
        if left > 0:
            raise Refused("cooldown", retry_after=left)

    def record(self, session: str, ip: str, kind: str, now: float):
        number = self.round(now).number
        for counts in (self.used_by_session, self.used_by_ip):
            for key in [k for k in counts if k[0] < number]:
                del counts[key]  # quotas only matter in the current round
        self.used_by_session[(number, session)] += 1
        self.used_by_ip[(number, ip)] += 1
        self.last_used[kind] = now

    def cooldown_left(self, kind: str, now: float) -> float:
        last = self.last_used.get(kind)
        if last is None:
            return 0.0
        return max(0.0, last + self.rules.cooldowns.get(kind, 0) - now)

    def cooldowns(self, now: float) -> dict[str, float]:
        return {kind: self.cooldown_left(kind, now) for kind in SABOTAGES}

    def sabotages_left(self, session: str, now: float) -> int:
        used = self.used_by_session.get((self.round(now).number, session), 0)
        return self.rules.sabotages_per_session - used
