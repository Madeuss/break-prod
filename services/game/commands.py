"""Calls the internal commands of the producer and the consumers. The only way the game
server touches the system: fixed URLs, fixed paths, and no player text except the session
token the server itself created."""

import httpx


class CommandFailed(Exception):
    pass


class Commands:
    def __init__(self, producer_url: str, consumer_urls: dict[str, str]):
        self.producer_url = producer_url
        self.consumer_urls = consumer_urls
        self.http = httpx.AsyncClient(timeout=10)

    async def _post(self, url: str, body: dict | None = None) -> dict:
        try:
            response = await self.http.post(url, json=body or {})
        except httpx.HTTPError as error:
            raise CommandFailed(f"{url}: {error}") from None
        if response.status_code >= 300:
            raise CommandFailed(f"{url}: {response.status_code}")
        return response.json()

    async def burst(self, session: str) -> int:
        return (await self._post(f"{self.producer_url}/burst", {"session": session}))["sent"]

    async def poison(self, session: str):
        await self._post(f"{self.producer_url}/poison", {"session": session})

    async def duplicate(self, session: str):
        await self._post(f"{self.producer_url}/duplicate", {"session": session})

    async def kill(self, consumer: str):
        url = self.consumer_urls[consumer]
        try:
            await self._post(f"{url}/kill")
        except CommandFailed:
            # The process exits right after answering, and the answer can get lost on the way.
            # If it no longer answers /health, the kill worked.
            try:
                await self.http.get(f"{url}/health", timeout=0.5)
            except httpx.HTTPError:
                return
            raise

    async def close(self):
        await self.http.aclose()
