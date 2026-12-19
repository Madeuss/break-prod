"""The order message shared by the producer and the consumers."""

import json
import random
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

TOPIC = "orders"
DLQ_TOPIC = "orders.dlq"

# Headers. Normal traffic has none; a sabotage says what it was and whose session sent it,
# so the scoreboard can credit the damage to the right player.
SABOTAGE_HEADER = "sabotage"
SESSION_HEADER = "session"

CUSTOMERS = 60


@dataclass(frozen=True)
class Order:
    id: str
    customer: str
    amount_cents: int
    created_at: str

    @property
    def key(self) -> bytes:
        """Keyed by customer: the same customer always lands on the same partition."""
        return self.customer.encode()

    def to_bytes(self) -> bytes:
        return json.dumps(asdict(self), separators=(",", ":")).encode()

    @classmethod
    def from_bytes(cls, data: bytes) -> "Order":
        return cls(**json.loads(data))


def new_order(rng: random.Random = random) -> Order:
    return Order(
        id=str(uuid.uuid4()),
        customer=f"customer-{rng.randrange(CUSTOMERS):02d}",
        amount_cents=rng.randrange(1_000, 50_000),
        created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
    )


def header_dict(headers) -> dict[str, str]:
    """Kafka headers (a list of pairs, or None) as a dict of strings."""
    return {k: v.decode() for k, v in headers or []}
