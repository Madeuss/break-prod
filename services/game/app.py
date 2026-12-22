"""The game server: hands out anonymous sessions, accepts sabotages from a closed list under
the round rules, and streams the real state of the system over a WebSocket ten times a second."""

import asyncio
import itertools
import json
import random
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from game.commands import CommandFailed, Commands
from game.monitor import Monitor
from game.players import Player, Players, RateLimit
from game.rules import Referee, Refused
from game.scoreboard import Scoreboard
from game.settings import Settings

COOKIE = "session"
RECENT_EVENTS = 20


class Site(StaticFiles):
    """The page and the models. Browsers must check for a newer copy every time (a 304 when nothing
    changed), or a player keeps running yesterday's scripts against today's server."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["cache-control"] = "no-cache"
        return response


class SabotageRequest(BaseModel):
    kind: Literal["kill_consumer", "burst", "poison", "duplicate"]
    target: str | None = None  # a consumer name, only for kill_consumer; random if left out


def error(status: int, code: str, retry_after: float | None = None) -> JSONResponse:
    body = {"error": code}
    if retry_after is not None:
        body["retry_after_ms"] = round(retry_after * 1000)
    return JSONResponse(body, status_code=status)


def create_app(settings: Settings, referee: Referee, monitor: Monitor, commands: Commands,
               clock=time.time, rng: random.Random | None = None) -> FastAPI:
    rng = rng or random.Random()
    players = Players()
    scoreboard = Scoreboard()
    request_limit = RateLimit(settings.requests_per_second, 10)
    session_limit = RateLimit(settings.sessions_per_minute / 60, settings.sessions_per_minute)
    sockets: dict[WebSocket, tuple[str, Player | None]] = {}
    sockets_by_ip: dict[str, int] = defaultdict(int)
    sabotage_lock = asyncio.Lock()  # check, command and record happen as one step
    last_round = [0]
    events: deque[dict] = deque(maxlen=RECENT_EVENTS)  # the latest sabotages, so every screen can say who did what
    event_ids = itertools.count(1)

    async def broadcast():
        period = 1 / settings.broadcast_hz
        next_at = time.monotonic()
        while True:
            now = clock()
            state = public_state(now)
            if state["round"]["number"] != last_round[0]:
                last_round[0] = state["round"]["number"]
                scoreboard.forget_before(last_round[0])
            for websocket, (_, player) in list(sockets.items()):
                message = json.dumps(state | {"you": you(player, now)})
                try:
                    await asyncio.wait_for(websocket.send_text(message), timeout=0.5)
                except Exception:  # noqa: BLE001 - any failure to send means the same
                    sockets.pop(websocket, None)  # slow or gone: the client reconnects
            next_at += period
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        loop = asyncio.get_running_loop()
        # The monitor samples on its own thread; the scoreboard lives on the event loop.
        monitor.listeners.append(lambda snapshot: loop.call_soon_threadsafe(scoreboard.observe, snapshot, clock()))
        monitor.start()
        task = asyncio.create_task(broadcast())
        yield
        task.cancel()
        monitor.stop()
        await commands.close()

    app = FastAPI(title="game server", lifespan=lifespan)

    def client_ip(connection: Request | WebSocket) -> str:
        forwarded = connection.headers.get("x-forwarded-for")
        if settings.trust_proxy and forwarded:
            return forwarded.split(",")[0].strip()
        return connection.client.host if connection.client else "unknown"

    def you(player: Player | None, now: float) -> dict | None:
        if player is None:
            return None
        return {"nickname": player.nickname, "sabotages_left": referee.sabotages_left(player.session, now),
                "score": scoreboard.score_of(referee.round(now).number, player.session, monitor.latest)}

    def public_state(now: float) -> dict:
        snapshot = monitor.latest
        round_state = referee.round(now)
        return {
            "type": "state",
            "server_time": round(now * 1000),
            "sampled_at": round(snapshot.sampled_at * 1000) if snapshot else None,
            "healthy": snapshot is not None and not snapshot.errors,
            "round": {"number": round_state.number, "phase": round_state.phase,
                      "ends_in_ms": round((round_state.ends_at - now) * 1000)},
            "partitions": snapshot.partitions if snapshot else [],
            "consumers": snapshot.consumers if snapshot else [],
            "processed": snapshot.processed if snapshot else 0,
            "duplicates_blocked": snapshot.duplicates_blocked if snapshot else 0,
            "dlq_total": snapshot.dlq_total if snapshot else 0,
            "cooldowns_ms": {kind: round(left * 1000) for kind, left in referee.cooldowns(now).items()},
            "scoreboard": scoreboard.standings(round_state.number, snapshot),
            "events": list(events),
        }

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/api/state")
    def state(request: Request):
        now = clock()
        return public_state(now) | {"you": you(players.get(request.cookies.get(COOKIE), now), now)}

    @app.post("/api/session")
    def new_session(request: Request):
        now = clock()
        player = players.get(request.cookies.get(COOKIE), now)
        if player is None:
            ip = client_ip(request)
            if not session_limit.allow(ip):
                return error(429, "too_many_sessions")
            player = players.create(ip, now)
        response = JSONResponse(you(player, now))
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(COOKIE, player.session, httponly=True, samesite="strict", secure=secure,
                            max_age=2 * 60 * 60)
        return response

    @app.post("/api/sabotage")
    async def sabotage(body: SabotageRequest, request: Request):
        ip = client_ip(request)
        if not request_limit.allow(ip):
            return error(429, "too_many_requests")
        player = players.get(request.cookies.get(COOKIE), clock())
        if player is None:
            return error(401, "no_session")
        async with sabotage_lock:
            now = clock()
            try:
                referee.check(player.session, ip, body.kind, now)
            except Refused as refused:
                return error(429 if refused.code == "cooldown" else 409, refused.code, refused.retry_after)
            snapshot = monitor.latest
            round_number = referee.round(now).number
            target, count = None, None
            try:
                if body.kind == "kill_consumer":
                    up = [c["name"] for c in (snapshot.consumers if snapshot else []) if c["process_up"]]
                    if body.target is not None and body.target not in settings.consumer_urls:
                        return error(422, "unknown_target")
                    target = body.target or (rng.choice(up) if up else None)
                    if target is None or target not in up:
                        return error(409, "consumer_down")
                    await commands.kill(target)
                    scoreboard.consumer_killed(round_number, player.session, player.nickname, target, snapshot, now)
                elif body.kind == "burst":
                    count = await commands.burst(player.session)
                    scoreboard.burst_sent(round_number, player.session, player.nickname, count, snapshot, now)
                elif body.kind == "poison":
                    await commands.poison(player.session)
                else:
                    await commands.duplicate(player.session)
            except CommandFailed:
                return error(502, "system_unavailable")
            referee.record(player.session, ip, body.kind, now)
            scoreboard.sabotaged(round_number, player.session, player.nickname)
            events.append({"id": next(event_ids), "kind": body.kind, "nickname": player.nickname,
                           "target": target, "count": count, "at": round(now * 1000)})
            return {"ok": True, "kind": body.kind, "target": target,
                    "sabotages_left": referee.sabotages_left(player.session, now)}

    @app.websocket("/ws")
    async def websocket(websocket: WebSocket):
        ip = client_ip(websocket)
        if sockets_by_ip[ip] >= settings.sockets_per_ip:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        sockets_by_ip[ip] += 1
        sockets[websocket] = (ip, players.get(websocket.cookies.get(COOKIE), clock()))
        try:
            while True:
                await websocket.receive_text()  # clients have nothing to say; this just waits for the close
        except WebSocketDisconnect:
            pass
        finally:
            sockets.pop(websocket, None)
            sockets_by_ip[ip] -= 1
            if sockets_by_ip[ip] <= 0:
                del sockets_by_ip[ip]

    if settings.web_dir:
        @app.get("/", include_in_schema=False)
        def home():
            return RedirectResponse("/web/")

        # Last, so the API and the WebSocket routes above are matched first.
        app.mount("/", Site(directory=settings.web_dir, html=True), name="web")

    return app
