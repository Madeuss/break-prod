import os
from dataclasses import dataclass, field

DEFAULT_CONSUMERS = "consumer-1=http://consumer-1:8082,consumer-2=http://consumer-2:8082,consumer-3=http://consumer-3:8082"


@dataclass(frozen=True)
class Settings:
    kafka_bootstrap: str = "127.0.0.1:9094"
    database_url: str = ""
    producer_url: str = "http://producer:8081"
    consumer_urls: dict[str, str] = field(default_factory=dict)
    # Take the client IP from X-Forwarded-For. Only behind a proxy that sets it, or anyone can fake an IP.
    trust_proxy: bool = False
    broadcast_hz: float = 10
    sample_hz: float = 4
    # Per IP: requests per second (with bursts up to 10), new sessions per minute, open sockets.
    requests_per_second: float = 5
    sessions_per_minute: int = 5
    sockets_per_ip: int = 5
    # Folder with the page (web/) and the models (assets/modelos/), served on the same origin as the API
    # so the session cookie needs no CORS. None serves only the API.
    web_dir: str | None = None

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        consumers = dict(pair.split("=", 1) for pair in env.get("CONSUMERS", DEFAULT_CONSUMERS).split(",") if pair)
        return cls(
            kafka_bootstrap=env.get("KAFKA_BOOTSTRAP", cls.kafka_bootstrap),
            database_url=env["DATABASE_URL"],
            producer_url=env.get("PRODUCER_URL", cls.producer_url),
            consumer_urls=consumers,
            trust_proxy=env.get("TRUST_PROXY", "false").lower() == "true",
            web_dir=env.get("WEB_DIR") or None,
        )
