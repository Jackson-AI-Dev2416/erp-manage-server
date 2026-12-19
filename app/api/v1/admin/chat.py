import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import OrgAdminUser, SuperAdminUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.modules.chat.service import ChatService
router = APIRouter(prefix="/admin/chat", tags=["admin-chat"])


def get_chat_service() -> ChatService:
    return ChatService()


@router.get("/browse")
def admin_chat_browse(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.admin_chat_browse(db, actor, ip)


@router.get("/rooms")
def admin_list_rooms(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> list[dict]:
    return svc.admin_list_rooms(db, actor, ip)


@router.get("/rooms/{room_id}/messages")
def admin_room_messages(
    room_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> list[dict]:
    return svc.admin_list_messages(db, actor, room_id, ip)


@router.delete(
    "/rooms/{room_id}",
    dependencies=[Depends(verify_csrf)],
)
def admin_delete_group(
    room_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.admin_delete_group(db, actor, room_id, ip)


@router.delete(
    "/rooms/{room_id}/history",
    dependencies=[Depends(verify_csrf)],
)
def admin_purge_room_history(
    room_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.admin_purge_room_history(db, actor, room_id, ip)


@router.post(
    "/purge-all",
    dependencies=[Depends(verify_csrf)],
)
def admin_purge_all_history(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.admin_purge_all_history(db, actor, ip)


@router.get("/rooms/{room_id}/file-transfers")
def admin_room_file_transfers(
    room_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> list[dict]:
    return svc.admin_list_room_transfers(db, actor, room_id, ip)


admin_file_router = APIRouter(prefix="/admin/file-transfers", tags=["admin-file-transfers"])


@admin_file_router.get("")
def admin_list_file_transfers(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> list[dict]:
    return svc.admin_list_transfers(db, actor, ip)
