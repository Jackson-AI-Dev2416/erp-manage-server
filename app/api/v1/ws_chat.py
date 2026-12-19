import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.network import is_lan_browser_origin, normalize_lan_ipv4
from app.core.database import SessionLocal
from app.models.user import UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService
from app.modules.chat.notify import broadcast_chat_message
from app.modules.chat.service import ChatService
from app.modules.chat.ws_hub import ChatConnection, chat_hub

router = APIRouter(tags=["chat-ws"])

# Drop a socket that stops talking. A powered-off PC never sends a close frame.
_IDLE_RECEIVE_SECONDS = 40


def _is_messenger_client(websocket: WebSocket, settings: Settings) -> bool:
    client = websocket.headers.get("x-ts3-client") or websocket.headers.get("X-TS3-Client")
    return bool(client and client.strip() == settings.chat_messenger_client_header)


def _origin_allowed(websocket: WebSocket, settings: Settings) -> bool:
    if _is_messenger_client(websocket, settings) and settings.chat_messenger_ws_allow_no_origin:
        return True
    origin = websocket.headers.get("origin")
    if not origin:
        return settings.app_env == "test"
    allowed = {
        o.strip() for o in settings.chat_allowed_ws_origins.split(",") if o.strip()
    }
    if origin in allowed:
        return True
    if settings.app_env in ("development", "verify") and is_lan_browser_origin(origin):
        return True
    return False


def _resolve_ws_user(
    db: Session, websocket: WebSocket, settings: Settings
) -> tuple[Any, Any] | None:
    token = websocket.cookies.get(settings.session_cookie_name)
    auth = AuthService(settings, AuthRepository())
    return auth.resolve_session(db, token)


@dataclass(frozen=True)
class _WsAuthContext:
    user: Any
    user_id: uuid.UUID
    role: UserRole
    is_active: bool
    mfa_complete: bool

    @classmethod
    def load(
        cls, db: Session, websocket: WebSocket, settings: Settings
    ) -> "_WsAuthContext | None":
        resolved = _resolve_ws_user(db, websocket, settings)
        if resolved is None:
            return None
        session, user = resolved
        return cls(
            user=user,
            user_id=user.id,
            role=user.role,
            is_active=user.is_active,
            mfa_complete=session.mfa_complete,
        )

    def super_admin_pending_mfa(self) -> bool:
        return self.role == UserRole.SUPER_ADMIN and not self.mfa_complete

    def inactive(self) -> bool:
        return not self.is_active


@router.websocket("/ws/chat")
async def chat_websocket(
    websocket: WebSocket,
    settings: Settings = Depends(get_settings),
) -> None:
    if not _origin_allowed(websocket, settings):
        await websocket.close(code=4403)
        return

    db = SessionLocal()
    try:
        auth_ctx = _WsAuthContext.load(db, websocket, settings)
    finally:
        db.close()
    if auth_ctx is None:
        await websocket.close(code=4401)
        return
    if auth_ctx.super_admin_pending_mfa() or auth_ctx.inactive():
        await websocket.close(code=4403)
        return

    await websocket.accept()
    svc = ChatService()
    conn = ChatConnection(
        websocket=websocket,
        user_id=auth_ctx.user_id,
        session_token=websocket.cookies.get(settings.session_cookie_name),
    )
    await chat_hub.register(conn)
    await chat_hub.broadcast_presence()
    online = await chat_hub.online_user_ids()
    lans = await chat_hub.lan_ips()
    await websocket.send_json(
        {
            "type": "presence",
            "online_user_ids": [str(uid) for uid in online],
            "lan_ips": lans,
        }
    )

    try:
        while True:
            try:
                raw = await asyncio.wait_for(
                    websocket.receive_text(), timeout=_IDLE_RECEIVE_SECONDS
                )
            except TimeoutError:
                break
            db = SessionLocal()
            try:
                auth_ctx = _WsAuthContext.load(db, websocket, settings)
                if auth_ctx is None:
                    await websocket.close(code=4401)
                    break
                if auth_ctx.inactive() or auth_ctx.super_admin_pending_mfa():
                    await websocket.close(code=4403)
                    break
                user = auth_ctx.user

                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.send_json({"type": "error", "detail": "Invalid JSON"})
                    continue

                # One malformed request (e.g. a non-UUID id) must not drop the connection:
                # file_punch signalling for in-flight transfers rides on this socket.
                try:
                    await _dispatch(websocket, db, svc, conn, user, msg)
                except (ValueError, KeyError, TypeError, AttributeError):
                    db.rollback()
                    await websocket.send_json({"type": "error", "detail": "Invalid request"})
                except HTTPException as exc:
                    db.rollback()
                    await websocket.send_json({"type": "error", "detail": str(exc.detail)})
            finally:
                db.close()
    except WebSocketDisconnect:
        pass
    finally:
        await chat_hub.unregister(conn)
        await chat_hub.broadcast_presence()


async def _dispatch(
    websocket: WebSocket,
    db: Session,
    svc: ChatService,
    conn: ChatConnection,
    user: Any,
    msg: Any,
) -> None:
    mtype = msg.get("type")
    if mtype == "ping":
        return
    if mtype == "announce":
        ip = normalize_lan_ipv4(str(msg.get("lan_ip") or ""))
        if ip and ip != conn.lan_ip:
            conn.lan_ip = ip
            await chat_hub.broadcast_presence()
    elif mtype == "subscribe":
        room_id = uuid.UUID(str(msg["room_id"]))
        try:
            svc._require_member(db, room_id, user)
        except HTTPException:
            await websocket.send_json({"type": "error", "detail": "Forbidden"})
            return
        await chat_hub.subscribe(conn, room_id)
        await websocket.send_json({"type": "subscribed", "room_id": str(room_id)})
    elif mtype == "send":
        room_id = uuid.UUID(str(msg["room_id"]))
        body = str(msg.get("body", ""))
        client_id = msg.get("client_message_id")
        raw_sent = msg.get("sent_at")
        sent_at = None
        if raw_sent:
            sent_at = datetime.fromisoformat(str(raw_sent).replace("Z", "+00:00"))
        out = svc.send_message(db, user, room_id, body, client_id, sent_at)
        await broadcast_chat_message(room_id, out)
    elif mtype == "sync":
        room_id = uuid.UUID(str(msg["room_id"]))
        after_raw = msg.get("after_message_id")
        after_id = uuid.UUID(str(after_raw)) if after_raw else None
        rows = svc.sync_messages(db, user, room_id, after_id, 100)
        await websocket.send_json(
            {"type": "sync_result", "room_id": str(room_id), "messages": rows}
        )
    elif mtype == "read":
        room_id = uuid.UUID(str(msg["room_id"]))
        message_id = uuid.UUID(str(msg["message_id"]))
        svc.mark_read(db, user, room_id, message_id)
        await chat_hub.broadcast_room(
            room_id,
            {
                "type": "read",
                "room_id": str(room_id),
                "message_id": str(message_id),
                "user_id": str(user.id),
            },
        )
    elif mtype == "delivered":
        room_id = uuid.UUID(str(msg["room_id"]))
        message_id = uuid.UUID(str(msg["message_id"]))
        created = svc.mark_delivered(db, user, room_id, message_id)
        if created:
            await chat_hub.broadcast_room(
                room_id,
                {
                    "type": "delivered",
                    "room_id": str(room_id),
                    "message_id": str(message_id),
                    "user_id": str(user.id),
                },
            )
    elif mtype == "file_punch":
        room_id = uuid.UUID(str(msg["room_id"]))
        try:
            svc._require_member(db, room_id, user)
        except HTTPException:
            await websocket.send_json({"type": "error", "detail": "Forbidden"})
            return
        payload = {
            "type": "file_punch",
            "room_id": str(room_id),
            "transfer_id": str(msg.get("transfer_id", "")),
            "host": str(msg.get("host", "")),
            "port": int(msg.get("port", 0)),
            "sender_user_id": str(user.id),
        }
        target = msg.get("target_user_id")
        if target:
            try:
                target_id = uuid.UUID(str(target))
            except ValueError:
                await websocket.send_json({"type": "error", "detail": "Invalid target_user_id"})
                return
            await chat_hub.send_user(target_id, payload)
        else:
            await chat_hub.broadcast_room(
                room_id,
                payload,
                exclude_user=user.id,
            )
    elif mtype == "file_punch_request":
        room_id = uuid.UUID(str(msg["room_id"]))
        transfer_id = uuid.UUID(str(msg["transfer_id"]))
        try:
            detail = svc.get_transfer(db, user, transfer_id)
        except HTTPException:
            await websocket.send_json({"type": "error", "detail": "Forbidden"})
            return
        if detail.get("room_id") != str(room_id):
            await websocket.send_json({"type": "error", "detail": "Room mismatch"})
            return
        sender_id = uuid.UUID(detail["sender_user_id"])
        await chat_hub.send_user(
            sender_id,
            {
                "type": "file_punch_request",
                "room_id": str(room_id),
                "transfer_id": str(transfer_id),
            },
        )
    elif mtype == "clear_client_history":
        room_id = uuid.UUID(str(msg["room_id"]))
        svc.clear_client_history(db, user, room_id, None)
        await websocket.send_json({"type": "history_cleared_ack", "room_id": str(room_id)})
    else:
        await websocket.send_json({"type": "error", "detail": "Unknown type"})
