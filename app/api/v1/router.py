from fastapi import APIRouter

from app.api.v1 import (
    announcements,
    assignments,
    auth,
    calendar,
    dashboard,
    chat,
    employees,
    file_transfers,
    finance,
    health,
    notifications,
    ops,
    rbac_test,
    screen_captures,
    system,
    users,
    ws_chat,
    ws_notifications,
)
from app.api.v1.admin import chat as admin_chat
from app.api.v1.admin import screen_captures as admin_screen_captures

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(system.router)
api_router.include_router(users.router)
api_router.include_router(employees.router)
api_router.include_router(assignments.router)
api_router.include_router(finance.router)
api_router.include_router(chat.router)
api_router.include_router(calendar.router)
api_router.include_router(dashboard.router)
api_router.include_router(announcements.router)
api_router.include_router(notifications.router)
api_router.include_router(ops.router)
api_router.include_router(file_transfers.router)
api_router.include_router(admin_chat.router)
api_router.include_router(admin_chat.admin_file_router)
api_router.include_router(screen_captures.router)
api_router.include_router(admin_screen_captures.router)
api_router.include_router(ws_chat.router)
api_router.include_router(ws_notifications.router)
api_router.include_router(rbac_test.router)
