from __future__ import annotations

import datetime
import logging
import os
import time
import uuid
from collections import deque
from enum import Enum
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


class ChannelAddStatus(Enum):
    ADDED = 1
    EXIST = 2


class ChannelRemoveStatus(Enum):
    CHANNEL_REMOVED = 1
    GROUP_REMOVED = 2
    DOES_NOT_EXIST = 3


class GroupSendStatus(Enum):
    GROUP_SEND = 1
    NO_SUCH_GROUP = 2


class Channel:
    def __init__(self, websocket: WebSocket, expires: int, encoding: str) -> None:
        if encoding not in ("json", "text", "bytes"):
            raise ValueError("Must be in ['json', 'text', 'bytes']")
        self.websocket = websocket
        self.expires = expires
        self.encoding = encoding
        self.uuid = uuid.uuid4()
        self.created = time.time()

    async def send(self, payload: Any) -> bool:
        try:
            await getattr(self.websocket, f"send_{self.encoding}")(payload)
        except (RuntimeError, OSError, WebSocketDisconnect) as error:
            logger.debug(error)
            return False
        self.created = time.time()
        return True

    def is_expired(self) -> bool:
        return self.created + self.expires < time.time()

    def __repr__(self) -> str:
        return f"Channel uuid={self.uuid} expires={self.expires} encoding={self.encoding}"


class ChannelBox:
    _GROUPS: dict[str, dict[Channel, int]] = {}
    _GROUPS_HISTORY: dict[str, deque] = {}
    # Число сообщений на группу (раньше: строка из env сравнивалась с int).
    _HISTORY_SIZE: int = int(os.getenv("CHANNEL_BOX_HISTORY_SIZE", "500"))

    @classmethod
    async def channel_add(cls, group_name: str, channel: Channel) -> ChannelAddStatus:
        status = ChannelAddStatus.EXIST if group_name in cls._GROUPS else ChannelAddStatus.ADDED
        cls._GROUPS.setdefault(group_name, {})[channel] = 1
        return status

    @classmethod
    async def channel_remove(cls, group_name: str, channel: Channel) -> ChannelRemoveStatus:
        group = cls._GROUPS.get(group_name, {})
        status = ChannelRemoveStatus.DOES_NOT_EXIST
        if group.pop(channel, None) is not None:
            status = ChannelRemoveStatus.CHANNEL_REMOVED
        if not group and cls._GROUPS.pop(group_name, None) is not None:
            status = ChannelRemoveStatus.GROUP_REMOVED
        cls._clean_expired()
        return status

    @classmethod
    async def groups(cls) -> dict:
        return cls._GROUPS

    @classmethod
    async def groups_flush(cls) -> bool:
        cls._GROUPS = {}
        return True

    @classmethod
    async def group_send(cls, group_name: str = "", payload: dict | None = None,
                         history: bool = False) -> GroupSendStatus:
        payload = payload or {}
        if history:
            cls._GROUPS_HISTORY.setdefault(group_name, deque(maxlen=cls._HISTORY_SIZE)).append(
                {"payload": payload, "uuid": uuid.uuid4(), "datetime": datetime.datetime.now()}
            )
        status = GroupSendStatus.NO_SUCH_GROUP
        # Копия: во время await другие соединения меняют словарь.
        for channel in list(cls._GROUPS.get(group_name, {})):
            if await channel.send(payload):
                status = GroupSendStatus.GROUP_SEND
        return status

    @classmethod
    async def history(cls, group_name: str = ""):
        return cls._GROUPS_HISTORY.get(group_name, []) if group_name else cls._GROUPS_HISTORY

    @classmethod
    async def history_flush(cls) -> bool:
        cls._GROUPS_HISTORY = {}
        return True

    @classmethod
    def _clean_expired(cls) -> None:
        for name, group in list(cls._GROUPS.items()):
            for channel in [c for c in group if c.is_expired()]:
                group.pop(channel, None)
            if not group:
                cls._GROUPS.pop(name, None)
