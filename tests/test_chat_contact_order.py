from datetime import datetime, timezone

from app.modules.chat.service import _contact_recency_key


def test_contacts_sort_newest_conversation_first():
    older = datetime(2026, 1, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 1, 2, tzinfo=timezone.utc)
    rows = [
        {"login_id": "online-old", "online": True, "last_message_at": older},
        {"login_id": "quiet", "online": True, "last_message_at": None},
        {"login_id": "offline-new", "online": False, "last_message_at": newer},
    ]
    rows.sort(key=_contact_recency_key)
    assert [row["login_id"] for row in rows] == ["offline-new", "online-old", "quiet"]
