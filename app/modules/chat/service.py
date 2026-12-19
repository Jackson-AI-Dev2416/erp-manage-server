import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import PurePosixPath

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.chat import (
    ChatAuditEvent,
    ChatFileTransfer,
    ChatFileTransferRecipient,
    ChatMessage,
    ChatRoom,
    ChatRoomMember,
    ChatRoomType,
    FileTransferStatus,
)
from app.models.employee_profile import EmployeeProfile
from app.models.user import User, UserRole
from app.modules.chat.notify import schedule_user_event
from app.modules.chat.repository import ChatRepository
from app.modules.auth.repository import AuthRepository

_FILENAME_BAD = re.compile(r"[\x00-\x1f]|/|\\\\")
_PATH_SEGMENT_BAD = re.compile(r'[\x00-\x1f<>:"|?*]')
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_MAX_BUNDLE_ITEMS = 1000
_PREVIEW_MAX_CHARS = 120


def _contact_recency_key(row: dict) -> tuple:
    """Newest conversation first. People with no messages stay at the bottom."""
    at = row.get("last_message_at")
    if not isinstance(at, datetime):
        return (1, 0.0, str(row.get("login_id") or "").lower())
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return (0, -at.timestamp(), str(row.get("login_id") or "").lower())


_ACTIVE_TRANSFER_STATUSES = (
    FileTransferStatus.ACCEPTED,
    FileTransferStatus.IN_PROGRESS,
)


class ChatService:
    def __init__(
        self,
        repository: ChatRepository | None = None,
        users: AuthRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or ChatRepository()
        self._users = users or AuthRepository()
        self._settings = settings or get_settings()

    def _audit(
        self,
        db: Session,
        actor: User | None,
        room_id: uuid.UUID | None,
        event_type: str,
        detail: str | None,
        ip: str | None,
    ) -> None:
        self._repo.add_audit(
            db,
            ChatAuditEvent(
                actor_user_id=actor.id if actor else None,
                room_id=room_id,
                event_type=event_type,
                detail=detail,
                ip_address=ip,
            ),
        )

    def _require_member(self, db: Session, room_id: uuid.UUID, user: User) -> None:
        if user.role == UserRole.SUPER_ADMIN:
            return
        if not self._repo.is_active_member(db, room_id, user.id):
            raise HTTPException(status_code=403, detail="Forbidden")

    def _sanitize_filename(self, name: str) -> str:
        base = PurePosixPath(name.replace("\\", "/")).name
        if not base or _FILENAME_BAD.search(base):
            raise HTTPException(status_code=400, detail="Invalid file name")
        if len(base) > 512:
            raise HTTPException(status_code=400, detail="File name too long")
        return base

    def _sanitize_relative_path(self, raw: str) -> str:
        """Bundle item path relative to the receiver's chosen folder; must never escape it."""
        path = raw.replace("\\", "/")
        if path.startswith("/") or _DRIVE_PREFIX.match(path):
            raise HTTPException(status_code=400, detail="Invalid item path")
        parts = path.split("/")
        for part in parts:
            if part in ("", ".", "..") or _PATH_SEGMENT_BAD.search(part) or len(part) > 255:
                raise HTTPException(status_code=400, detail="Invalid item path")
        return "/".join(parts)

    def _normalize_manifest(
        self, items: list[dict] | None, file_name: str, file_size_bytes: int, is_folder: bool
    ) -> list[dict] | None:
        if not items:
            if is_folder:
                raise HTTPException(status_code=400, detail="Folder transfer requires items")
            return None
        if len(items) > _MAX_BUNDLE_ITEMS:
            raise HTTPException(status_code=400, detail="Too many files")
        out: list[dict] = []
        seen: set[str] = set()
        total = 0
        for item in items:
            path = self._sanitize_relative_path(str(item["path"]))
            key = path.lower()
            if key in seen:
                raise HTTPException(status_code=400, detail="Duplicate item path")
            seen.add(key)
            size = int(item["size"])
            if size < 0:
                raise HTTPException(status_code=400, detail="Invalid item size")
            total += size
            out.append({"path": path, "size": size})
        if total != file_size_bytes:
            raise HTTPException(status_code=400, detail="Item sizes do not match total size")
        if is_folder:
            roots = {p["path"].split("/", 1)[0] for p in out}
            if roots != {file_name}:
                raise HTTPException(status_code=400, detail="Folder items must be inside the folder")
        return out

    @staticmethod
    def _manifest_from_json(raw: str | None) -> list[dict] | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        return data if isinstance(data, list) else None

    def _visible_in_chat_directory(self, db: Session, u: User) -> bool:
        """Messenger/web address book: who may appear in GET /chat/contacts.

        - Inactive or never logged in: hidden
        - Bootstrap SUPER_ADMIN (CLI, no employee_profiles row): hidden
        - No chat public key (never completed messenger login / key upload): hidden
        """
        if not u.is_active:
            return False
        if u.last_login_at is None:
            return False
        if u.role == UserRole.SUPER_ADMIN:
            profile = db.scalar(
                select(EmployeeProfile).where(EmployeeProfile.user_id == u.id)
            )
            if profile is None:
                return False
        if self._repo.get_public_key(db, u.id) is None:
            return False
        return True

    def list_directory(self, db: Session, actor: User) -> list[dict]:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        users = self._users.list_users(db)
        return [
            {
                "id": str(u.id),
                "login_id": u.login_id,
                "display_name": u.display_name,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            }
            for u in users
            if u.id != actor.id and self._visible_in_chat_directory(db, u)
        ]

    def list_room_members(self, db: Session, actor: User, room_id: uuid.UUID) -> list[dict]:
        self._require_member(db, room_id, actor)
        ids = self._repo.list_member_user_ids(db, room_id)
        out: list[dict] = []
        for uid in ids:
            u = self._users.get_user_by_id(db, uid)
            if u:
                out.append(
                    {
                        "user_id": str(u.id),
                        "login_id": u.login_id,
                        "display_name": u.display_name,
                    }
                )
        return out

    def list_rooms(self, db: Session, actor: User) -> list[dict]:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        rooms = self._repo.list_rooms_for_user(db, actor.id)
        out: list[dict] = []
        for room in rooms:
            unread = self._repo.unread_count(db, room.id, actor.id)
            preview, preview_at, preview_mine = self._last_preview(db, room.id, actor.id)
            out.append(
                {
                    "id": str(room.id),
                    "room_type": room.room_type.value,
                    "name": room.name,
                    "unread_count": unread,
                    "updated_at": room.updated_at,
                    "last_message_preview": preview,
                    "last_message_at": preview_at,
                    "last_message_mine": preview_mine,
                    "created_by_user_id": str(room.created_by_user_id)
                    if room.created_by_user_id
                    else None,
                }
            )
        return out

    def _last_preview(
        self, db: Session, room_id: uuid.UUID, viewer_id: uuid.UUID
    ) -> tuple[str | None, datetime | None, bool]:
        last = self._repo.last_visible_activity(db, room_id, viewer_id)
        if last is None:
            return None, None, False
        mine = last.sender_user_id == viewer_id
        if isinstance(last, ChatMessage):
            text = " ".join(last.body.split())
            return text[:_PREVIEW_MAX_CHARS], last.sent_at, mine
        if last.file_name.lower().startswith("snapshot-"):
            text = "📷 Snapshot"
        elif last.is_folder:
            text = f"📁 {last.file_name}"
        elif (last.item_count or 1) > 1:
            text = f"📎 {last.file_name} and {last.item_count - 1} more"
        else:
            text = f"📎 {last.file_name}"
        return text[:_PREVIEW_MAX_CHARS], last.created_at, mine

    def create_direct(
        self, db: Session, actor: User, other_user_id: uuid.UUID, ip: str | None
    ) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        other = self._users.get_user_by_id(db, other_user_id)
        if other is None or not other.is_active:
            raise HTTPException(status_code=400, detail="Invalid user")
        if other.id == actor.id:
            raise HTTPException(status_code=400, detail="Cannot chat with self")
        existing = self._repo.find_direct_room(db, actor.id, other.id)
        if existing:
            return {"id": str(existing.id), "room_type": "direct"}
        room = ChatRoom(room_type=ChatRoomType.DIRECT, created_by_user_id=actor.id)
        self._repo.add_room(db, room)
        for uid in (actor.id, other.id):
            self._repo.add_member(db, ChatRoomMember(room_id=room.id, user_id=uid))
        self._audit(db, actor, room.id, "room_created", "direct", ip)
        db.commit()
        return {"id": str(room.id), "room_type": "direct"}

    def create_group(
        self,
        db: Session,
        actor: User,
        name: str,
        member_ids: list[uuid.UUID],
        ip: str | None,
    ) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        if not name.strip():
            raise HTTPException(status_code=400, detail="Name required")
        members = set(member_ids)
        members.add(actor.id)
        room = ChatRoom(
            room_type=ChatRoomType.GROUP,
            name=name.strip()[:256],
            created_by_user_id=actor.id,
        )
        self._repo.add_room(db, room)
        for uid in members:
            user = self._users.get_user_by_id(db, uid)
            if user is None or not user.is_active:
                raise HTTPException(status_code=400, detail="Invalid member")
            self._repo.add_member(db, ChatRoomMember(room_id=room.id, user_id=uid))
        self._audit(db, actor, room.id, "room_created", "group", ip)
        db.commit()
        for uid in members:
            if uid == actor.id:
                continue
            schedule_user_event(
                uid,
                {
                    "type": "group_added",
                    "room_id": str(room.id),
                    "name": room.name,
                    "created_by_login_id": actor.login_id,
                },
            )
        return {"id": str(room.id), "room_type": "group", "name": room.name}

    def update_group_name(
        self, db: Session, actor: User, room_id: uuid.UUID, name: str, ip: str | None
    ) -> dict:
        self._require_member(db, room_id, actor)
        room = self._repo.get_room(db, room_id)
        if room is None or room.room_type != ChatRoomType.GROUP:
            raise HTTPException(status_code=404, detail="Room not found")
        room.name = name.strip()[:256]
        self._audit(db, actor, room_id, "room_renamed", room.name, ip)
        db.commit()
        return {"id": str(room.id), "name": room.name}

    def add_member(
        self, db: Session, actor: User, room_id: uuid.UUID, user_id: uuid.UUID, ip: str | None
    ) -> None:
        self._require_member(db, room_id, actor)
        room = self._repo.get_room(db, room_id)
        if room is None or room.room_type != ChatRoomType.GROUP:
            raise HTTPException(status_code=400, detail="Not a group room")
        user = self._users.get_user_by_id(db, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=400, detail="Invalid user")
        self._repo.add_member(db, ChatRoomMember(room_id=room_id, user_id=user_id))
        self._audit(db, actor, room_id, "member_added", str(user_id), ip)
        db.commit()

    def remove_member(
        self, db: Session, actor: User, room_id: uuid.UUID, user_id: uuid.UUID, ip: str | None
    ) -> None:
        self._require_member(db, room_id, actor)
        room = self._repo.get_room(db, room_id)
        if room is None or room.room_type != ChatRoomType.GROUP:
            raise HTTPException(status_code=400, detail="Not a group room")
        stmt_member = db.scalars(
            select(ChatRoomMember).where(
                ChatRoomMember.room_id == room_id,
                ChatRoomMember.user_id == user_id,
                ChatRoomMember.left_at.is_(None),
            )
        ).first()
        if stmt_member is None:
            raise HTTPException(status_code=404, detail="Member not found")
        stmt_member.left_at = datetime.now(timezone.utc)
        self._audit(db, actor, room_id, "member_removed", str(user_id), ip)
        db.commit()

    def delete_group(self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None) -> None:
        self._require_member(db, room_id, actor)
        room = self._repo.get_room(db, room_id)
        if room is None or room.room_type != ChatRoomType.GROUP:
            raise HTTPException(status_code=404, detail="Room not found")
        if room.created_by_user_id != actor.id:
            raise HTTPException(status_code=403, detail="Only the creator can delete this group")
        member_ids = self._repo.list_member_user_ids(db, room_id)
        now = datetime.now(timezone.utc)
        self._repo.mark_members_left(db, room_id, now)
        room.updated_at = now
        room_name = (room.name or "").strip()
        detail = f"{room_name} {room_id}" if room_name else str(room_id)
        self._audit(db, actor, room_id, "group_deleted", detail[:512], ip)
        db.commit()
        for uid in member_ids:
            schedule_user_event(uid, {"type": "group_deleted", "room_id": str(room_id)})

    def send_message(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        body: str,
        client_message_id: str | None,
        sent_at: datetime | None = None,
    ) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        self._require_member(db, room_id, actor)
        text = body.strip()
        if not text:
            raise HTTPException(status_code=400, detail="Empty message")
        if len(text) > 8000:
            raise HTTPException(status_code=400, detail="Message too long")
        if client_message_id:
            existing = self._repo.get_message_by_client_id(db, room_id, client_message_id)
            if existing:
                return self._msg_dict(existing)
        msg = ChatMessage(
            room_id=room_id,
            sender_user_id=actor.id,
            body=text,
            client_message_id=client_message_id,
        )
        when = _utc_sent_at(sent_at)
        if when is not None:
            msg.sent_at = when
        try:
            self._repo.add_message(db, msg)
            room = self._repo.get_room(db, room_id)
            if room:
                room.updated_at = datetime.now(timezone.utc)
            db.flush()
            db.commit()
            db.refresh(msg)
        except IntegrityError:
            db.rollback()
            if client_message_id:
                existing = self._repo.get_message_by_client_id(db, room_id, client_message_id)
                if existing:
                    return self._msg_dict(existing)
            raise
        return self._msg_dict(msg)

    def edit_message(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        message_id: uuid.UUID,
        body: str,
        ip: str | None,
    ) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        self._require_member(db, room_id, actor)
        msg = self._repo.get_message(db, message_id)
        if msg is None or msg.room_id != room_id:
            raise HTTPException(status_code=404, detail="Not found")
        if msg.sender_user_id != actor.id:
            raise HTTPException(status_code=403, detail="Forbidden")
        if msg.hidden_from_clients_at is not None:
            raise HTTPException(status_code=400, detail="Message removed")
        text = (body or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Empty message")
        if len(text) > 8000:
            raise HTTPException(status_code=400, detail="Message too long")
        if (msg.body or "").strip().startswith("E1:"):
            raise HTTPException(status_code=400, detail="Cannot edit encrypted message")
        if text == (msg.body or "").strip():
            return self._msg_dict(msg)
        msg.body = text
        msg.edited_at = datetime.now(timezone.utc)
        room = self._repo.get_room(db, room_id)
        if room:
            room.updated_at = datetime.now(timezone.utc)
        self._audit(db, actor, room_id, "message_edited", str(message_id), ip)
        db.commit()
        db.refresh(msg)
        return self._msg_dict(msg)

    @staticmethod
    def _admin_body_preview(body: str) -> str:
        text = (body or "").strip()
        if text.startswith("E1:"):
            return "[이전 클라이언트 암호화 메시지]"
        if len(text) > 120:
            return text[:120] + "…"
        return text

    def _msg_dict(self, msg: ChatMessage, sender: User | None = None) -> dict:
        sent = msg.sent_at
        body = msg.body or ""
        out = {
            "id": str(msg.id),
            "room_id": str(msg.room_id),
            "sender_user_id": str(msg.sender_user_id),
            "body": body,
            "client_message_id": msg.client_message_id,
            "sent_at": sent.isoformat() if sent else None,
            "edited_at": msg.edited_at.isoformat() if msg.edited_at else None,
            "is_encrypted": body.strip().startswith("E1:"),
            "preview": self._admin_body_preview(body),
        }
        if sender is not None:
            out["sender_login_id"] = sender.login_id
            out["sender_display_name"] = sender.display_name
        return out

    def _user_brief(self, u: User) -> dict:
        return {
            "user_id": str(u.id),
            "login_id": u.login_id,
            "display_name": u.display_name,
        }

    def _admin_room_dict(self, db: Session, room: ChatRoom) -> dict:
        member_ids = self._repo.list_member_user_ids(db, room.id)
        members: list[dict] = []
        for uid in member_ids:
            u = self._users.get_user_by_id(db, uid)
            if u:
                members.append(self._user_brief(u))
        last_msg = self._repo.get_last_message(db, room.id, client_visible_only=True)
        msg_count = self._repo.count_messages(db, room.id)
        file_count = self._repo.count_transfers_for_room(db, room.id)
        if room.room_type == ChatRoomType.DIRECT:
            if len(members) >= 2:
                title = f"{members[0]['display_name']} ↔ {members[1]['display_name']}"
                subtitle = f"{members[0]['login_id']} · {members[1]['login_id']}"
            elif len(members) == 1:
                title = f"{members[0]['display_name']} (1:1)"
                subtitle = members[0]["login_id"]
            else:
                title = "알 수 없는 1:1 대화"
                subtitle = "참가자 정보 없음"
        elif room.room_type == ChatRoomType.GROUP:
            names = ", ".join(m["display_name"] for m in members[:4])
            if len(members) > 4:
                names += f" 외 {len(members) - 4}명"
            title = room.name or f"그룹: {names}"
            subtitle = f"참여 {len(members)}명"
        else:
            title = room.name or "대화방"
            subtitle = ", ".join(m["display_name"] for m in members) or "—"
        return {
            "id": str(room.id),
            "room_type": room.room_type.value,
            "name": room.name,
            "title": title,
            "subtitle": subtitle,
            "members": members,
            "updated_at": room.updated_at.isoformat() if room.updated_at else None,
            "message_count": msg_count,
            "file_transfer_count": file_count,
            "last_message_at": last_msg.sent_at.isoformat() if last_msg and last_msg.sent_at else None,
            "last_message_preview": self._admin_body_preview(last_msg.body) if last_msg else None,
        }

    def _outbound_receipt_for(
        self,
        db: Session,
        msg: ChatMessage,
        actor: User,
        peer_user_ids: list[uuid.UUID],
    ) -> str | None:
        if msg.sender_user_id != actor.id or not peer_user_ids:
            return None
        watermark = self._repo.peer_read_watermark(db, msg.room_id, peer_user_ids)
        if watermark is not None and msg.sent_at <= watermark:
            return "read"
        delivered_ids = set(self._repo.list_delivered_user_ids(db, msg.id))
        if any(pid in delivered_ids for pid in peer_user_ids):
            return "delivered"
        return "sent"

    def _messages_with_receipts(
        self, db: Session, actor: User, room_id: uuid.UUID, rows: list[ChatMessage]
    ) -> list[dict]:
        peer_ids = [
            uid
            for uid in self._repo.list_member_user_ids(db, room_id)
            if uid != actor.id
        ]
        out: list[dict] = []
        for msg in rows:
            d = self._msg_dict(msg)
            receipt = self._outbound_receipt_for(db, msg, actor, peer_ids)
            if receipt is not None:
                d["outbound_receipt"] = receipt
            out.append(d)
        return out

    def list_messages(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        before_id: uuid.UUID | None,
        limit: int,
    ) -> list[dict]:
        self._require_member(db, room_id, actor)
        rows = self._repo.list_messages_before(
            db, room_id, before_id, min(limit, 100), client_visible_only=True, viewer_id=actor.id
        )
        return self._messages_with_receipts(db, actor, room_id, rows)

    def sync_messages(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        after_id: uuid.UUID | None,
        limit: int,
    ) -> list[dict]:
        self._require_member(db, room_id, actor)
        rows = self._repo.list_messages(
            db, room_id, after_id, min(limit, 100), client_visible_only=True, viewer_id=actor.id
        )
        return self._messages_with_receipts(db, actor, room_id, rows)

    def clear_client_history(
        self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None
    ) -> None:
        self._require_member(db, room_id, actor)
        now = datetime.now(timezone.utc)
        updated = self._repo.clear_history_for_all_members(db, room_id, now)
        if updated == 0:
            raise HTTPException(status_code=403, detail="Forbidden")
        self._audit(db, actor, room_id, "client_history_cleared", None, ip)
        db.commit()

    def hide_message_from_clients(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        message_id: uuid.UUID,
        ip: str | None,
    ) -> bool:
        """Hide from every member client; server row kept for admin."""
        self._require_member(db, room_id, actor)
        msg = db.get(ChatMessage, message_id)
        if msg is None or msg.room_id != room_id:
            raise HTTPException(status_code=404, detail="Message not found")
        now = datetime.now(timezone.utc)
        self._repo.hide_message_from_clients(db, msg, now)
        self._audit(db, actor, room_id, "message_hidden_from_clients", str(message_id), ip)
        db.commit()
        return True

    def hide_file_transfer_from_clients(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        transfer_id: uuid.UUID,
        ip: str | None,
    ) -> bool:
        """Hide from every member client; server row kept for admin."""
        self._require_member(db, room_id, actor)
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None or transfer.room_id != room_id:
            raise HTTPException(status_code=404, detail="Transfer not found")
        now = datetime.now(timezone.utc)
        self._repo.hide_transfer_from_clients(db, transfer, now)
        self._audit(db, actor, room_id, "file_transfer_hidden_from_clients", str(transfer_id), ip)
        db.commit()
        return True

    def client_sync(self, db: Session, actor: User) -> dict:
        """Tombstones for offline clients — apply locally on login without deleting server rows."""
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        memberships = self._repo.list_active_memberships_for_user(db, actor.id)
        room_ids = [m.room_id for m in memberships]
        room_clears = [
            {
                "room_id": str(m.room_id),
                "cleared_at": m.history_cleared_at.isoformat(),
            }
            for m in memberships
            if m.history_cleared_at is not None
        ]
        hidden_messages = [
            str(mid) for mid in self._repo.list_hidden_from_clients_message_ids(db, room_ids)
        ]
        hidden_transfers = [
            str(tid) for tid in self._repo.list_hidden_from_clients_transfer_ids(db, room_ids)
        ]
        return {
            "room_clears": room_clears,
            "hidden_message_ids": hidden_messages,
            "hidden_transfer_ids": hidden_transfers,
        }

    def mark_read(
        self, db: Session, actor: User, room_id: uuid.UUID, message_id: uuid.UUID
    ) -> None:
        self._require_member(db, room_id, actor)
        msg = db.get(ChatMessage, message_id)
        if msg is None or msg.room_id != room_id:
            raise HTTPException(status_code=404, detail="Message not found")
        self._repo.mark_read(db, message_id, actor.id)
        db.commit()

    def mark_delivered(
        self, db: Session, actor: User, room_id: uuid.UUID, message_id: uuid.UUID
    ) -> bool:
        self._require_member(db, room_id, actor)
        msg = db.get(ChatMessage, message_id)
        if msg is None or msg.room_id != room_id:
            raise HTTPException(status_code=404, detail="Message not found")
        if msg.sender_user_id == actor.id:
            return False
        created = self._repo.mark_delivered(db, message_id, actor.id)
        if created:
            db.commit()
        return created

    def set_public_key(self, db: Session, actor: User, public_key_b64: str) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        key = public_key_b64.strip()
        if len(key) < 32 or len(key) > 4096:
            raise HTTPException(status_code=400, detail="Invalid public key")
        self._repo.upsert_public_key(db, actor.id, key)
        db.commit()
        return {"ok": True}

    def get_public_key(self, db: Session, actor: User, user_id: uuid.UUID) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        row = self._repo.get_public_key(db, user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Public key not found")
        return {"user_id": str(user_id), "public_key_b64": row.public_key_b64}

    def list_public_keys_for_directory(self, db: Session, actor: User) -> list[dict]:
        users = self._users.list_users(db)
        ids = [u.id for u in users if u.is_active and u.id != actor.id]
        rows = self._repo.list_public_keys(db, ids)
        return [{"user_id": str(r.user_id), "public_key_b64": r.public_key_b64} for r in rows]

    def put_room_key_envelope(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        target_user_id: uuid.UUID,
        envelope_b64: str,
    ) -> dict:
        self._require_member(db, room_id, actor)
        if not self._repo.is_active_member(db, room_id, target_user_id):
            raise HTTPException(status_code=400, detail="Not a room member")
        env = envelope_b64.strip()
        if len(env) < 16 or len(env) > 8192:
            raise HTTPException(status_code=400, detail="Invalid envelope")
        self._repo.upsert_room_envelope(db, room_id, target_user_id, env)
        db.commit()
        return {"ok": True}

    def get_my_room_key_envelope(
        self, db: Session, actor: User, room_id: uuid.UUID
    ) -> dict:
        self._require_member(db, room_id, actor)
        row = self._repo.get_room_envelope(db, room_id, actor.id)
        if row is None:
            raise HTTPException(status_code=404, detail="Envelope not found")
        return {"room_id": str(room_id), "envelope_b64": row.envelope_b64}

    def list_contacts(
        self,
        db: Session,
        actor: User,
        online_ids: list[uuid.UUID],
        lan_ips: dict[str, str] | None = None,
    ) -> list[dict]:
        directory = self.list_directory(db, actor)
        rooms = self.list_rooms(db, actor)
        direct_by_peer: dict[str, dict] = {}
        for room in rooms:
            if room["room_type"] != "direct":
                continue
            members = self.list_room_members(db, actor, uuid.UUID(room["id"]))
            peer = next((m for m in members if m["user_id"] != str(actor.id)), None)
            if peer:
                direct_by_peer[peer["user_id"]] = room
        online_set = {str(x) for x in online_ids}
        lans = lan_ips or {}
        out: list[dict] = []
        for u in directory:
            uid = u["id"]
            room = direct_by_peer.get(uid)
            online = uid in online_set
            out.append(
                {
                    **u,
                    "online": online,
                    "lan_ip": lans.get(uid) if online else None,
                    "direct_room_id": room["id"] if room else None,
                    "unread_count": room["unread_count"] if room else 0,
                    "last_activity_at": room["updated_at"] if room else None,
                    "last_message_preview": room["last_message_preview"] if room else None,
                    "last_message_at": room["last_message_at"] if room else None,
                    "last_message_mine": room["last_message_mine"] if room else False,
                }
            )
        out.sort(key=_contact_recency_key)
        return out

    def search(self, db: Session, actor: User, q: str, limit: int) -> list[dict]:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        rows = self._repo.search_messages(db, actor.id, q.strip(), min(limit, 50))
        return [self._msg_dict(m) for m in rows]

    def list_room_transfers(self, db: Session, actor: User, room_id: uuid.UUID) -> list[dict]:
        self._require_member(db, room_id, actor)
        rows = self._repo.list_transfers_for_room(
            db, room_id, client_visible_only=True, viewer_id=actor.id
        )
        out: list[dict] = []
        for t in rows:
            d = self._transfer_dict(db, t)
            if str(t.sender_user_id) == str(actor.id):
                out.append(d)
                continue
            for r in d["recipients"]:
                if r["user_id"] == str(actor.id):
                    out.append(d)
                    break
        return out

    def get_transfer(self, db: Session, actor: User, transfer_id: uuid.UUID) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        self._require_member(db, transfer.room_id, actor)
        d = self._transfer_dict(db, transfer)
        if str(transfer.sender_user_id) != str(actor.id):
            visible = any(r["user_id"] == str(actor.id) for r in d["recipients"])
            if not visible and actor.role not in (
                UserRole.SUPER_ADMIN,
                UserRole.EMPLOYEE_ADMIN,
            ):
                raise HTTPException(status_code=403, detail="Forbidden")
        return d

    def create_file_transfer(
        self,
        db: Session,
        actor: User,
        room_id: uuid.UUID,
        file_name: str,
        file_size_bytes: int,
        mime_type: str | None,
        recipient_ids: list[uuid.UUID] | None,
        ip: str | None,
        caption: str | None = None,
        is_folder: bool = False,
        items: list[dict] | None = None,
    ) -> dict:
        if not actor.is_active:
            raise HTTPException(status_code=403, detail="Forbidden")
        self._require_member(db, room_id, actor)
        max_size = self._settings.chat_max_file_size_bytes
        if file_size_bytes < 0 or file_size_bytes > max_size:
            raise HTTPException(status_code=400, detail="File size not allowed")
        safe_name = self._sanitize_filename(file_name)
        manifest = self._normalize_manifest(items, safe_name, file_size_bytes, is_folder)
        members = self._repo.list_member_user_ids(db, room_id)
        targets = [uid for uid in members if uid != actor.id]
        if recipient_ids:
            targets = [uid for uid in recipient_ids if uid in targets]
        if not targets:
            raise HTTPException(status_code=400, detail="No recipients")
        clean_caption = caption.strip() if caption else None
        transfer = ChatFileTransfer(
            room_id=room_id,
            sender_user_id=actor.id,
            file_name=safe_name,
            file_size_bytes=file_size_bytes,
            mime_type=mime_type,
            status=FileTransferStatus.PENDING,
            expires_at=None,
            caption=clean_caption or None,
            item_count=len(manifest) if manifest else 1,
            is_folder=is_folder,
            manifest_json=json.dumps(manifest, ensure_ascii=False) if manifest else None,
        )
        self._repo.add_transfer(db, transfer)
        for rid in targets:
            self._repo.add_transfer_recipient(
                db,
                ChatFileTransferRecipient(
                    transfer_id=transfer.id,
                    recipient_user_id=rid,
                    status=FileTransferStatus.PENDING,
                ),
            )
        self._audit(
            db,
            actor,
            room_id,
            "file_transfer_requested",
            f"{safe_name}:{file_size_bytes}",
            ip,
        )
        db.commit()
        return self._transfer_dict(db, transfer)

    def _transfer_dict(self, db: Session, t: ChatFileTransfer) -> dict:
        recips = db.scalars(
            select(ChatFileTransferRecipient).where(
                ChatFileTransferRecipient.transfer_id == t.id
            )
        ).all()
        return {
            "id": str(t.id),
            "room_id": str(t.room_id),
            "sender_user_id": str(t.sender_user_id),
            "file_name": t.file_name,
            "file_size_bytes": t.file_size_bytes,
            "mime_type": t.mime_type,
            "status": t.status.value,
            "expires_at": t.expires_at.isoformat() if t.expires_at else None,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "caption": t.caption,
            "item_count": t.item_count or 1,
            "is_folder": bool(t.is_folder),
            "items": self._manifest_from_json(t.manifest_json),
            "recipients": [
                {
                    "user_id": str(r.recipient_user_id),
                    "status": r.status.value,
                    "failure_reason": r.failure_reason,
                    "delivered_at": r.delivered_at.isoformat() if r.delivered_at else None,
                    "bytes_done": r.bytes_done or 0,
                }
                for r in recips
            ],
        }

    def respond_transfer(
        self,
        db: Session,
        actor: User,
        transfer_id: uuid.UUID,
        accept: bool,
        ip: str | None,
    ) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        recip = self._repo.get_transfer_recipient(db, transfer_id, actor.id)
        if recip is None:
            raise HTTPException(status_code=403, detail="Forbidden")
        if recip.status != FileTransferStatus.PENDING:
            raise HTTPException(status_code=400, detail="Already responded")
        recip.status = FileTransferStatus.ACCEPTED if accept else FileTransferStatus.REJECTED
        if accept:
            transfer.status = FileTransferStatus.ACCEPTED
            transfer.started_at = datetime.now(timezone.utc)
        self._audit(
            db,
            actor,
            transfer.room_id,
            "file_transfer_accepted" if accept else "file_transfer_rejected",
            str(transfer_id),
            ip,
        )
        db.commit()
        return self._transfer_dict(db, transfer)

    def complete_transfer(
        self,
        db: Session,
        actor: User,
        transfer_id: uuid.UUID,
        recipient_user_id: uuid.UUID | None,
        success: bool,
        reason: str | None,
        transport_mode: str | None,
        ip: str | None,
    ) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        if actor.id != transfer.sender_user_id:
            raise HTTPException(status_code=403, detail="Forbidden")
        now = datetime.now(timezone.utc)
        if recipient_user_id:
            recip = self._repo.get_transfer_recipient(db, transfer_id, recipient_user_id)
            if recip is None:
                raise HTTPException(status_code=404, detail="Recipient not found")
            if recip.status in (FileTransferStatus.COMPLETED, FileTransferStatus.FAILED):
                return self._transfer_dict(db, transfer)
            recip.status = (
                FileTransferStatus.COMPLETED if success else FileTransferStatus.FAILED
            )
            recip.completed_at = now
            if reason:
                recip.failure_reason = reason[:512]
            self._sync_transfer_status_from_recipients(db, transfer, now)
        else:
            transfer.status = (
                FileTransferStatus.COMPLETED if success else FileTransferStatus.FAILED
            )
            transfer.completed_at = now
            transfer.failure_reason = reason
        if transport_mode:
            transfer.transport_mode = transport_mode[:32]
        self._audit(
            db,
            actor,
            transfer.room_id,
            "file_transfer_completed" if success else "file_transfer_failed",
            str(transfer_id),
            ip,
        )
        db.commit()
        return self._transfer_dict(db, transfer)

    def cancel_transfer(
        self, db: Session, actor: User, transfer_id: uuid.UUID, ip: str | None
    ) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        self._require_member(db, transfer.room_id, actor)
        is_sender = actor.id == transfer.sender_user_id
        recip = self._repo.get_transfer_recipient(db, transfer_id, actor.id)
        if not is_sender and recip is None:
            raise HTTPException(status_code=403, detail="Forbidden")
        if transfer.status in (
            FileTransferStatus.COMPLETED,
            FileTransferStatus.CANCELLED,
            FileTransferStatus.EXPIRED,
        ):
            return self._transfer_dict(db, transfer)
        now = datetime.now(timezone.utc)
        recips = list(
            db.scalars(
                select(ChatFileTransferRecipient).where(
                    ChatFileTransferRecipient.transfer_id == transfer_id
                )
            ).all()
        )
        cancellable = (
            FileTransferStatus.PENDING,
            FileTransferStatus.ACCEPTED,
            FileTransferStatus.IN_PROGRESS,
            FileTransferStatus.PAUSED,
        )
        if is_sender:
            transfer.status = FileTransferStatus.CANCELLED
            transfer.completed_at = now
            for r in recips:
                if r.status in cancellable:
                    r.status = FileTransferStatus.CANCELLED
        else:
            if recip is None or recip.status in (
                FileTransferStatus.COMPLETED,
                FileTransferStatus.FAILED,
                FileTransferStatus.REJECTED,
                FileTransferStatus.CANCELLED,
            ):
                return self._transfer_dict(db, transfer)
            recip.status = FileTransferStatus.CANCELLED
            recip.completed_at = now
            if all(
                r.status
                in (
                    FileTransferStatus.CANCELLED,
                    FileTransferStatus.REJECTED,
                    FileTransferStatus.FAILED,
                    FileTransferStatus.COMPLETED,
                )
                for r in recips
            ) or len(recips) == 1:
                transfer.status = FileTransferStatus.CANCELLED
                transfer.completed_at = now
        self._audit(db, actor, transfer.room_id, "file_transfer_cancelled", str(transfer_id), ip)
        db.commit()
        return self._transfer_dict(db, transfer)

    def recipient_complete(
        self,
        db: Session,
        actor: User,
        transfer_id: uuid.UUID,
        success: bool,
        reason: str | None,
        ip: str | None,
    ) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        if actor.id == transfer.sender_user_id:
            raise HTTPException(status_code=400, detail="Use sender complete endpoint")
        recip = self._repo.get_transfer_recipient(db, transfer_id, actor.id)
        if recip is None:
            raise HTTPException(status_code=403, detail="Forbidden")
        if recip.status in (
            FileTransferStatus.COMPLETED,
            FileTransferStatus.FAILED,
            FileTransferStatus.REJECTED,
            FileTransferStatus.CANCELLED,
        ):
            return self._transfer_dict(db, transfer)
        now = datetime.now(timezone.utc)
        recip.status = FileTransferStatus.COMPLETED if success else FileTransferStatus.FAILED
        recip.completed_at = now
        if success:
            recip.bytes_done = transfer.file_size_bytes
        if reason:
            recip.failure_reason = reason[:512]
        self._sync_transfer_status_from_recipients(db, transfer, now)
        self._audit(
            db,
            actor,
            transfer.room_id,
            "file_transfer_recipient_completed" if success else "file_transfer_recipient_failed",
            str(transfer_id),
            ip,
        )
        db.commit()
        return self._transfer_dict(db, transfer)

    def _sync_transfer_status_from_recipients(
        self, db: Session, transfer: ChatFileTransfer, now: datetime
    ) -> None:
        recips = list(
            db.scalars(
                select(ChatFileTransferRecipient).where(
                    ChatFileTransferRecipient.transfer_id == transfer.id
                )
            ).all()
        )
        if not recips:
            return
        if any(r.status == FileTransferStatus.FAILED for r in recips):
            transfer.status = FileTransferStatus.FAILED
            transfer.completed_at = now
            return
        if all(r.status == FileTransferStatus.COMPLETED for r in recips):
            transfer.status = FileTransferStatus.COMPLETED
            transfer.completed_at = now

    def _transfer_for_participant(
        self, db: Session, actor: User, transfer_id: uuid.UUID
    ) -> tuple[ChatFileTransfer, bool, ChatFileTransferRecipient | None]:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        self._require_member(db, transfer.room_id, actor)
        is_sender = actor.id == transfer.sender_user_id
        recip = None if is_sender else self._repo.get_transfer_recipient(db, transfer_id, actor.id)
        if not is_sender and recip is None:
            raise HTTPException(status_code=403, detail="Forbidden")
        return transfer, is_sender, recip

    def _participant_recipients(
        self,
        db: Session,
        transfer: ChatFileTransfer,
        is_sender: bool,
        recip: ChatFileTransferRecipient | None,
    ) -> list[ChatFileTransferRecipient]:
        if not is_sender:
            return [recip] if recip is not None else []
        return list(
            db.scalars(
                select(ChatFileTransferRecipient).where(
                    ChatFileTransferRecipient.transfer_id == transfer.id
                )
            ).all()
        )

    def pause_transfer(
        self,
        db: Session,
        actor: User,
        transfer_id: uuid.UUID,
        bytes_done: int,
        ip: str | None,
    ) -> dict:
        transfer, is_sender, recip = self._transfer_for_participant(db, actor, transfer_id)
        changed = False
        for r in self._participant_recipients(db, transfer, is_sender, recip):
            if r.status not in _ACTIVE_TRANSFER_STATUSES:
                continue
            r.status = FileTransferStatus.PAUSED
            if bytes_done > (r.bytes_done or 0):
                r.bytes_done = min(bytes_done, transfer.file_size_bytes)
            changed = True
        if not changed:
            return self._transfer_dict(db, transfer)
        transfer.status = FileTransferStatus.PAUSED
        self._audit(db, actor, transfer.room_id, "file_transfer_paused", str(transfer_id), ip)
        db.commit()
        return self._transfer_dict(db, transfer)

    def resume_transfer(
        self, db: Session, actor: User, transfer_id: uuid.UUID, ip: str | None
    ) -> dict:
        transfer, is_sender, recip = self._transfer_for_participant(db, actor, transfer_id)
        changed = False
        for r in self._participant_recipients(db, transfer, is_sender, recip):
            if r.status != FileTransferStatus.PAUSED:
                continue
            r.status = FileTransferStatus.ACCEPTED
            changed = True
        if not changed:
            return self._transfer_dict(db, transfer)
        transfer.status = FileTransferStatus.ACCEPTED
        self._audit(db, actor, transfer.room_id, "file_transfer_resumed", str(transfer_id), ip)
        db.commit()
        return self._transfer_dict(db, transfer)

    def mark_transfer_delivered(
        self, db: Session, actor: User, transfer_id: uuid.UUID
    ) -> tuple[dict, bool]:
        transfer, is_sender, recip = self._transfer_for_participant(db, actor, transfer_id)
        if is_sender or recip is None or recip.delivered_at is not None:
            return self._transfer_dict(db, transfer), False
        recip.delivered_at = datetime.now(timezone.utc)
        db.commit()
        return self._transfer_dict(db, transfer), True

    def mark_transfer_in_progress(
        self, db: Session, actor: User, transfer_id: uuid.UUID, recipient_user_id: uuid.UUID
    ) -> dict:
        transfer = self._repo.get_transfer(db, transfer_id)
        if transfer is None:
            raise HTTPException(status_code=404, detail="Not found")
        if actor.id not in (transfer.sender_user_id, recipient_user_id):
            raise HTTPException(status_code=403, detail="Forbidden")
        recip = self._repo.get_transfer_recipient(db, transfer_id, recipient_user_id)
        if recip and recip.status == FileTransferStatus.ACCEPTED:
            recip.status = FileTransferStatus.IN_PROGRESS
        if transfer.status == FileTransferStatus.ACCEPTED:
            transfer.status = FileTransferStatus.IN_PROGRESS
        db.commit()
        return self._transfer_dict(db, transfer)

    def admin_list_transfers(self, db: Session, actor: User, ip: str | None) -> list[dict]:
        if actor.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")
        self._audit(db, actor, None, "admin_file_transfers_list", None, ip)
        db.commit()
        return [self._transfer_dict(db, t) for t in self._repo.list_transfers_admin(db)]

    def admin_list_rooms(self, db: Session, actor: User, ip: str | None) -> list[dict]:
        if actor.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")
        self._audit(db, actor, None, "admin_chat_list_rooms", None, ip)
        db.commit()
        return [self._admin_room_dict(db, r) for r in self._repo.list_all_rooms_admin(db)]

    def admin_list_messages(
        self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None
    ) -> list[dict]:
        if actor.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")
        self._audit(db, actor, room_id, "admin_chat_view_messages", None, ip)
        db.commit()
        rows = self._repo.list_messages_admin(db, room_id, limit=300)
        out: list[dict] = []
        for m in rows:
            sender = self._users.get_user_by_id(db, m.sender_user_id)
            out.append(self._msg_dict(m, sender))
        return out

    def admin_list_room_transfers(
        self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None
    ) -> list[dict]:
        if actor.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")
        self._audit(db, actor, room_id, "admin_chat_view_transfers", None, ip)
        db.commit()
        transfers = self._repo.list_transfers_for_room(db, room_id, limit=100)
        out: list[dict] = []
        for t in transfers:
            d = self._transfer_dict(db, t)
            sender = self._users.get_user_by_id(db, t.sender_user_id)
            if sender:
                d["sender_display_name"] = sender.display_name
                d["sender_login_id"] = sender.login_id
            d["created_at"] = t.created_at.isoformat() if t.created_at else None
            recip_labels = []
            for r in d["recipients"]:
                u = self._users.get_user_by_id(db, uuid.UUID(r["user_id"]))
                if u:
                    r["display_name"] = u.display_name
                    r["login_id"] = u.login_id
                    recip_labels.append(u.display_name)
            d["recipient_summary"] = ", ".join(recip_labels) if recip_labels else "—"
            out.append(d)
        return out

    def _require_chat_admin(self, actor: User) -> None:
        if actor.role not in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")

    def admin_chat_browse(self, db: Session, actor: User, ip: str | None) -> dict:
        self._require_chat_admin(actor)
        rows = db.execute(
            select(EmployeeProfile, User)
            .join(User, User.id == EmployeeProfile.user_id)
            .where(User.is_active.is_(True))
            .order_by(EmployeeProfile.display_order.asc(), User.display_name.asc())
        ).all()
        employees = [
            {
                "user_id": str(user.id),
                "login_id": user.login_id,
                "display_name": user.display_name,
                "display_order": profile.display_order,
            }
            for profile, user in rows
        ]
        employee_ids = {uuid.UUID(e["user_id"]) for e in employees}
        conversations: list[dict] = []
        groups: list[dict] = []
        for room in self._repo.list_all_rooms_admin(db, limit=5000):
            if room.room_type == ChatRoomType.GROUP:
                member_ids = self._repo.list_member_user_ids(db, room.id)
                names = []
                for uid in member_ids:
                    member = self._users.get_user_by_id(db, uid)
                    if member:
                        names.append(member.display_name)
                last_msg = self._repo.get_last_message(db, room.id)
                creator = (
                    self._users.get_user_by_id(db, room.created_by_user_id)
                    if room.created_by_user_id
                    else None
                )
                groups.append(
                    {
                        "room_id": str(room.id),
                        "name": room.name or "Group",
                        "creator_login_id": creator.login_id if creator else "",
                        "member_count": len(member_ids),
                        "member_names": ", ".join(names),
                        "message_count": self._repo.count_messages(db, room.id),
                        "file_transfer_count": self._repo.count_transfers_for_room(db, room.id),
                        "last_message_at": last_msg.sent_at.isoformat()
                        if last_msg and last_msg.sent_at
                        else None,
                        "updated_at": room.updated_at.isoformat() if room.updated_at else None,
                    }
                )
                continue
            if room.room_type != ChatRoomType.DIRECT:
                continue
            member_ids = self._repo.list_member_user_ids(db, room.id)
            if len(member_ids) != 2:
                continue
            msg_count = self._repo.count_messages(db, room.id)
            if msg_count == 0:
                continue
            a_id, b_id = member_ids[0], member_ids[1]
            if a_id not in employee_ids and b_id not in employee_ids:
                continue
            ua = self._users.get_user_by_id(db, a_id)
            ub = self._users.get_user_by_id(db, b_id)
            last_msg = self._repo.get_last_message(db, room.id)
            conversations.append(
                {
                    "room_id": str(room.id),
                    "user_id_a": str(a_id),
                    "user_id_b": str(b_id),
                    "user_a_display_name": ua.display_name if ua else "—",
                    "user_a_login_id": ua.login_id if ua else "—",
                    "user_b_display_name": ub.display_name if ub else "—",
                    "user_b_login_id": ub.login_id if ub else "—",
                    "message_count": msg_count,
                    "file_transfer_count": self._repo.count_transfers_for_room(db, room.id),
                    "last_message_at": last_msg.sent_at.isoformat()
                    if last_msg and last_msg.sent_at
                    else None,
                }
            )

        def peer_sort_key(peer_id: uuid.UUID) -> tuple:
            return (order_by_id.get(peer_id, 10**9), str(peer_id))

        conversations.sort(
            key=lambda c: (
                c["last_message_at"] or "",
            ),
            reverse=True,
        )
        groups.sort(key=lambda g: g["updated_at"] or "", reverse=True)
        return {"employees": employees, "conversations": conversations, "groups": groups}

    def admin_delete_group(
        self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None
    ) -> dict:
        self._require_chat_admin(actor)
        room = self._repo.get_room(db, room_id)
        if room is None or room.room_type != ChatRoomType.GROUP:
            raise HTTPException(status_code=404, detail="Group not found")
        member_ids = self._repo.list_member_user_ids(db, room_id)
        room_name = (room.name or "").strip()
        db.expunge(room)
        self._repo.delete_room(db, room_id)
        detail = f"{room_name} {room_id}" if room_name else str(room_id)
        self._audit(db, actor, None, "admin_group_deleted", detail[:512], ip)
        db.commit()
        for uid in member_ids:
            schedule_user_event(uid, {"type": "group_deleted", "room_id": str(room_id)})
        return {"ok": True, "room_id": str(room_id)}

    def admin_purge_room_history(
        self, db: Session, actor: User, room_id: uuid.UUID, ip: str | None
    ) -> dict:
        self._require_chat_admin(actor)
        room = self._repo.get_room(db, room_id)
        if room is None:
            raise HTTPException(status_code=404, detail="Room not found")
        msg_count, transfer_count = self._repo.purge_room_history(db, room_id)
        self._audit(
            db,
            actor,
            room_id,
            "admin_chat_purge_room",
            f"messages={msg_count},transfers={transfer_count}",
            ip,
        )
        db.commit()
        return {
            "room_id": str(room_id),
            "messages_deleted": msg_count,
            "file_transfers_deleted": transfer_count,
        }

    def admin_purge_all_history(self, db: Session, actor: User, ip: str | None) -> dict:
        if actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Forbidden")
        msg_count, transfer_count = self._repo.purge_all_chat_history(db)
        self._audit(
            db,
            actor,
            None,
            "admin_chat_purge_all",
            f"messages={msg_count},transfers={transfer_count}",
            ip,
        )
        db.commit()
        return {
            "messages_deleted": msg_count,
            "file_transfers_deleted": transfer_count,
        }

    def verify_no_server_file_storage(self) -> dict:
        upload_dir = self._settings.chat_upload_dir
        exists = bool(upload_dir and os.path.isdir(upload_dir))
        files = 0
        if exists:
            files = sum(1 for _ in os.scandir(upload_dir))
        return {"upload_dir_configured": bool(upload_dir), "upload_dir_exists": exists, "file_count": files}


def _utc_sent_at(sent_at: datetime | None) -> datetime | None:
    if sent_at is None:
        return None
    if sent_at.tzinfo is None:
        return sent_at.replace(tzinfo=timezone.utc)
    return sent_at.astimezone(timezone.utc)
