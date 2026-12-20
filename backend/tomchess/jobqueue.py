"""Analysis job queue: Azure Storage Queue in production, in-process locally."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Protocol


@dataclass
class QueueMessage:
    body: dict
    dequeue_count: int
    handle: object


class JobQueue(Protocol):
    async def send(self, body: dict) -> None: ...

    async def receive(self, visibility_timeout: int) -> QueueMessage | None: ...

    async def delete(self, message: QueueMessage) -> None: ...

    async def close(self) -> None: ...


class LocalQueue:
    """FIFO kept in memory; the API drains it with an in-process worker loop."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict] = asyncio.Queue()
        self.sent: list[dict] = []

    async def send(self, body: dict) -> None:
        self.sent.append(body)
        await self._queue.put(body)

    async def receive(self, visibility_timeout: int = 0) -> QueueMessage | None:
        try:
            body = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None
        return QueueMessage(body=body, dequeue_count=1, handle=None)

    async def wait(self) -> QueueMessage:
        body = await self._queue.get()
        return QueueMessage(body=body, dequeue_count=1, handle=None)

    async def delete(self, message: QueueMessage) -> None:
        return None

    async def close(self) -> None:
        return None


class AzureJobQueue:
    """Azure Storage Queue accessed with managed identity; messages are base64 JSON."""

    def __init__(self, account_url: str, queue_name: str, credential):
        from azure.storage.queue import BinaryBase64DecodePolicy, BinaryBase64EncodePolicy
        from azure.storage.queue.aio import QueueClient

        self._client = QueueClient(
            account_url=account_url,
            queue_name=queue_name,
            credential=credential,
            message_encode_policy=BinaryBase64EncodePolicy(),
            message_decode_policy=BinaryBase64DecodePolicy(),
        )

    async def send(self, body: dict) -> None:
        await self._client.send_message(json.dumps(body).encode("utf-8"))

    async def receive(self, visibility_timeout: int = 900) -> QueueMessage | None:
        async for msg in self._client.receive_messages(max_messages=1, visibility_timeout=visibility_timeout):
            try:
                body = json.loads(bytes(msg.content).decode("utf-8"))
            except (ValueError, TypeError):
                body = {}
            return QueueMessage(body=body, dequeue_count=msg.dequeue_count or 1, handle=msg)
        return None

    async def delete(self, message: QueueMessage) -> None:
        await self._client.delete_message(message.handle)

    async def approximate_count(self) -> int:
        props = await self._client.get_queue_properties()
        return int(props.approximate_message_count or 0)

    async def close(self) -> None:
        await self._client.close()
