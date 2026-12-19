"""Web inbox / badge must not include messenger chat; chat is admin + messenger only."""


def is_chat_notification(notification_type: str, link_path: str | None = None) -> bool:
    ntype = (notification_type or "").strip().lower()
    if ntype in {"chat", "chat_message", "chat_unread", "new_chat_message"}:
        return True
    if ntype.startswith("chat_") or ntype.startswith("messenger_"):
        return True

    path = (link_path or "").strip().lower()
    if path.startswith("/chat") or path.startswith("/admin/chat"):
        return True
    return False
