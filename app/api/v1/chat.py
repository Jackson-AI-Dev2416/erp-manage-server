import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, get_client_ip_dep, verify_csrf
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.modules.chat.service import ChatService
from app.modules.chat.notify import schedule_message_broadcast, schedule_room_client_event
from app.modules.chat.ws_hub import chat_hub
from app.schemas.chat import (
    ChatContactItem,
    ChatDirectoryUser,
    ChatMessageOut,
    ChatPublicKeyUpsert,
    ChatRoomKeyEnvelopeUpsert,
    ChatRoomListItem,
    DirectRoomCreate,
    GroupRoomCreate,
    GroupRoomRename,
    MessageEdit,
    MessageSend,
    RoomMemberChange,
)

router = APIRouter(prefix="/chat", tags=["chat"])


def get_chat_service() -> ChatService:
    return ChatService()


@router.get("/directory", response_model=list[ChatDirectoryUser])
def chat_directory(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[ChatDirectoryUser]:
    return svc.list_directory(db, actor)


@router.get("/contacts", response_model=list[ChatContactItem])
async def chat_contacts(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[ChatContactItem]:
    online = await chat_hub.online_user_ids()
    lans = await chat_hub.lan_ips()
    return svc.list_contacts(db, actor, online, lans)


@router.get("/presence")
async def chat_presence(
    actor: MfaCompleteUser,
) -> dict:
    online = await chat_hub.online_user_ids()
    return {"online_user_ids": [str(uid) for uid in online]}


@router.put("/crypto/public-key", dependencies=[Depends(verify_csrf)])
def upsert_public_key(
    body: ChatPublicKeyUpsert,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.set_public_key(db, actor, body.public_key_b64)


@router.get("/crypto/public-keys")
def list_public_keys(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[dict]:
    return svc.list_public_keys_for_directory(db, actor)


@router.get("/crypto/users/{user_id}/public-key")
def get_user_public_key(
    user_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.get_public_key(db, actor, user_id)


@router.put("/rooms/{room_id}/key-envelope", dependencies=[Depends(verify_csrf)])
def put_room_key_envelope(
    room_id: uuid.UUID,
    body: ChatRoomKeyEnvelopeUpsert,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.put_room_key_envelope(
        db, actor, room_id, body.user_id, body.envelope_b64
    )


@router.get("/rooms/{room_id}/key-envelope")
def get_my_room_key_envelope(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.get_my_room_key_envelope(db, actor, room_id)


@router.get("/rooms", response_model=list[ChatRoomListItem])
def list_rooms(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[ChatRoomListItem]:
    return svc.list_rooms(db, actor)


@router.post("/rooms/direct", dependencies=[Depends(verify_csrf)])
def create_direct(
    body: DirectRoomCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.create_direct(db, actor, body.other_user_id, ip)


@router.post("/rooms/group", dependencies=[Depends(verify_csrf)])
def create_group(
    body: GroupRoomCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.create_group(db, actor, body.name, body.member_ids, ip)


@router.delete("/rooms/{room_id}", dependencies=[Depends(verify_csrf)])
def delete_group(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.delete_group(db, actor, room_id, ip)
    return {"ok": True}


@router.patch("/rooms/{room_id}", dependencies=[Depends(verify_csrf)])
def rename_group(
    room_id: uuid.UUID,
    body: GroupRoomRename,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.update_group_name(db, actor, room_id, body.name, ip)


@router.post("/rooms/{room_id}/members", dependencies=[Depends(verify_csrf)])
def add_member(
    room_id: uuid.UUID,
    body: RoomMemberChange,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.add_member(db, actor, room_id, body.user_id, ip)
    return {"ok": True}


@router.delete("/rooms/{room_id}/members/{user_id}", dependencies=[Depends(verify_csrf)])
def remove_member(
    room_id: uuid.UUID,
    user_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.remove_member(db, actor, room_id, user_id, ip)
    return {"ok": True}


@router.get("/rooms/{room_id}/file-transfers")
def list_room_file_transfers(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[dict]:
    return svc.list_room_transfers(db, actor, room_id)


@router.post(
    "/rooms/{room_id}/file-transfers/{transfer_id}/hide-client",
    dependencies=[Depends(verify_csrf)],
)
def hide_file_transfer_client(
    room_id: uuid.UUID,
    transfer_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.hide_file_transfer_from_clients(db, actor, room_id, transfer_id, ip)
    schedule_room_client_event(
        str(room_id),
        "file_transfer_hidden",
        {"room_id": str(room_id), "transfer_id": str(transfer_id)},
    )
    return {"ok": True}


@router.get("/rooms/{room_id}/members")
def room_members(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> list[dict]:
    return svc.list_room_members(db, actor, room_id)


@router.get("/rooms/{room_id}/messages", response_model=list[ChatMessageOut])
def list_messages(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    before_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[ChatMessageOut]:
    return svc.list_messages(db, actor, room_id, before_id, limit)


@router.get("/rooms/{room_id}/messages/sync", response_model=list[ChatMessageOut])
def sync_messages(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    after_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=100),
) -> list[ChatMessageOut]:
    return svc.sync_messages(db, actor, room_id, after_id, limit)


@router.post(
    "/rooms/{room_id}/messages",
    response_model=ChatMessageOut,
    dependencies=[Depends(verify_csrf)],
)
def post_message(
    room_id: uuid.UUID,
    body: MessageSend,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> ChatMessageOut:
    out = svc.send_message(db, actor, room_id, body.body, body.client_message_id, body.sent_at)
    schedule_message_broadcast(str(room_id), out)
    return out


@router.patch(
    "/rooms/{room_id}/messages/{message_id}",
    response_model=ChatMessageOut,
    dependencies=[Depends(verify_csrf)],
)
def patch_message(
    room_id: uuid.UUID,
    message_id: uuid.UUID,
    body: MessageEdit,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> ChatMessageOut:
    out = svc.edit_message(db, actor, room_id, message_id, body.body, ip)
    schedule_room_client_event(
        str(room_id),
        "message_edited",
        {"room_id": str(room_id), "message": out},
    )
    return out


@router.post(
    "/rooms/{room_id}/clear-client-history",
    dependencies=[Depends(verify_csrf)],
)
def clear_client_history(
    room_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.clear_client_history(db, actor, room_id, ip)
    schedule_room_client_event(
        str(room_id),
        "history_cleared",
        {"room_id": str(room_id)},
    )
    return {"ok": True}


@router.get("/client-sync")
def client_sync(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.client_sync(db, actor)


@router.post(
    "/rooms/{room_id}/messages/{message_id}/hide-client",
    dependencies=[Depends(verify_csrf)],
)
def hide_message_client(
    room_id: uuid.UUID,
    message_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    svc.hide_message_from_clients(db, actor, room_id, message_id, ip)
    schedule_room_client_event(
        str(room_id),
        "message_hidden",
        {"room_id": str(room_id), "message_id": str(message_id)},
    )
    return {"ok": True}


@router.post("/rooms/{room_id}/read/{message_id}", dependencies=[Depends(verify_csrf)])
def mark_read(
    room_id: uuid.UUID,
    message_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    svc.mark_read(db, actor, room_id, message_id)
    return {"ok": True}


@router.get("/search", response_model=list[ChatMessageOut])
def search_messages(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    q: str = Query(min_length=1, max_length=128),
    limit: int = Query(default=30, ge=1, le=50),
) -> list[ChatMessageOut]:
    return svc.search(db, actor, q, limit)


@router.get("/storage-policy")
def storage_policy(
    actor: MfaCompleteUser,
    svc: ChatService = Depends(get_chat_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    if settings.app_env not in ("test", "verify") and not settings.effective_rbac_test_routes():
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Not found")
    return svc.verify_no_server_file_storage()
