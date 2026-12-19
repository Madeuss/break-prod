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


class InvalidOrder(ValueError):
    """The message can never be processed, however many times it is retried."""


def parse_order(value: bytes | None) -> Order:
    """Strict reading of an order, for the consumers. A poison message fails here."""
    try:
        data = json.loads(value)
    except (TypeError, ValueError) as error:
        raise InvalidOrder(f"not JSON: {error}") from None
    if not isinstance(data, dict) or set(data) != {"id", "customer", "amount_cents", "created_at"}:
        raise InvalidOrder("unexpected fields")
    try:
        uuid.UUID(data["id"])
        datetime.fromisoformat(data["created_at"])
    except (TypeError, ValueError, AttributeError):
        raise InvalidOrder("bad id or created_at") from None
    if not isinstance(data["customer"], str) or not 0 < len(data["customer"]) <= 64:
        raise InvalidOrder("bad customer")
    amount = data["amount_cents"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
        raise InvalidOrder(f"bad amount_cents: {amount!r}")
    return Order(**data)
