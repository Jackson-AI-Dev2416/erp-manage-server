import asyncio
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketState


@dataclass
class ChatConnection:
    websocket: WebSocket
    user_id: uuid.UUID
    subscribed_rooms: set[uuid.UUID] = field(default_factory=set)
    session_token: str | None = None
    lan_ip: str | None = None


class ChatHub:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._by_user: dict[uuid.UUID, list[ChatConnection]] = {}
        self._presence_debounce_s = 0.4
        self._presence_generation = 0

    async def register(self, conn: ChatConnection) -> None:
        async with self._lock:
            self._by_user.setdefault(conn.user_id, []).append(conn)

    async def unregister(self, conn: ChatConnection) -> None:
        async with self._lock:
            rows = self._by_user.get(conn.user_id, [])
            self._by_user[conn.user_id] = [c for c in rows if c is not conn]
            if not self._by_user[conn.user_id]:
                del self._by_user[conn.user_id]

    async def subscribe(self, conn: ChatConnection, room_id: uuid.UUID) -> None:
        conn.subscribed_rooms.add(room_id)

    async def broadcast_room(
        self, room_id: uuid.UUID, payload: dict[str, Any], exclude_user: uuid.UUID | None = None
    ) -> None:
        async with self._lock:
            targets: list[ChatConnection] = []
            for uid, conns in self._by_user.items():
                if exclude_user and uid == exclude_user:
                    continue
                for c in conns:
                    if room_id in c.subscribed_rooms:
                        targets.append(c)
        await self._send_many(targets, payload)

    async def send_user(self, user_id: uuid.UUID, payload: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._by_user.get(user_id, []))
        await self._send_many(targets, payload)

    async def online_user_ids(self) -> list[uuid.UUID]:
        async with self._lock:
            return list(self._by_user.keys())

    async def lan_ips(self) -> dict[str, str]:
        async with self._lock:
            out: dict[str, str] = {}
            for uid, conns in self._by_user.items():
                ips = [c.lan_ip for c in conns if c.lan_ip]
                if not ips:
                    continue
                ips.sort(key=lambda s: (0 if s.startswith("192.168.") else 1 if s.startswith("10.") else 2, s))
                out[str(uid)] = ips[0]
            return out

    async def broadcast_all(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            targets: list[ChatConnection] = []
            for conns in self._by_user.values():
                targets.extend(conns)
        await self._send_many(targets, payload)

    async def broadcast_presence(self) -> None:
        """Coalesce rapid connect/disconnect/LAN announce into one WS fan-out."""
        self._presence_generation += 1
        generation = self._presence_generation
        await asyncio.sleep(self._presence_debounce_s)
        if generation != self._presence_generation:
            return
        online = await self.online_user_ids()
        lans = await self.lan_ips()
        await self.broadcast_all(
            {
                "type": "presence",
                "online_user_ids": [str(uid) for uid in online],
                "lan_ips": lans,
            }
        )

    async def _send_many(self, conns: list[ChatConnection], payload: dict[str, Any]) -> None:
        data = json.dumps(payload, default=str)
        dead: list[ChatConnection] = []
        for c in conns:
            if c.websocket.client_state != WebSocketState.CONNECTED:
                dead.append(c)
                continue
            try:
                await c.websocket.send_text(data)
            except Exception:
                dead.append(c)
        for c in dead:
            await self.unregister(c)


chat_hub = ChatHub()
