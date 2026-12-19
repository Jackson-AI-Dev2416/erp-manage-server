import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, get_client_ip_dep, verify_csrf
from app.api.v1.chat_transfer_notify import notify_transfer_update
from app.core.database import get_db
from app.modules.chat.service import ChatService
from app.schemas.chat import (
    FileTransferComplete,
    FileTransferCreate,
    FileTransferPause,
    FileTransferRecipientComplete,
    FileTransferRespond,
)

router = APIRouter(prefix="/file-transfers", tags=["file-transfers"])


def get_chat_service() -> ChatService:
    return ChatService()


@router.post("", dependencies=[Depends(verify_csrf)])
def create_transfer(
    body: FileTransferCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.create_file_transfer(
        db,
        actor,
        body.room_id,
        body.file_name,
        body.file_size_bytes,
        body.mime_type,
        body.recipient_ids,
        ip,
        caption=body.caption,
        is_folder=body.is_folder,
        items=[i.model_dump() for i in body.items] if body.items else None,
    )
    notify_transfer_update(out)
    return out


@router.get("/{transfer_id}")
def get_transfer(
    transfer_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    return svc.get_transfer(db, actor, transfer_id)


@router.post("/{transfer_id}/respond", dependencies=[Depends(verify_csrf)])
def respond_transfer(
    transfer_id: uuid.UUID,
    body: FileTransferRespond,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.respond_transfer(db, actor, transfer_id, body.accept, ip)
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/cancel", dependencies=[Depends(verify_csrf)])
def cancel_transfer(
    transfer_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.cancel_transfer(db, actor, transfer_id, ip)
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/complete", dependencies=[Depends(verify_csrf)])
def complete_transfer(
    transfer_id: uuid.UUID,
    body: FileTransferComplete,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.complete_transfer(
        db,
        actor,
        transfer_id,
        body.recipient_user_id,
        body.success,
        body.reason,
        body.transport_mode,
        ip,
    )
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/in-progress", dependencies=[Depends(verify_csrf)])
def mark_in_progress(
    transfer_id: uuid.UUID,
    body: FileTransferComplete,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    if body.recipient_user_id is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="recipient_user_id required")
    out = svc.mark_transfer_in_progress(
        db, actor, transfer_id, body.recipient_user_id
    )
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/pause", dependencies=[Depends(verify_csrf)])
def pause_transfer(
    transfer_id: uuid.UUID,
    body: FileTransferPause,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.pause_transfer(db, actor, transfer_id, body.bytes_done, ip)
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/resume", dependencies=[Depends(verify_csrf)])
def resume_transfer(
    transfer_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.resume_transfer(db, actor, transfer_id, ip)
    notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/delivered", dependencies=[Depends(verify_csrf)])
def mark_delivered(
    transfer_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
) -> dict:
    out, changed = svc.mark_transfer_delivered(db, actor, transfer_id)
    if changed:
        notify_transfer_update(out)
    return out


@router.post("/{transfer_id}/recipient-complete", dependencies=[Depends(verify_csrf)])
def recipient_complete(
    transfer_id: uuid.UUID,
    body: FileTransferRecipientComplete,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: ChatService = Depends(get_chat_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    out = svc.recipient_complete(db, actor, transfer_id, body.success, body.reason, ip)
    notify_transfer_update(out)
    return out
