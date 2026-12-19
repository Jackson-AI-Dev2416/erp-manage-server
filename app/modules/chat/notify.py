import asyncio
import uuid
from typing import Any

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.chat import ChatRoomMember
from app.modules.chat.ws_hub import chat_hub


async def broadcast_file_transfer(room_id: uuid.UUID, transfer: dict[str, Any]) -> None:
    await chat_hub.broadcast_room(
        room_id,
        {"type": "file_transfer", "transfer": transfer},
    )


def _active_member_ids(room_id: uuid.UUID) -> list[uuid.UUID]:
    db = SessionLocal()
    try:
        stmt = select(ChatRoomMember.user_id).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.left_at.is_(None),
        )
        return list(db.scalars(stmt).all())
    finally:
        db.close()


async def broadcast_chat_message(room_id: uuid.UUID, message: dict[str, Any]) -> None:
    payload = {"type": "message", "message": message}
    member_ids = await asyncio.to_thread(_active_member_ids, room_id)
    if not member_ids:
        await chat_hub.broadcast_room(room_id, payload)
        return
    for user_id in member_ids:
        await chat_hub.send_user(user_id, payload)


def schedule_message_broadcast(room_id: str, message: dict[str, Any]) -> None:
    rid = uuid.UUID(room_id)
    payload = message

    async def _run() -> None:
        await broadcast_chat_message(rid, payload)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        asyncio.run(_run())


def schedule_room_client_event(room_id: str, event_type: str, payload: dict[str, Any]) -> None:
    rid = uuid.UUID(room_id)
    body = {"type": event_type, **payload}

    async def _run() -> None:
        await chat_hub.broadcast_room(rid, body)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        asyncio.run(_run())


def schedule_user_event(user_id: uuid.UUID, payload: dict[str, Any]) -> None:
    body = payload

    async def _run() -> None:
        await chat_hub.send_user(user_id, body)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        asyncio.run(_run())


def schedule_file_transfer_broadcast(room_id: str, transfer: dict[str, Any]) -> None:
    rid = uuid.UUID(room_id)
    payload = transfer

    async def _run() -> None:
        await broadcast_file_transfer(rid, payload)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        asyncio.run(_run())
