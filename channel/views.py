"""WebSocket endpoints чатов. Доступ проверяется до accept и при каждом сообщении."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime

from starlette.concurrency import run_in_threadpool
from urllib.parse import urlsplit

from starlette.endpoints import WebSocketEndpoint

from channel_box import Channel, ChannelBox
from db_config.storage_config import async_session
from .img import update_file
from .models import MessageGroup, OneChat, OneOneChat
from .opt_slc import (
    prv_true,
    user_true,
    prv_admin_true,
    user_admin_true,
    prv_owner,
    user_owner,
)

logger = logging.getLogger(__name__)
MAX_MESSAGE_LENGTH = 2000


def _same_origin(websocket) -> bool:
    """Защита от cross-site WebSocket hijacking."""
    origin = websocket.headers.get("origin")
    return not origin or urlsplit(origin).netloc == websocket.headers.get("host")


def _authenticated_principal(websocket):
    """Возвращает (user_id, identity) либо None; scope['prv'] может быть None."""
    if not _same_origin(websocket):
        return None
    user = websocket.scope.get("user")
    if getattr(user, "is_authenticated", False):
        return int(user.user_id), f"user:{user.user_id}"

    privileged = websocket.scope.get("prv")
    if getattr(privileged, "is_authenticated", False):
        return int(privileged.user_id), f"prv:{privileged.prv_key}"
    return None


class PresenceMixin:
    is_who = defaultdict(dict)

    def _presence_add(self):
        room = self.is_who[self.group_name]
        room[self.identity] = room.get(self.identity, 0) + 1
        return list(room)

    def _presence_remove(self):
        room = self.is_who.get(self.group_name)
        if not room:
            return []
        count = room.get(self.identity, 0)
        if count <= 1:
            room.pop(self.identity, None)
        else:
            room[self.identity] = count - 1
        if not room:
            self.is_who.pop(self.group_name, None)
            return []
        return list(room)

    async def _join(self, websocket):
        await websocket.accept()
        self.channel = Channel(websocket, expires=60 * 60, encoding="json")
        await ChannelBox.channel_add(self.group_name, self.channel)
        online = self._presence_add()
        groups = await ChannelBox.groups()
        await ChannelBox.group_send(
            self.group_name,
            {
                "type": "presence",
                "message": len(groups.get(self.group_name, {})),
                "owner": online,
                "created_at": datetime.now().strftime("%H:%M:%S"),
            },
        )

    async def _leave(self):
        if self.channel is None:
            return
        await ChannelBox.channel_remove(self.group_name, self.channel)
        self.channel = None
        online = self._presence_remove()
        groups = await ChannelBox.groups()
        await ChannelBox.group_send(
            self.group_name,
            {
                "type": "presence",
                "message": len(groups.get(self.group_name, {})),
                "owner": online,
                "created_at": datetime.now().strftime("%H:%M:%S"),
            },
        )

    @staticmethod
    def _message_data(data):
        if not isinstance(data, dict):
            raise ValueError("Ожидался JSON-объект")
        message = data.get("message")
        file_data = data.get("file")
        if message is not None:
            if not isinstance(message, str):
                raise ValueError("Текст сообщения должен быть строкой")
            message = message.strip()
            if not message or len(message) > MAX_MESSAGE_LENGTH:
                raise ValueError(f"Сообщение должно содержать 1–{MAX_MESSAGE_LENGTH} символов")
        if file_data is not None and not isinstance(file_data, str):
            raise ValueError("Некорректный формат файла")
        if message is None and file_data is None:
            raise ValueError("Пустое сообщение")
        if message is not None and file_data is not None:
            raise ValueError("Отправляйте текст и изображение отдельно")
        return message, file_data


class ChannelOne(PresenceMixin, WebSocketEndpoint):
    encoding = "json"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.channel = None
        self.group_name = None
        self.identity = None
        self.owner_id = None

    async def on_connect(self, websocket):
        principal = _authenticated_principal(websocket)
        self.group_name = str(websocket.path_params["id"])
        if principal is None:
            await websocket.close(code=1008)
            return
        self.owner_id, self.identity = principal

        async with async_session() as session:
            if self.identity.startswith("prv:"):
                participant = await prv_true(self, websocket, session)
                admin = await prv_admin_true(self, websocket, session)
            else:
                participant = await user_true(self, websocket, session)
                admin = await user_admin_true(self, websocket, session)
            if not participant and not admin:
                await websocket.close(code=1008)
                return
        await self._join(websocket)

    async def on_disconnect(self, websocket, close_code):
        await self._leave()

    async def on_receive(self, websocket, data):
        try:
            message, file_data = self._message_data(data)
            async with async_session() as session:
                # Повторная проверка не позволяет отправлять сообщения после отзыва доступа.
                if self.identity.startswith("prv:"):
                    participant = await prv_true(self, websocket, session)
                    admin = await prv_admin_true(self, websocket, session)
                else:
                    participant = await user_true(self, websocket, session)
                    admin = await user_admin_true(self, websocket, session)
                if not participant and not admin:
                    await websocket.close(code=1008)
                    return

                image_url = None
                if file_data is not None:
                    image_url = await run_in_threadpool(update_file, self.owner_id, file_data)

                row = MessageGroup(
                    owner=self.owner_id,
                    id_group=int(self.group_name),
                    message=message,
                    file=image_url,
                    created_at=datetime.now(),
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)

                payload = {
                    "type": "message",
                    "id": row.id,
                    "owner": self.owner_id,
                    "message": row.message,
                    "file": row.file,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            # Сначала commit, затем broadcast: клиентам не показывается не сохранённое сообщение.
            await ChannelBox.group_send(self.group_name, payload, history=False)
        except ValueError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            logger.exception("Ошибка обработки сообщения группового чата %s", self.group_name)
            await websocket.send_json({"type": "error", "message": "Не удалось отправить сообщение"})


class OneToOneChat(PresenceMixin, WebSocketEndpoint):
    encoding = "json"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.channel = None
        self.group_name = None
        self.identity = None
        self.owner_id = None
        self.collocutor_id = None

    async def on_connect(self, websocket):
        principal = _authenticated_principal(websocket)
        self.group_name = str(websocket.path_params["ref_num"])
        if principal is None or not self.group_name:
            await websocket.close(code=1008)
            return
        self.owner_id, self.identity = principal

        async with async_session() as session:
            relation = (
                await prv_owner(self, websocket, session)
                if self.identity.startswith("prv:")
                else await user_owner(self, websocket, session)
            )
            if relation is None:
                await websocket.close(code=1008)
                return
            self.collocutor_id = relation.id
        await self._join(websocket)

    async def on_disconnect(self, websocket, close_code):
        await self._leave()

    async def on_receive(self, websocket, data):
        try:
            message, file_data = self._message_data(data)
            async with async_session() as session:
                relation = (
                    await prv_owner(self, websocket, session)
                    if self.identity.startswith("prv:")
                    else await user_owner(self, websocket, session)
                )
                if relation is None or relation.id != self.collocutor_id:
                    await websocket.close(code=1008)
                    return

                image_url = None
                if file_data is not None:
                    image_url = await run_in_threadpool(update_file, self.owner_id, file_data)

                row = OneOneChat(
                    owner=self.owner_id,
                    one_one=self.collocutor_id,
                    message=message,
                    file=image_url,
                    created_at=datetime.now(),
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)
                payload = {
                    "type": "message",
                    "id": row.id,
                    "owner": self.owner_id,
                    "message": row.message,
                    "file": row.file,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            await ChannelBox.group_send(self.group_name, payload, history=False)
        except ValueError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            logger.exception("Ошибка обработки личного сообщения %s", self.group_name)
            await websocket.send_json({"type": "error", "message": "Не удалось отправить сообщение"})


class ChannelTwo(PresenceMixin, WebSocketEndpoint):
    encoding = "json"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.channel = None
        self.group_name = "all chat"
        self.identity = None
        self.owner_id = None

    async def on_connect(self, websocket):
        principal = _authenticated_principal(websocket)
        if principal is None:
            await websocket.close(code=1008)
            return
        self.owner_id, self.identity = principal
        await self._join(websocket)

    async def on_disconnect(self, websocket, close_code):
        await self._leave()

    async def on_receive(self, websocket, data):
        try:
            message, file_data = self._message_data(data)
            image_url = None
            if file_data is not None:
                image_url = await run_in_threadpool(update_file, self.owner_id, file_data)

            async with async_session() as session:
                row = OneChat(
                    owner=self.owner_id,
                    message=message,
                    file=image_url,
                    created_at=datetime.now(),
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)
                payload = {
                    "type": "message",
                    "id": row.id,
                    "owner": self.owner_id,
                    "message": row.message,
                    "file": row.file,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            await ChannelBox.group_send(self.group_name, payload, history=False)
        except ValueError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            logger.exception("Ошибка обработки общего чата")
            await websocket.send_json({"type": "error", "message": "Не удалось отправить сообщение"})
