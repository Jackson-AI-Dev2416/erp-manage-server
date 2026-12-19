import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ChatDirectoryUser(BaseModel):
    id: str
    login_id: str
    display_name: str


class ChatRoomListItem(BaseModel):
    id: str
    room_type: str
    name: str | None = None
    unread_count: int
    updated_at: datetime
    last_message_preview: str | None = None
    last_message_at: datetime | None = None
    last_message_mine: bool = False
    created_by_user_id: str | None = None


class DirectRoomCreate(BaseModel):
    other_user_id: uuid.UUID


class GroupRoomCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    member_ids: list[uuid.UUID] = Field(default_factory=list)


class GroupRoomRename(BaseModel):
    name: str = Field(min_length=1, max_length=256)


class RoomMemberChange(BaseModel):
    user_id: uuid.UUID


class MessageSend(BaseModel):
    body: str = Field(min_length=1, max_length=8000)
    client_message_id: str | None = Field(default=None, max_length=64)
    sent_at: datetime | None = None


class MessageEdit(BaseModel):
    body: str = Field(min_length=1, max_length=8000)


class ChatMessageOut(BaseModel):
    id: str
    room_id: str
    sender_user_id: str
    body: str
    client_message_id: str | None
    sent_at: datetime
    edited_at: datetime | None = None
    outbound_receipt: str | None = None


class FileTransferItem(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)


class FileTransferCreate(BaseModel):
    room_id: uuid.UUID
    file_name: str = Field(min_length=1, max_length=512)
    file_size_bytes: int = Field(ge=0)
    mime_type: str | None = Field(default=None, max_length=128)
    recipient_ids: list[uuid.UUID] | None = None
    caption: str | None = Field(default=None, max_length=4000)
    is_folder: bool = False
    items: list[FileTransferItem] | None = Field(default=None, max_length=1000)


class FileTransferPause(BaseModel):
    bytes_done: int = Field(default=0, ge=0)


class FileTransferRespond(BaseModel):
    accept: bool


class FileTransferComplete(BaseModel):
    success: bool
    recipient_user_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=512)
    transport_mode: str | None = Field(default=None, max_length=32)


class FileTransferRecipientComplete(BaseModel):
    success: bool
    reason: str | None = Field(default=None, max_length=512)


class ChatPublicKeyUpsert(BaseModel):
    public_key_b64: str = Field(min_length=32, max_length=4096)


class ChatRoomKeyEnvelopeUpsert(BaseModel):
    user_id: uuid.UUID
    envelope_b64: str = Field(min_length=16, max_length=8192)


class ChatContactItem(BaseModel):
    id: str
    login_id: str
    display_name: str
    online: bool
    lan_ip: str | None = None
    direct_room_id: str | None = None
    unread_count: int
    last_activity_at: datetime | None = None
    last_message_preview: str | None = None
    last_message_at: datetime | None = None
    last_message_mine: bool = False
