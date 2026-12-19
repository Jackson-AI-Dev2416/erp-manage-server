"""Wire file-transfer REST handlers to WebSocket room broadcasts."""

from app.modules.chat.notify import schedule_file_transfer_broadcast


def notify_transfer_update(transfer: dict) -> None:
    schedule_file_transfer_broadcast(transfer["room_id"], transfer)
