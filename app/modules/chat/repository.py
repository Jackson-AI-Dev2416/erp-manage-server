import uuid
from datetime import datetime

from sqlalchemy import Select, and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.chat import (
    ChatAuditEvent,
    ChatFileTransfer,
    ChatFileTransferRecipient,
    ChatFileTransferUserHide,
    ChatMessage,
    ChatMessageUserHide,
    ChatMessageDelivery,
    ChatMessageReadState,
    ChatRoom,
    ChatRoomKeyEnvelope,
    ChatRoomMember,
    ChatRoomType,
    FileTransferStatus,
    UserChatPublicKey,
)


class ChatRepository:
    def get_room(self, db: Session, room_id: uuid.UUID) -> ChatRoom | None:
        return db.get(ChatRoom, room_id)

    def delete_room(self, db: Session, room_id: uuid.UUID) -> None:
        transfer_ids = list(
            db.scalars(select(ChatFileTransfer.id).where(ChatFileTransfer.room_id == room_id)).all()
        )
        if transfer_ids:
            db.execute(
                delete(ChatFileTransferRecipient).where(
                    ChatFileTransferRecipient.transfer_id.in_(transfer_ids)
                )
            )
        db.execute(delete(ChatFileTransfer).where(ChatFileTransfer.room_id == room_id))
        message_ids = list(
            db.scalars(select(ChatMessage.id).where(ChatMessage.room_id == room_id)).all()
        )
        if message_ids:
            db.execute(
                delete(ChatMessageReadState).where(ChatMessageReadState.message_id.in_(message_ids))
            )
            db.execute(
                delete(ChatMessageDelivery).where(ChatMessageDelivery.message_id.in_(message_ids))
            )
        db.execute(delete(ChatMessage).where(ChatMessage.room_id == room_id))
        db.execute(delete(ChatRoomKeyEnvelope).where(ChatRoomKeyEnvelope.room_id == room_id))
        db.execute(delete(ChatRoomMember).where(ChatRoomMember.room_id == room_id))
        db.execute(delete(ChatRoom).where(ChatRoom.id == room_id))

    def is_active_member(self, db: Session, room_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        stmt = select(ChatRoomMember).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.user_id == user_id,
            ChatRoomMember.left_at.is_(None),
        )
        return db.scalars(stmt).first() is not None

    def list_member_user_ids(self, db: Session, room_id: uuid.UUID) -> list[uuid.UUID]:
        stmt = select(ChatRoomMember.user_id).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.left_at.is_(None),
        )
        return list(db.scalars(stmt).all())

    def mark_members_left(self, db: Session, room_id: uuid.UUID, left_at: datetime) -> None:
        members = db.scalars(
            select(ChatRoomMember).where(
                ChatRoomMember.room_id == room_id,
                ChatRoomMember.left_at.is_(None),
            )
        ).all()
        for member in members:
            member.left_at = left_at

    def find_direct_room(
        self, db: Session, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> ChatRoom | None:
        stmt = (
            select(ChatRoom)
            .join(ChatRoomMember, ChatRoomMember.room_id == ChatRoom.id)
            .where(ChatRoom.room_type == ChatRoomType.DIRECT)
            .where(ChatRoomMember.user_id.in_([user_a, user_b]))
            .where(ChatRoomMember.left_at.is_(None))
            .group_by(ChatRoom.id)
            .having(func.count(ChatRoomMember.id) == 2)
        )
        return db.scalars(stmt).first()

    def add_room(self, db: Session, room: ChatRoom) -> ChatRoom:
        db.add(room)
        db.flush()
        return room

    def add_member(self, db: Session, member: ChatRoomMember) -> ChatRoomMember:
        db.add(member)
        db.flush()
        return member

    def list_rooms_for_user(self, db: Session, user_id: uuid.UUID) -> list[ChatRoom]:
        stmt = (
            select(ChatRoom)
            .join(ChatRoomMember, ChatRoomMember.room_id == ChatRoom.id)
            .where(ChatRoomMember.user_id == user_id, ChatRoomMember.left_at.is_(None))
            .order_by(ChatRoom.updated_at.desc())
        )
        return list(db.scalars(stmt).all())

    def add_message(self, db: Session, msg: ChatMessage) -> ChatMessage:
        db.add(msg)
        db.flush()
        return msg

    def get_message(self, db: Session, message_id: uuid.UUID) -> ChatMessage | None:
        return db.get(ChatMessage, message_id)

    def get_message_by_client_id(
        self, db: Session, room_id: uuid.UUID, client_message_id: str
    ) -> ChatMessage | None:
        stmt = select(ChatMessage).where(
            ChatMessage.room_id == room_id,
            ChatMessage.client_message_id == client_message_id,
        )
        return db.scalars(stmt).first()

    @staticmethod
    def _client_visible_clauses(room: ChatRoom | None) -> list:
        clauses = [ChatMessage.hidden_from_clients_at.is_(None)]
        if room and room.client_history_cleared_at is not None:
            clauses.append(ChatMessage.sent_at > room.client_history_cleared_at)
        return clauses

    def get_active_member_row(
        self, db: Session, room_id: uuid.UUID, user_id: uuid.UUID
    ) -> ChatRoomMember | None:
        return db.scalars(
            select(ChatRoomMember).where(
                ChatRoomMember.room_id == room_id,
                ChatRoomMember.user_id == user_id,
                ChatRoomMember.left_at.is_(None),
            )
        ).first()

    def message_visibility_clauses(
        self, db: Session, room: ChatRoom | None, viewer_id: uuid.UUID | None
    ) -> list:
        clauses = self._client_visible_clauses(room)
        if viewer_id is None or room is None:
            return clauses
        member = self.get_active_member_row(db, room.id, viewer_id)
        if member is not None and member.history_cleared_at is not None:
            clauses.append(ChatMessage.sent_at > member.history_cleared_at)
        hidden = select(ChatMessageUserHide.message_id).where(
            ChatMessageUserHide.user_id == viewer_id
        )
        clauses.append(ChatMessage.id.not_in(hidden))
        return clauses

    def apply_transfer_visibility(self, stmt, db: Session, room: ChatRoom | None, viewer_id: uuid.UUID | None):
        stmt = stmt.where(ChatFileTransfer.hidden_from_clients_at.is_(None))
        if room is not None and room.client_history_cleared_at is not None:
            stmt = stmt.where(ChatFileTransfer.created_at > room.client_history_cleared_at)
        if viewer_id is None or room is None:
            return stmt
        member = self.get_active_member_row(db, room.id, viewer_id)
        if member is not None and member.history_cleared_at is not None:
            stmt = stmt.where(ChatFileTransfer.created_at > member.history_cleared_at)
        hidden = select(ChatFileTransferUserHide.transfer_id).where(
            ChatFileTransferUserHide.user_id == viewer_id
        )
        return stmt.where(ChatFileTransfer.id.not_in(hidden))

    def list_messages(
        self,
        db: Session,
        room_id: uuid.UUID,
        after_id: uuid.UUID | None,
        limit: int,
        client_visible_only: bool = False,
        viewer_id: uuid.UUID | None = None,
    ) -> list[ChatMessage]:
        room = db.get(ChatRoom, room_id) if client_visible_only else None
        stmt: Select[tuple[ChatMessage]] = select(ChatMessage).where(
            ChatMessage.room_id == room_id
        )
        if client_visible_only:
            for clause in self.message_visibility_clauses(db, room, viewer_id):
                stmt = stmt.where(clause)
        if after_id:
            pivot = db.get(ChatMessage, after_id)
            if pivot:
                stmt = stmt.where(ChatMessage.sent_at > pivot.sent_at)
        stmt = stmt.order_by(ChatMessage.sent_at.asc()).limit(limit)
        return list(db.scalars(stmt).all())

    def list_messages_before(
        self,
        db: Session,
        room_id: uuid.UUID,
        before_id: uuid.UUID | None,
        limit: int,
        client_visible_only: bool = False,
        viewer_id: uuid.UUID | None = None,
    ) -> list[ChatMessage]:
        room = db.get(ChatRoom, room_id) if client_visible_only else None
        stmt = select(ChatMessage).where(ChatMessage.room_id == room_id)
        if client_visible_only:
            for clause in self.message_visibility_clauses(db, room, viewer_id):
                stmt = stmt.where(clause)
        if before_id:
            pivot = db.get(ChatMessage, before_id)
            if pivot:
                stmt = stmt.where(ChatMessage.sent_at < pivot.sent_at)
        stmt = stmt.order_by(ChatMessage.sent_at.desc()).limit(limit)
        rows = list(db.scalars(stmt).all())
        rows.reverse()
        return rows

    def mark_read(self, db: Session, message_id: uuid.UUID, user_id: uuid.UUID) -> None:
        pivot = db.get(ChatMessage, message_id)
        if pivot is None:
            return
        room = db.get(ChatRoom, pivot.room_id)
        stmt = select(ChatMessage.id).where(
            ChatMessage.room_id == pivot.room_id,
            ChatMessage.sender_user_id != user_id,
            ChatMessage.sent_at <= pivot.sent_at,
        )
        for clause in self.message_visibility_clauses(db, room, user_id):
            stmt = stmt.where(clause)
        for mid in db.scalars(stmt):
            existing = db.scalars(
                select(ChatMessageReadState).where(
                    ChatMessageReadState.message_id == mid,
                    ChatMessageReadState.user_id == user_id,
                )
            ).first()
            if existing:
                continue
            db.add(ChatMessageReadState(message_id=mid, user_id=user_id))

    def peer_read_watermark(
        self, db: Session, room_id: uuid.UUID, peer_user_ids: list[uuid.UUID]
    ):
        if not peer_user_ids:
            return None
        stmt = (
            select(func.max(ChatMessage.sent_at))
            .select_from(ChatMessage)
            .join(
                ChatMessageReadState,
                ChatMessageReadState.message_id == ChatMessage.id,
            )
            .where(
                ChatMessage.room_id == room_id,
                ChatMessageReadState.user_id.in_(peer_user_ids),
            )
        )
        return db.scalar(stmt)

    def unread_count(self, db: Session, room_id: uuid.UUID, user_id: uuid.UUID) -> int:
        room = db.get(ChatRoom, room_id)
        read_subq = select(ChatMessageReadState.message_id).where(
            ChatMessageReadState.user_id == user_id
        )
        stmt = (
            select(func.count())
            .select_from(ChatMessage)
            .where(
                ChatMessage.room_id == room_id,
                ChatMessage.sender_user_id != user_id,
                ChatMessage.id.not_in(read_subq),
                *self.message_visibility_clauses(db, room, user_id),
            )
        )
        transfer_stmt = (
            select(func.count())
            .select_from(ChatFileTransferRecipient)
            .join(ChatFileTransfer, ChatFileTransfer.id == ChatFileTransferRecipient.transfer_id)
            .where(
                ChatFileTransfer.room_id == room_id,
                ChatFileTransferRecipient.recipient_user_id == user_id,
                ChatFileTransferRecipient.delivered_at.is_(None),
            )
        )
        transfer_stmt = self.apply_transfer_visibility(transfer_stmt, db, room, user_id)
        return int(db.scalar(stmt) or 0) + int(db.scalar(transfer_stmt) or 0)

    def last_visible_activity(
        self, db: Session, room_id: uuid.UUID, viewer_id: uuid.UUID | None = None
    ) -> ChatMessage | ChatFileTransfer | None:
        """Newest message or file transfer still shown to this viewer."""
        room = db.get(ChatRoom, room_id)
        message = db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.room_id == room_id,
                *self.message_visibility_clauses(db, room, viewer_id),
            )
            .order_by(ChatMessage.sent_at.desc())
            .limit(1)
        ).first()
        transfer_stmt = select(ChatFileTransfer).where(ChatFileTransfer.room_id == room_id)
        transfer_stmt = self.apply_transfer_visibility(transfer_stmt, db, room, viewer_id)
        transfer = db.scalars(
            transfer_stmt.order_by(ChatFileTransfer.created_at.desc()).limit(1)
        ).first()
        if message is None:
            return transfer
        if transfer is None:
            return message
        return transfer if transfer.created_at > message.sent_at else message

    def search_messages(
        self, db: Session, user_id: uuid.UUID, q: str, limit: int
    ) -> list[ChatMessage]:
        like = f"%{q}%"
        member_rooms = select(ChatRoomMember.room_id).where(
            ChatRoomMember.user_id == user_id,
            ChatRoomMember.left_at.is_(None),
        )
        stmt = (
            select(ChatMessage)
            .join(
                ChatRoomMember,
                and_(
                    ChatRoomMember.room_id == ChatMessage.room_id,
                    ChatRoomMember.user_id == user_id,
                    ChatRoomMember.left_at.is_(None),
                ),
            )
            .join(ChatRoom, ChatRoom.id == ChatMessage.room_id)
            .where(ChatMessage.room_id.in_(member_rooms))
            .where(ChatMessage.body.ilike(like))
            .where(ChatMessage.hidden_from_clients_at.is_(None))
            .where(
                or_(
                    ChatRoom.client_history_cleared_at.is_(None),
                    ChatMessage.sent_at > ChatRoom.client_history_cleared_at,
                )
            )
            .where(
                or_(
                    ChatRoomMember.history_cleared_at.is_(None),
                    ChatMessage.sent_at > ChatRoomMember.history_cleared_at,
                )
            )
            .where(
                ChatMessage.id.not_in(
                    select(ChatMessageUserHide.message_id).where(
                        ChatMessageUserHide.user_id == user_id
                    )
                )
            )
            .order_by(ChatMessage.sent_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def add_audit(self, db: Session, ev: ChatAuditEvent) -> None:
        db.add(ev)

    def add_transfer(self, db: Session, row: ChatFileTransfer) -> ChatFileTransfer:
        db.add(row)
        db.flush()
        return row

    def add_transfer_recipient(
        self, db: Session, row: ChatFileTransferRecipient
    ) -> ChatFileTransferRecipient:
        db.add(row)
        db.flush()
        return row

    def get_transfer(self, db: Session, transfer_id: uuid.UUID) -> ChatFileTransfer | None:
        return db.get(ChatFileTransfer, transfer_id)

    def get_transfer_recipient(
        self, db: Session, transfer_id: uuid.UUID, user_id: uuid.UUID
    ) -> ChatFileTransferRecipient | None:
        return db.scalars(
            select(ChatFileTransferRecipient).where(
                ChatFileTransferRecipient.transfer_id == transfer_id,
                ChatFileTransferRecipient.recipient_user_id == user_id,
            )
        ).first()

    def list_all_rooms_admin(self, db: Session, limit: int = 200) -> list[ChatRoom]:
        return list(
            db.scalars(select(ChatRoom).order_by(ChatRoom.updated_at.desc()).limit(limit)).all()
        )

    def list_transfers_for_room(
        self,
        db: Session,
        room_id: uuid.UUID,
        limit: int = 50,
        client_visible_only: bool = False,
        viewer_id: uuid.UUID | None = None,
    ) -> list[ChatFileTransfer]:
        room = db.get(ChatRoom, room_id) if client_visible_only else None
        stmt = select(ChatFileTransfer).where(ChatFileTransfer.room_id == room_id)
        if client_visible_only:
            stmt = self.apply_transfer_visibility(stmt, db, room, viewer_id)
        stmt = stmt.order_by(ChatFileTransfer.created_at.desc()).limit(limit)
        return list(db.scalars(stmt).all())

    def list_transfers_admin(self, db: Session, limit: int = 200) -> list[ChatFileTransfer]:
        return list(
            db.scalars(
                select(ChatFileTransfer).order_by(ChatFileTransfer.created_at.desc()).limit(limit)
            ).all()
        )

    def list_messages_admin(
        self, db: Session, room_id: uuid.UUID, limit: int = 200
    ) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.room_id == room_id)
            .order_by(ChatMessage.sent_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_last_message(
        self, db: Session, room_id: uuid.UUID, client_visible_only: bool = False
    ) -> ChatMessage | None:
        room = db.get(ChatRoom, room_id) if client_visible_only else None
        stmt = select(ChatMessage).where(ChatMessage.room_id == room_id)
        if client_visible_only:
            for clause in self._client_visible_clauses(room):
                stmt = stmt.where(clause)
        stmt = stmt.order_by(ChatMessage.sent_at.desc()).limit(1)
        return db.scalars(stmt).first()

    def clear_history_for_member(
        self, db: Session, room_id: uuid.UUID, user_id: uuid.UUID, cleared_at
    ) -> ChatRoomMember | None:
        member = self.get_active_member_row(db, room_id, user_id)
        if member is None:
            return None
        member.history_cleared_at = cleared_at
        return member

    def clear_history_for_all_members(self, db: Session, room_id: uuid.UUID, cleared_at) -> int:
        members = db.scalars(
            select(ChatRoomMember).where(
                ChatRoomMember.room_id == room_id,
                ChatRoomMember.left_at.is_(None),
            )
        ).all()
        for member in members:
            member.history_cleared_at = cleared_at
        return len(members)

    def list_active_memberships_for_user(self, db: Session, user_id: uuid.UUID) -> list[ChatRoomMember]:
        return list(
            db.scalars(
                select(ChatRoomMember).where(
                    ChatRoomMember.user_id == user_id,
                    ChatRoomMember.left_at.is_(None),
                )
            ).all()
        )

    def list_hidden_from_clients_message_ids(
        self, db: Session, room_ids: list[uuid.UUID], limit: int = 2000
    ) -> list[uuid.UUID]:
        if not room_ids:
            return []
        stmt = (
            select(ChatMessage.id)
            .where(
                ChatMessage.room_id.in_(room_ids),
                ChatMessage.hidden_from_clients_at.is_not(None),
            )
            .order_by(ChatMessage.hidden_from_clients_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def list_hidden_from_clients_transfer_ids(
        self, db: Session, room_ids: list[uuid.UUID], limit: int = 2000
    ) -> list[uuid.UUID]:
        if not room_ids:
            return []
        stmt = (
            select(ChatFileTransfer.id)
            .where(
                ChatFileTransfer.room_id.in_(room_ids),
                ChatFileTransfer.hidden_from_clients_at.is_not(None),
            )
            .order_by(ChatFileTransfer.hidden_from_clients_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def hide_message_from_clients(self, db: Session, message: ChatMessage, hidden_at) -> None:
        message.hidden_from_clients_at = hidden_at

    def hide_message_for_user(
        self, db: Session, message_id: uuid.UUID, user_id: uuid.UUID, hidden_at
    ) -> None:
        existing = db.scalars(
            select(ChatMessageUserHide).where(
                ChatMessageUserHide.message_id == message_id,
                ChatMessageUserHide.user_id == user_id,
            )
        ).first()
        if existing is None:
            db.add(
                ChatMessageUserHide(
                    message_id=message_id, user_id=user_id, hidden_at=hidden_at
                )
            )

    def hide_transfer_from_clients(
        self, db: Session, transfer: ChatFileTransfer, hidden_at
    ) -> None:
        transfer.hidden_from_clients_at = hidden_at

    def hide_transfer_for_user(
        self, db: Session, transfer_id: uuid.UUID, user_id: uuid.UUID, hidden_at
    ) -> None:
        existing = db.scalars(
            select(ChatFileTransferUserHide).where(
                ChatFileTransferUserHide.transfer_id == transfer_id,
                ChatFileTransferUserHide.user_id == user_id,
            )
        ).first()
        if existing is None:
            db.add(
                ChatFileTransferUserHide(
                    transfer_id=transfer_id, user_id=user_id, hidden_at=hidden_at
                )
            )

    def count_messages(self, db: Session, room_id: uuid.UUID) -> int:
        stmt = select(func.count()).select_from(ChatMessage).where(ChatMessage.room_id == room_id)
        return int(db.scalar(stmt) or 0)

    def purge_room_history(self, db: Session, room_id: uuid.UUID) -> tuple[int, int]:
        msg_count = self.count_messages(db, room_id)
        transfer_count = self.count_transfers_for_room(db, room_id)
        db.execute(delete(ChatFileTransfer).where(ChatFileTransfer.room_id == room_id))
        db.execute(delete(ChatMessage).where(ChatMessage.room_id == room_id))
        room = db.get(ChatRoom, room_id)
        if room is not None:
            room.client_history_cleared_at = None
        db.flush()
        return msg_count, transfer_count

    def purge_all_chat_history(self, db: Session) -> tuple[int, int]:
        msg_count = int(db.scalar(select(func.count()).select_from(ChatMessage)) or 0)
        transfer_count = int(
            db.scalar(select(func.count()).select_from(ChatFileTransfer)) or 0
        )
        db.execute(delete(ChatFileTransfer))
        db.execute(delete(ChatMessage))
        db.execute(update(ChatRoom).values(client_history_cleared_at=None))
        db.flush()
        return msg_count, transfer_count

    def count_transfers_for_room(self, db: Session, room_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(ChatFileTransfer)
            .where(ChatFileTransfer.room_id == room_id)
        )
        return int(db.scalar(stmt) or 0)

    def upsert_public_key(self, db: Session, user_id: uuid.UUID, public_key_b64: str) -> None:
        row = db.get(UserChatPublicKey, user_id)
        if row:
            row.public_key_b64 = public_key_b64
        else:
            db.add(UserChatPublicKey(user_id=user_id, public_key_b64=public_key_b64))

    def get_public_key(self, db: Session, user_id: uuid.UUID) -> UserChatPublicKey | None:
        return db.get(UserChatPublicKey, user_id)

    def list_public_keys(self, db: Session, user_ids: list[uuid.UUID]) -> list[UserChatPublicKey]:
        if not user_ids:
            return []
        stmt = select(UserChatPublicKey).where(UserChatPublicKey.user_id.in_(user_ids))
        return list(db.scalars(stmt).all())

    def upsert_room_envelope(
        self,
        db: Session,
        room_id: uuid.UUID,
        user_id: uuid.UUID,
        envelope_b64: str,
    ) -> None:
        existing = db.scalars(
            select(ChatRoomKeyEnvelope).where(
                ChatRoomKeyEnvelope.room_id == room_id,
                ChatRoomKeyEnvelope.user_id == user_id,
            )
        ).first()
        if existing:
            existing.envelope_b64 = envelope_b64
        else:
            db.add(
                ChatRoomKeyEnvelope(
                    room_id=room_id,
                    user_id=user_id,
                    envelope_b64=envelope_b64,
                )
            )

    def get_room_envelope(
        self, db: Session, room_id: uuid.UUID, user_id: uuid.UUID
    ) -> ChatRoomKeyEnvelope | None:
        return db.scalars(
            select(ChatRoomKeyEnvelope).where(
                ChatRoomKeyEnvelope.room_id == room_id,
                ChatRoomKeyEnvelope.user_id == user_id,
            )
        ).first()

    def mark_delivered(self, db: Session, message_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        existing = db.scalars(
            select(ChatMessageDelivery).where(
                ChatMessageDelivery.message_id == message_id,
                ChatMessageDelivery.user_id == user_id,
            )
        ).first()
        if existing:
            return False
        db.add(ChatMessageDelivery(message_id=message_id, user_id=user_id))
        return True

    def list_delivered_user_ids(self, db: Session, message_id: uuid.UUID) -> list[uuid.UUID]:
        stmt = select(ChatMessageDelivery.user_id).where(
            ChatMessageDelivery.message_id == message_id
        )
        return list(db.scalars(stmt).all())

    def list_read_user_ids(self, db: Session, message_id: uuid.UUID) -> list[uuid.UUID]:
        stmt = select(ChatMessageReadState.user_id).where(
            ChatMessageReadState.message_id == message_id
        )
        return list(db.scalars(stmt).all())
