from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from astrbot.api import logger


class VikunjaClient:
    def __init__(self, api_url: str, token: str, timeout: int = 15):
        self._base_url = api_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            headers=self._headers,
            timeout=self._timeout,
        )
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers=self._headers,
                timeout=self._timeout,
            )
        return self._client

    async def fetch_projects(self) -> List[dict]:
        client = self._ensure_client()
        try:
            resp = await client.get(f"{self._base_url}/projects")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 获取项目列表失败，状态码: {e.response.status_code}")
            return []
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            return []

    async def create_task(
        self, project_id: int, title: str, description: str = "", due_date: str = ""
    ) -> dict:
        client = self._ensure_client()
        payload: Dict[str, Any] = {
            "title": title,
            "description": description,
            "done": False,
        }
        if due_date:
            payload["due_date"] = due_date

        try:
            resp = await client.put(
                f"{self._base_url}/projects/{project_id}/tasks",
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 创建任务失败，状态码: {e.response.status_code}")
            raise
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            raise

    async def get_tasks(self, project_id: int) -> List[dict]:
        client = self._ensure_client()
        try:
            resp = await client.get(
                f"{self._base_url}/projects/{project_id}/tasks",
                params={"done": "false"},
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 获取任务列表失败，状态码: {e.response.status_code}")
            raise
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            raise

    async def get_task(self, task_id: int) -> dict:
        client = self._ensure_client()
        try:
            resp = await client.get(f"{self._base_url}/tasks/{task_id}")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 获取任务详情失败，状态码: {e.response.status_code}")
            raise
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            raise

    async def update_task(self, task_id: int, payload: dict) -> dict:
        client = self._ensure_client()
        try:
            resp = await client.post(
                f"{self._base_url}/tasks/{task_id}",
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 更新任务失败，状态码: {e.response.status_code}")
            raise
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            raise
