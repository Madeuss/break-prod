import os
from dataclasses import dataclass

from common.order import DLQ_TOPIC, TOPIC

GROUP_ID = "order-processors"
MAX_TOTAL_RETRY_MS = 2000


@dataclass(frozen=True)
class Settings:
    name: str
    kafka_bootstrap: str
    database_url: str
    group_id: str = GROUP_ID
    topic: str = TOPIC
    dlq_topic: str = DLQ_TOPIC
    # Artificial work per message, so a burst builds visible lag.
    processing_delay_ms: int = 40
    # Waits between attempts before a message goes to the DLQ. They must add up to under 2 s,
    # or a single poison message would stall its partition for too long.
    retry_delays_ms: tuple[int, ...] = (100, 200, 400, 800)
    # How long a killed consumer stays away before rejoining the group.
    downtime_seconds: float = 10
    kill_marker_dir: str = "/markers"
    commands_host: str = "127.0.0.1"
    commands_port: int = 8082

    def __post_init__(self):
        if sum(self.retry_delays_ms) >= MAX_TOTAL_RETRY_MS:
            raise ValueError(f"retry delays must add up to under {MAX_TOTAL_RETRY_MS} ms")
        if any(d < 0 for d in self.retry_delays_ms) or self.processing_delay_ms < 0 or self.downtime_seconds < 0:
            raise ValueError("delays cannot be negative")

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        optional = {
            "group_id": env.get("GROUP_ID"),
            "topic": env.get("TOPIC"),
            "dlq_topic": env.get("DLQ_TOPIC"),
            "processing_delay_ms": env.get("PROCESSING_DELAY_MS") and int(env["PROCESSING_DELAY_MS"]),
            "retry_delays_ms": env.get("RETRY_DELAYS_MS") and tuple(
                int(x) for x in env["RETRY_DELAYS_MS"].split(",") if x.strip()),
            "downtime_seconds": env.get("DOWNTIME_SECONDS") and float(env["DOWNTIME_SECONDS"]),
            "kill_marker_dir": env.get("KILL_MARKER_DIR"),
            "commands_host": env.get("COMMANDS_HOST"),
            "commands_port": env.get("COMMANDS_PORT") and int(env["COMMANDS_PORT"]),
        }
        return cls(
            name=env["CONSUMER_NAME"],
            kafka_bootstrap=env.get("KAFKA_BOOTSTRAP", "127.0.0.1:9094"),
            database_url=env["DATABASE_URL"],
            **{k: v for k, v in optional.items() if v not in (None, "")},
        )
