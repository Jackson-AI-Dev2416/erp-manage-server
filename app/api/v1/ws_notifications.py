import json

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.v1.ws_chat import _origin_allowed, _resolve_ws_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.user import UserRole
from app.modules.chat.ws_hub import ChatConnection, chat_hub
from sqlalchemy.orm import Session

router = APIRouter(tags=["notifications-ws"])


@router.websocket("/ws/notifications")
async def notifications_websocket(
    websocket: WebSocket,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    if not _origin_allowed(websocket, settings):
        await websocket.close(code=4403)
        return
    resolved = _resolve_ws_user(db, websocket, settings)
    if resolved is None:
        await websocket.close(code=4401)
        return
    session, user = resolved
    if user.role == UserRole.SUPER_ADMIN and not session.mfa_complete:
        await websocket.close(code=4403)
        return
    await websocket.accept()
    conn = ChatConnection(websocket=websocket, user_id=user.id)
    await chat_hub.register(conn)
    try:
        while True:
            raw = await websocket.receive_text()
            resolved = _resolve_ws_user(db, websocket, settings)
            if resolved is None:
                await websocket.close(code=4401)
                break
            session, user = resolved
            if not user.is_active:
                await websocket.close(code=4403)
                break
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await chat_hub.unregister(conn)
