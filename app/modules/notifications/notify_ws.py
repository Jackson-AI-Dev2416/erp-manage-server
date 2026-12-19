import asyncio
import uuid
from typing import Any

from app.modules.chat.ws_hub import chat_hub


async def push_notification(user_id: uuid.UUID, payload: dict[str, Any]) -> None:
    await chat_hub.send_user(
        user_id,
        {"type": "notification", "notification": payload},
    )


def schedule_notification_push(user_id: uuid.UUID, payload: dict[str, Any]) -> None:
    async def _run() -> None:
        await push_notification(user_id, payload)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        asyncio.run(_run())
