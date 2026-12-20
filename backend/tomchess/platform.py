"""Construction of storage, queue and credential shared by the API, the worker and the self-test."""

from __future__ import annotations

from typing import Any

from .jobqueue import AzureJobQueue, LocalQueue
from .storage import CosmosRepository, MemoryRepository


class Platform:
    """Lazily creates the managed-identity credential and the data clients from settings."""

    def __init__(self, settings):
        self.settings = settings
        self._credential: Any = None

    def credential(self):
        if self._credential is None:
            from azure.identity.aio import DefaultAzureCredential

            self._credential = DefaultAzureCredential()
        return self._credential

    def repository(self):
        s = self.settings
        if s.cosmos_endpoint:
            return CosmosRepository(s.cosmos_endpoint, s.cosmos_database, s.cosmos_container, self.credential())
        return MemoryRepository(s.local_data_file or None)

    def queue(self):
        s = self.settings
        if s.storage_account_url:
            return AzureJobQueue(s.storage_account_url, s.analysis_queue, self.credential())
        return LocalQueue()

    async def close(self) -> None:
        if self._credential is not None:
            await self._credential.close()
            self._credential = None
