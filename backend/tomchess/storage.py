"""Document storage with optimistic concurrency.

All records live in a single Cosmos DB container partitioned by ``/userId``.
Record types are distinguished by an id prefix (``game:``, ``analysis:`` ...)
and by the ``type`` field. ``MemoryRepository`` mirrors the Cosmos semantics
for tests and local development.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import uuid
from pathlib import Path
from typing import Any, Protocol


class Conflict(Exception):
    """The item already exists or its ETag no longer matches."""


class NotFound(Exception):
    """The item does not exist."""


class Repository(Protocol):
    async def get(self, user_id: str, item_id: str) -> tuple[dict, str] | None: ...

    async def create(self, doc: dict) -> str: ...

    async def replace(self, doc: dict, etag: str) -> str: ...

    async def upsert(self, doc: dict) -> str: ...

    async def delete(self, user_id: str, item_id: str) -> None: ...

    async def query(self, user_id: str, type_: str, filters: dict[str, Any] | None = None) -> list[dict]: ...

    async def close(self) -> None: ...


_SYSTEM_FIELDS = ("_rid", "_self", "_etag", "_attachments", "_ts")


def _clean(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in _SYSTEM_FIELDS}


class MemoryRepository:
    """In-process repository; optionally persisted to a JSON file for local runs."""

    def __init__(self, path: str | None = None):
        self._items: dict[tuple[str, str], tuple[dict, str]] = {}
        self._lock = asyncio.Lock()
        self._path = Path(path) if path else None
        if self._path and self._path.exists():
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for entry in raw:
                self._items[(entry["doc"]["userId"], entry["doc"]["id"])] = (entry["doc"], entry["etag"])

    def _persist(self) -> None:
        if not self._path:
            return
        data = [{"doc": doc, "etag": etag} for doc, etag in self._items.values()]
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path)

    async def get(self, user_id: str, item_id: str) -> tuple[dict, str] | None:
        async with self._lock:
            found = self._items.get((user_id, item_id))
            if not found:
                return None
            return copy.deepcopy(found[0]), found[1]

    async def create(self, doc: dict) -> str:
        async with self._lock:
            key = (doc["userId"], doc["id"])
            if key in self._items:
                raise Conflict(doc["id"])
            etag = uuid.uuid4().hex
            self._items[key] = (copy.deepcopy(_clean(doc)), etag)
            self._persist()
            return etag

    async def replace(self, doc: dict, etag: str) -> str:
        async with self._lock:
            key = (doc["userId"], doc["id"])
            current = self._items.get(key)
            if current is None:
                raise NotFound(doc["id"])
            if current[1] != etag:
                raise Conflict(doc["id"])
            new_etag = uuid.uuid4().hex
            self._items[key] = (copy.deepcopy(_clean(doc)), new_etag)
            self._persist()
            return new_etag

    async def upsert(self, doc: dict) -> str:
        async with self._lock:
            etag = uuid.uuid4().hex
            self._items[(doc["userId"], doc["id"])] = (copy.deepcopy(_clean(doc)), etag)
            self._persist()
            return etag

    async def delete(self, user_id: str, item_id: str) -> None:
        async with self._lock:
            if self._items.pop((user_id, item_id), None) is None:
                raise NotFound(item_id)
            self._persist()

    async def query(self, user_id: str, type_: str, filters: dict[str, Any] | None = None) -> list[dict]:
        async with self._lock:
            out = []
            for (uid, _), (doc, _etag) in self._items.items():
                if uid != user_id or doc.get("type") != type_:
                    continue
                if filters and any(doc.get(k) != v for k, v in filters.items()):
                    continue
                out.append(copy.deepcopy(doc))
            return out

    async def close(self) -> None:
        return None


class CosmosRepository:
    """Azure Cosmos DB for NoSQL via managed identity (no keys)."""

    def __init__(self, endpoint: str, database: str, container: str, credential):
        from azure.cosmos.aio import CosmosClient

        self._client = CosmosClient(endpoint, credential=credential)
        self._container = self._client.get_database_client(database).get_container_client(container)

    async def get(self, user_id: str, item_id: str) -> tuple[dict, str] | None:
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        try:
            doc = await self._container.read_item(item=item_id, partition_key=user_id)
        except CosmosResourceNotFoundError:
            return None
        return _clean(doc), doc["_etag"]

    async def create(self, doc: dict) -> str:
        from azure.cosmos.exceptions import CosmosResourceExistsError

        try:
            result = await self._container.create_item(body=doc)
        except CosmosResourceExistsError as exc:
            raise Conflict(doc["id"]) from exc
        return result["_etag"]

    async def replace(self, doc: dict, etag: str) -> str:
        from azure.core import MatchConditions
        from azure.cosmos.exceptions import CosmosAccessConditionFailedError, CosmosResourceNotFoundError

        try:
            result = await self._container.replace_item(
                item=doc["id"], body=doc, etag=etag, match_condition=MatchConditions.IfNotModified
            )
        except CosmosAccessConditionFailedError as exc:
            raise Conflict(doc["id"]) from exc
        except CosmosResourceNotFoundError as exc:
            raise NotFound(doc["id"]) from exc
        return result["_etag"]

    async def upsert(self, doc: dict) -> str:
        result = await self._container.upsert_item(body=doc)
        return result["_etag"]

    async def delete(self, user_id: str, item_id: str) -> None:
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        try:
            await self._container.delete_item(item=item_id, partition_key=user_id)
        except CosmosResourceNotFoundError as exc:
            raise NotFound(item_id) from exc

    async def query(self, user_id: str, type_: str, filters: dict[str, Any] | None = None) -> list[dict]:
        clauses = ["c.userId = @userId", "c.type = @type"]
        params: list[dict[str, Any]] = [{"name": "@userId", "value": user_id}, {"name": "@type", "value": type_}]
        for i, (key, value) in enumerate((filters or {}).items()):
            if not key.isidentifier():
                raise ValueError(f"invalid filter field {key!r}")
            clauses.append(f"c.{key} = @p{i}")
            params.append({"name": f"@p{i}", "value": value})
        sql = "SELECT * FROM c WHERE " + " AND ".join(clauses)
        items = self._container.query_items(query=sql, parameters=params, partition_key=user_id)
        return [_clean(doc) async for doc in items]

    async def close(self) -> None:
        await self._client.close()
