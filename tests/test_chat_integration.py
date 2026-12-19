import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password, hash_session_token
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository

pytestmark = pytest.mark.skipif(
    os.getenv("TS3_INTEGRATION_TESTS", "0") != "1",
    reason="Set TS3_INTEGRATION_TESTS=1 with isolated ts3_test",
)


def _csrf(client: TestClient) -> str:
    client.get("/api/v1/auth/csrf")
    return client.cookies.get("ts3_csrf") or ""


def _login(client: TestClient, login_id: str, password: str) -> None:
    r = client.post(
        "/api/v1/auth/login",
        json={"login_id": login_id, "password": password},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert r.status_code == 200


def _post(client: TestClient, path: str, body: dict):
    return client.post(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


def _patch(client: TestClient, path: str, body: dict):
    return client.patch(
        path,
        json=body,
        headers={"X-CSRF-Token": _csrf(client)},
    )


def _delete(client: TestClient, path: str):
    return client.delete(path, headers={"X-CSRF-Token": _csrf(client)})


@pytest.fixture
def employee_a(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="A",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


@pytest.fixture
def employee_b(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="B",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    return u


@pytest.fixture
def employee_admin(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"test_ea_{uuid.uuid4().hex[:8]}",
        display_name="EA",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE_ADMIN,
    )
    db_session.commit()
    return u


@pytest.fixture
def super_admin(db_session: Session) -> User:
    repo = AuthRepository()
    u = repo.create_user(
        db_session,
        login_id=f"super_{uuid.uuid4().hex[:8]}",
        display_name="SA",
        password_hash=hash_password("SuperPass12345!"),
        role=UserRole.SUPER_ADMIN,
    )
    db_session.commit()
    return u


def _sa_mfa(db_session: Session, sa: User) -> None:
    sess = db_session.scalars(
        select(UserSession).where(UserSession.user_id == sa.id)
    ).first()
    assert sess is not None
    sess.mfa_complete = True
    db_session.commit()


def test_direct_chat_and_persistence(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    room = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()
    rid = room["id"]
    msg = _post(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages",
        {"body": "hello", "client_message_id": "c1"},
    ).json()
    assert msg["body"] == "hello"
    integration_client.cookies.clear()
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    listed = integration_client.get(f"/api/v1/chat/rooms/{rid}/messages").json()
    assert any(m["id"] == msg["id"] for m in listed)


def test_edit_own_message(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    room = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()
    rid = room["id"]
    msg = _post(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages",
        {"body": "before", "client_message_id": "edit-c1"},
    ).json()
    mid = msg["id"]
    edited = _patch(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages/{mid}",
        {"body": "after"},
    )
    assert edited.status_code == 200
    body = edited.json()
    assert body["body"] == "after"
    assert body["edited_at"] is not None

    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    forbidden = _patch(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages/{mid}",
        {"body": "hijack"},
    )
    assert forbidden.status_code == 403


def test_group_chat_members(
    integration_client: TestClient, employee_a: User, employee_b: User, employee_admin: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    g = _post(
        integration_client,
        "/api/v1/chat/rooms/group",
        {"name": "팀", "member_ids": [str(employee_b.id), str(employee_admin.id)]},
    ).json()
    rid = g["id"]
    members = integration_client.get(f"/api/v1/chat/rooms/{rid}/members").json()
    assert len(members) == 3


def test_creator_delete_group_keeps_history(
    integration_client: TestClient,
    db_session: Session,
    employee_a: User,
    employee_b: User,
    employee_admin: User,
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    g = _post(
        integration_client,
        "/api/v1/chat/rooms/group",
        {"name": "보관", "member_ids": [str(employee_b.id), str(employee_admin.id)]},
    ).json()
    rid = g["id"]
    msg = _post(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages",
        {"body": "keep-me", "client_message_id": "group-keep"},
    ).json()

    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    forbidden = _delete(integration_client, f"/api/v1/chat/rooms/{rid}")
    assert forbidden.status_code == 403

    integration_client.cookies.clear()
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    closed = _delete(integration_client, f"/api/v1/chat/rooms/{rid}")
    assert closed.status_code == 200
    rooms = integration_client.get("/api/v1/chat/rooms").json()
    assert all(room["id"] != rid for room in rooms)

    from app.models.chat import ChatMessage, ChatRoom

    db_session.expire_all()
    room = db_session.get(ChatRoom, uuid.UUID(rid))
    assert room is not None
    row = db_session.get(ChatMessage, uuid.UUID(msg["id"]))
    assert row is not None
    assert row.body == "keep-me"


def test_ws_realtime_and_dedup(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    cookies = integration_client.cookies
    with integration_client.websocket_connect(
        "/api/v1/ws/chat", cookies=cookies
    ) as ws:
        ws.send_json({"type": "subscribe", "room_id": rid})
        _receive_type(ws, "subscribed")
        ws.send_json(
            {
                "type": "send",
                "room_id": rid,
                "body": "realtime",
                "client_message_id": "dup1",
            }
        )
        evt = _receive_type(ws, "message")
        ws.send_json(
            {
                "type": "send",
                "room_id": rid,
                "body": "realtime",
                "client_message_id": "dup1",
            }
        )
        evt2 = _receive_type(ws, "message")
        assert evt2["message"]["id"] == evt["message"]["id"]


def test_ws_sync_after_gap(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    m1 = _post(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages",
        {"body": "one"},
    ).json()
    _post(
        integration_client,
        f"/api/v1/chat/rooms/{rid}/messages",
        {"body": "two"},
    )
    cookies = integration_client.cookies
    with integration_client.websocket_connect("/api/v1/ws/chat", cookies=cookies) as ws:
        ws.send_json({"type": "subscribe", "room_id": rid})
        _receive_type(ws, "subscribed")
        ws.send_json(
            {"type": "sync", "room_id": rid, "after_message_id": m1["id"]}
        )
        sync = _receive_type(ws, "sync_result")
        assert len(sync["messages"]) >= 1


def test_forbidden_room_access(
    integration_client: TestClient,
    db_session: Session,
    employee_a: User,
    employee_b: User,
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    integration_client.cookies.clear()
    repo = AuthRepository()
    third_u = repo.create_user(
        db_session,
        login_id=f"test_{uuid.uuid4().hex[:8]}",
        display_name="C",
        password_hash=hash_password("TestPass12345!"),
        role=UserRole.EMPLOYEE,
    )
    db_session.commit()
    _login(integration_client, third_u.login_id, "TestPass12345!")
    assert integration_client.get(f"/api/v1/chat/rooms/{rid}/messages").status_code == 403


def test_inactive_user_ws_blocked(
    integration_client: TestClient, db_session: Session, employee_a: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    cookies = integration_client.cookies
    employee_a.is_active = False
    db_session.commit()
    with pytest.raises(WebSocketDisconnect):
        with integration_client.websocket_connect("/api/v1/ws/chat", cookies=cookies):
            pass


def test_expired_session_ws_closed(
    integration_client: TestClient,
    db_session: Session,
    employee_a: User,
    employee_b: User,
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    settings = get_settings()
    token = integration_client.cookies.get(settings.session_cookie_name)
    assert token
    th = hash_session_token(token, settings.secret_key)
    sess = db_session.scalars(
        select(UserSession).where(UserSession.session_token_hash == th)
    ).first()
    assert sess is not None
    sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    cookies = integration_client.cookies
    with pytest.raises(WebSocketDisconnect):
        with integration_client.websocket_connect("/api/v1/ws/chat", cookies=cookies):
            pass


def test_org_admin_chat_supervision(
    integration_client: TestClient,
    db_session: Session,
    super_admin: User,
    employee_admin: User,
    employee_a: User,
    employee_b: User,
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    _login(integration_client, super_admin.login_id, "SuperPass12345!")
    _sa_mfa(db_session, super_admin)
    assert integration_client.get("/api/v1/admin/chat/rooms").status_code == 200
    msgs = integration_client.get(f"/api/v1/admin/chat/rooms/{rid}/messages")
    assert msgs.status_code == 200
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/admin/chat/rooms").status_code == 200
    assert (
        integration_client.get(f"/api/v1/admin/chat/rooms/{rid}/messages").status_code
        == 200
    )
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    assert integration_client.get("/api/v1/admin/chat/rooms").status_code == 403


def test_file_transfer_flow_and_no_server_storage(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    tr = _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "doc.pdf",
            "file_size_bytes": 1024,
            "mime_type": "application/pdf",
        },
    ).json()
    tid = tr["id"]
    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    accepted = _post(
        integration_client,
        f"/api/v1/file-transfers/{tid}/respond",
        {"accept": True},
    )
    assert accepted.status_code == 200
    rejected_twice = _post(
        integration_client,
        f"/api/v1/file-transfers/{tid}/respond",
        {"accept": True},
    )
    assert rejected_twice.status_code == 400
    assert integration_client.get("/api/v1/chat/storage-policy").json()["file_count"] == 0


def test_ws_signal_type_removed(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    cookies = integration_client.cookies
    with integration_client.websocket_connect("/api/v1/ws/chat", cookies=cookies) as ws:
        ws.send_json({"type": "subscribe", "room_id": rid})
        _receive_type(ws, "subscribed")
        ws.send_json(
            {
                "type": "signal",
                "transfer_id": str(uuid.uuid4()),
                "target_user_id": str(employee_b.id),
                "payload": {},
            }
        )
        err = _receive_type(ws, "error")
        assert err["detail"] == "Unknown type"


def test_list_room_file_transfers(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "a.txt",
            "file_size_bytes": 4,
        },
    )
    listed = integration_client.get(f"/api/v1/chat/rooms/{rid}/file-transfers")
    assert listed.status_code == 200
    assert len(listed.json()) >= 1


def test_recipient_complete_and_audit(
    integration_client: TestClient,
    db_session: Session,
    employee_a: User,
    employee_b: User,
) -> None:
    from app.models.chat import ChatAuditEvent
    from sqlalchemy import select

    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/direct",
        {"other_user_id": str(employee_b.id)},
    ).json()["id"]
    tid = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "b.bin", "file_size_bytes": 8},
    ).json()["id"]
    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    _post(integration_client, f"/api/v1/file-transfers/{tid}/respond", {"accept": True})
    ok = _post(
        integration_client,
        f"/api/v1/file-transfers/{tid}/recipient-complete",
        {"success": True, "reason": "sha256:abc"},
    )
    assert ok.status_code == 200
    dup = _post(
        integration_client,
        f"/api/v1/file-transfers/{tid}/recipient-complete",
        {"success": True},
    )
    assert dup.status_code == 200
    events = db_session.scalars(
        select(ChatAuditEvent).where(ChatAuditEvent.event_type.like("file_transfer_%"))
    ).all()
    assert any(e.event_type == "file_transfer_recipient_completed" for e in events)


def test_group_file_recipient_status(
    integration_client: TestClient, employee_a: User, employee_b: User, employee_admin: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _post(
        integration_client,
        "/api/v1/chat/rooms/group",
        {"name": "G", "member_ids": [str(employee_b.id), str(employee_admin.id)]},
    ).json()["id"]
    tr = _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "big.zip",
            "file_size_bytes": 2048,
        },
    ).json()
    assert len(tr["recipients"]) == 2


def _direct_room(client: TestClient, other: User) -> str:
    return _post(
        client, "/api/v1/chat/rooms/direct", {"other_user_id": str(other.id)}
    ).json()["id"]


def test_bundle_transfer_metadata_and_caption(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    r = _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "보고서",
            "file_size_bytes": 30,
            "caption": "  monthly files  ",
            "is_folder": True,
            "items": [
                {"path": "보고서/a.txt", "size": 10},
                {"path": "보고서\\sub\\b.xlsx", "size": 20},
            ],
        },
    )
    assert r.status_code == 200, r.text
    tr = r.json()
    assert tr["caption"] == "monthly files"
    assert tr["item_count"] == 2
    assert tr["is_folder"] is True
    assert tr["items"] == [
        {"path": "보고서/a.txt", "size": 10},
        {"path": "보고서/sub/b.xlsx", "size": 20},
    ]
    assert tr["expires_at"] is None
    assert tr["recipients"][0]["delivered_at"] is None
    listed = integration_client.get(f"/api/v1/chat/rooms/{rid}/file-transfers").json()
    assert any(t["id"] == tr["id"] and t["item_count"] == 2 for t in listed)
    assert integration_client.get("/api/v1/chat/storage-policy").json()["file_count"] == 0


@pytest.mark.parametrize(
    "items,total,is_folder",
    [
        ([{"path": "../evil.txt", "size": 1}], 1, False),
        ([{"path": "C:/Windows/x.dll", "size": 1}], 1, False),
        ([{"path": "/etc/passwd", "size": 1}], 1, False),
        ([{"path": "a/./b.txt", "size": 1}], 1, False),
        ([{"path": "a.txt", "size": 1}, {"path": "A.TXT", "size": 1}], 2, False),
        ([{"path": "a.txt", "size": 5}], 6, False),
        ([{"path": "other/a.txt", "size": 1}], 1, True),
    ],
)
def test_bundle_transfer_rejects_unsafe_manifest(
    integration_client: TestClient,
    employee_a: User,
    employee_b: User,
    items: list[dict],
    total: int,
    is_folder: bool,
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    r = _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "folder",
            "file_size_bytes": total,
            "is_folder": is_folder,
            "items": items,
        },
    )
    assert r.status_code == 400


def test_bundle_transfer_rejects_more_than_1000_items(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    items = [{"path": f"f{i}.txt", "size": 1} for i in range(1001)]
    r = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "f0.txt", "file_size_bytes": 1001, "items": items},
    )
    assert r.status_code == 422


def test_transfer_delivered_pause_resume_and_file_not_found(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    tid = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "doc.pdf", "file_size_bytes": 100},
    ).json()["id"]

    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    delivered = _post(integration_client, f"/api/v1/file-transfers/{tid}/delivered", {})
    assert delivered.status_code == 200
    assert delivered.json()["recipients"][0]["delivered_at"] is not None
    assert _post(integration_client, f"/api/v1/file-transfers/{tid}/respond", {"accept": True}).status_code == 200

    paused = _post(integration_client, f"/api/v1/file-transfers/{tid}/pause", {"bytes_done": 42})
    assert paused.status_code == 200
    body = paused.json()
    assert body["status"] == "paused"
    assert body["recipients"][0]["status"] == "paused"
    assert body["recipients"][0]["bytes_done"] == 42

    resumed = _post(integration_client, f"/api/v1/file-transfers/{tid}/resume", {})
    assert resumed.json()["recipients"][0]["status"] == "accepted"

    integration_client.cookies.clear()
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    sender_paused = _post(integration_client, f"/api/v1/file-transfers/{tid}/pause", {})
    assert sender_paused.json()["recipients"][0]["status"] == "paused"
    assert sender_paused.json()["recipients"][0]["bytes_done"] == 42
    assert _post(integration_client, f"/api/v1/file-transfers/{tid}/resume", {}).status_code == 200

    missing = _post(
        integration_client,
        f"/api/v1/file-transfers/{tid}/complete",
        {"success": False, "recipient_user_id": str(employee_b.id), "reason": "file_not_found"},
    )
    assert missing.status_code == 200
    out = missing.json()
    assert out["status"] == "failed"
    assert out["recipients"][0]["status"] == "failed"
    assert out["recipients"][0]["failure_reason"] == "file_not_found"


def test_transfer_pause_forbidden_for_non_participant(
    integration_client: TestClient, employee_a: User, employee_b: User, employee_admin: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    tid = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "doc.pdf", "file_size_bytes": 100},
    ).json()["id"]
    integration_client.cookies.clear()
    _login(integration_client, employee_admin.login_id, "TestPass12345!")
    assert _post(integration_client, f"/api/v1/file-transfers/{tid}/pause", {}).status_code == 403


def test_hidden_transfer_kept_on_server(
    integration_client: TestClient,
    db_session: Session,
    employee_a: User,
    employee_b: User,
) -> None:
    from app.models.chat import ChatFileTransfer

    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    tid = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "doc.pdf", "file_size_bytes": 100},
    ).json()["id"]
    assert _post(integration_client, f"/api/v1/file-transfers/{tid}/cancel", {}).status_code == 200
    assert (
        _post(integration_client, f"/api/v1/chat/rooms/{rid}/file-transfers/{tid}/hide-client", {}).status_code
        == 200
    )
    listed = integration_client.get(f"/api/v1/chat/rooms/{rid}/file-transfers").json()
    assert all(t["id"] != tid for t in listed)
    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    listed_b = integration_client.get(f"/api/v1/chat/rooms/{rid}/file-transfers").json()
    assert all(t["id"] != tid for t in listed_b)
    db_session.expire_all()
    row = db_session.get(ChatFileTransfer, uuid.UUID(tid))
    assert row is not None
    assert row.hidden_from_clients_at is not None
    assert row.status.value == "cancelled"


def _receive_type(ws, wanted: str, limit: int = 10) -> dict:
    for _ in range(limit):
        evt = ws.receive_json()
        if evt["type"] == wanted:
            return evt
    raise AssertionError(f"no {wanted} event")


def test_ws_malformed_ids_do_not_drop_connection(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    cookies = integration_client.cookies
    with integration_client.websocket_connect("/api/v1/ws/chat", cookies=cookies) as ws:
        ws.send_json({"type": "subscribe", "room_id": rid})
        _receive_type(ws, "subscribed")
        ws.send_json({"type": "read", "room_id": rid, "message_id": f"file:{uuid.uuid4()}"})
        assert _receive_type(ws, "error")["detail"] == "Invalid request"
        ws.send_json({"type": "delivered", "room_id": rid})
        assert _receive_type(ws, "error")["detail"] == "Invalid request"
        ws.send_json({"type": "send", "room_id": rid, "body": "still connected", "client_message_id": "c-1"})
        assert _receive_type(ws, "message")["message"]["client_message_id"] == "c-1"


def test_contacts_include_last_message_preview(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)

    def contact_b() -> dict:
        rows = integration_client.get("/api/v1/chat/rooms").json()
        return next(r for r in rows if r["id"] == rid)

    assert contact_b()["last_message_preview"] is None
    _post(integration_client, f"/api/v1/chat/rooms/{rid}/messages", {"body": "안녕\n  하세요"})
    row = contact_b()
    assert row["last_message_preview"] == "안녕 하세요"
    assert row["last_message_mine"] is True
    assert row["last_message_at"] is not None

    _post(
        integration_client,
        "/api/v1/file-transfers",
        {
            "room_id": rid,
            "file_name": "a.txt",
            "file_size_bytes": 3,
            "items": [{"path": "a.txt", "size": 1}, {"path": "b.txt", "size": 2}],
        },
    )
    assert contact_b()["last_message_preview"] == "📎 a.txt and 1 more"

    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    rows = integration_client.get("/api/v1/chat/rooms").json()
    row_a = next(r for r in rows if r["id"] == rid)
    assert row_a["last_message_mine"] is False
    assert row_a["last_message_preview"] == "📎 a.txt and 1 more"


def test_unseen_file_transfer_counts_as_unread_until_viewed(
    integration_client: TestClient, employee_a: User, employee_b: User
) -> None:
    _login(integration_client, employee_a.login_id, "TestPass12345!")
    rid = _direct_room(integration_client, employee_b)
    tid = _post(
        integration_client,
        "/api/v1/file-transfers",
        {"room_id": rid, "file_name": "snapshot_1.png", "file_size_bytes": 10},
    ).json()["id"]
    sender_rooms = integration_client.get("/api/v1/chat/rooms").json()
    assert next(r for r in sender_rooms if r["id"] == rid)["unread_count"] == 0

    integration_client.cookies.clear()
    _login(integration_client, employee_b.login_id, "TestPass12345!")
    rooms = integration_client.get("/api/v1/chat/rooms").json()
    assert next(r for r in rooms if r["id"] == rid)["unread_count"] == 1
    assert _post(integration_client, f"/api/v1/file-transfers/{tid}/delivered", {}).status_code == 200
    rooms = integration_client.get("/api/v1/chat/rooms").json()
    assert next(r for r in rooms if r["id"] == rid)["unread_count"] == 0
