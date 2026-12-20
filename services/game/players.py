"""Anonymous players: a random nickname and a session token, no login. Plus per-IP rate limits."""

import random
import secrets
import time
from dataclasses import dataclass

# Nicknames are shown in the game UI, which is in Portuguese. The adjectives have the
# same form in masculine and feminine, so any pair reads well.
ANIMALS = ("Capivara", "Tatu", "Quati", "Tucano", "Jabuti", "Sagui", "Lontra", "Arara", "Preá", "Mico",
           "Tamanduá", "Jacaré", "Coruja", "Gambá", "Lhama", "Pinguim", "Ouriço", "Morcego", "Polvo", "Texugo")
ADJECTIVES = ("Veloz", "Audaz", "Sagaz", "Voraz", "Tenaz", "Feliz", "Ágil", "Sutil", "Valente", "Rebelde",
              "Insone", "Gigante", "Elegante", "Febril", "Gentil", "Leal", "Brilhante", "Paciente", "Triste", "Livre")

SESSION_IDLE_SECONDS = 2 * 60 * 60


def random_nickname(rng: random.Random = random) -> str:
    return f"{rng.choice(ANIMALS)} {rng.choice(ADJECTIVES)}"


@dataclass
class Player:
    session: str
    nickname: str
    ip: str
    last_seen: float


class Players:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.by_session: dict[str, Player] = {}

    def create(self, ip: str, now: float) -> Player:
        self.forget_idle(now)
        player = Player(secrets.token_urlsafe(24), random_nickname(self.rng), ip, now)
        self.by_session[player.session] = player
        return player

    def get(self, session: str | None, now: float) -> Player | None:
        player = self.by_session.get(session or "")
        if player is not None:
            player.last_seen = now
        return player

    def forget_idle(self, now: float):
        for session in [s for s, p in self.by_session.items() if now - p.last_seen > SESSION_IDLE_SECONDS]:
            del self.by_session[session]


class RateLimit:
    """Token bucket per key: `rate` requests per second on average, bursts up to `capacity`."""

    def __init__(self, rate: float, capacity: float, clock=time.monotonic):
        self.rate, self.capacity, self.clock = rate, capacity, clock
        self.buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> bool:
        now = self.clock()
        tokens, updated = self.buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - updated) * self.rate)
        if len(self.buckets) > 10_000:
            self.buckets.clear()  # bounded memory; at worst a few clients get a fresh bucket
        if tokens < 1:
            self.buckets[key] = (tokens, now)
            return False
        self.buckets[key] = (tokens - 1, now)
        return True
