from __future__ import annotations

import time
from typing import Dict, Optional

from .models import StagedTask


class StagingManager:
    def __init__(self, timeout_minutes: int = 5):
        self._timeout_seconds = timeout_minutes * 60
        self._store: Dict[str, StagedTask] = {}

    def stage(self, task: StagedTask) -> None:
        self._store[task.user_id] = task

    def get(self, user_id: str) -> Optional[StagedTask]:
        task = self._store.get(user_id)
        if task is None:
            return None
        if time.time() - task.timestamp > self._timeout_seconds:
            self._store.pop(user_id, None)
            return None
        return task

    def pop(self, user_id: str) -> Optional[StagedTask]:
        return self._store.pop(user_id, None)

    def has_pending(self, user_id: str) -> bool:
        return self.get(user_id) is not None

    def clear_expired(self) -> int:
        expired = [
            uid for uid, t in self._store.items()
            if time.time() - t.timestamp > self._timeout_seconds
        ]
        for uid in expired:
            self._store.pop(uid, None)
        return len(expired)
