from __future__ import annotations

import difflib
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
            projects = resp.json()
            names = [p.get("title", "(无标题)") for p in projects]
            logger.info(
                f"[VikunjaClient] 获取项目列表成功，共 {len(projects)} 个项目: {names}"
            )
            return projects
        except httpx.HTTPStatusError as e:
            logger.error(
                f"[VikunjaClient] 获取项目列表失败，状态码: {e.response.status_code} "
                f"响应内容: {e.response.text[:300]}"
            )
            return []
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            return []

    async def fetch_labels(self) -> List[dict]:
        """获取 Vikunja 看板中所有已有标签"""
        client = self._ensure_client()
        try:
            resp = await client.get(f"{self._base_url}/labels")
            resp.raise_for_status()
            labels = resp.json()
            label_names = [l.get("title", "") for l in labels]
            logger.info(
                f"[VikunjaClient] 获取标签列表成功，共 {len(labels)} 个: {label_names}"
            )
            return labels
        except httpx.HTTPStatusError as e:
            logger.error(
                f"[VikunjaClient] 获取标签列表失败，状态码: {e.response.status_code} "
                f"响应内容: {e.response.text[:300]}"
            )
            return []
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            return []

    async def create_task(
        self,
        project_id: int,
        title: str,
        description: str = "",
        due_date: str = "",
        bucket_id: Optional[int] = None,
        priority: Optional[str] = None,
    ) -> dict:
        client = self._ensure_client()
        payload: Dict[str, Any] = {
            "title": title,
            "description": description,
            "done": False,
        }
        if due_date:
            payload["due_date"] = due_date
        if priority is not None:
            payload["priority"] = priority

        try:
            resp = await client.put(
                f"{self._base_url}/projects/{project_id}/tasks",
                json=payload,
            )
            resp.raise_for_status()
            result = resp.json()
            task_id = result.get("id")

            # 新版 Vikunja 中，Bucket 归属于 View，需在创建任务后通过独立请求指定列位置
            if task_id and bucket_id is not None:
                try:
                    await client.post(
                        f"{self._base_url}/tasks/{task_id}/bucket",
                        json={"bucket_id": bucket_id},
                    )
                    logger.info(
                        f"[VikunjaClient] 任务 #{task_id} 已移动到 bucket_id={bucket_id}"
                    )
                except httpx.HTTPStatusError as e:
                    logger.warning(
                        f"[VikunjaClient] 移动任务 #{task_id} 到 bucket_id={bucket_id} 失败: "
                        f"{e.response.status_code} {e.response.text[:200]}"
                    )
                except httpx.RequestError as e:
                    logger.warning(
                        f"[VikunjaClient] 移动任务 #{task_id} 到 bucket 时网络异常: {e}"
                    )

            return result
        except httpx.HTTPStatusError as e:
            logger.error(f"[VikunjaClient] 创建任务失败，状态码: {e.response.status_code}")
            raise
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            raise

    async def get_best_match_bucket_id(self, project_id: int, user_input_stage: str) -> Optional[int]:
        """
        适配 Vikunja 新版 API：先获取项目下的看板视图 (View)，再获取该视图下的列 (Buckets)
        """
        client = self._ensure_client()
        try:
            # 1. 获取该项目的所有视图 (Views)
            views_resp = await client.get(f"{self._base_url}/projects/{project_id}/views")
            if views_resp.status_code != 200:
                logger.warning(
                    f"[VikunjaClient] 获取项目 {project_id} 的视图列表失败 (状态码: {views_resp.status_code})"
                )
                return None
            views = views_resp.json()

            if not views:
                logger.warning(f"[VikunjaClient] 项目 {project_id} 没有视图 (views)，返回 None")
                return None

            # 2. 找到"看板"视图 (Kanban View) 的 ID
            kanban_view_id = None
            for view in views:
                view_kind = view.get("view_kind", "")
                title = view.get("title", "")
                if "kanban" in str(view_kind).lower():
                    kanban_view_id = view.get("id")
                    logger.info(
                        f"[VikunjaClient] 找到看板视图: id={kanban_view_id}, title='{title}', view_kind={view_kind}"
                    )
                    break

            # 如果没找到显式的看板视图，拿默认的第一个视图兜底
            if not kanban_view_id:
                kanban_view_id = views[0].get("id")
                logger.info(
                    f"[VikunjaClient] 未找到显式看板视图，使用第一个视图兜底: id={kanban_view_id}, "
                    f"title='{views[0].get('title', '')}'"
                )

            # 3. 使用 View ID 获取该视图下的所有看板列 (Buckets)
            buckets_resp = await client.get(f"{self._base_url}/views/{kanban_view_id}/buckets")
            if buckets_resp.status_code != 200:
                logger.warning(
                    f"[VikunjaClient] 获取视图 {kanban_view_id} 的 bucket 列表失败 "
                    f"(状态码: {buckets_resp.status_code})"
                )
                return None

            buckets = buckets_resp.json()

        except httpx.RequestError as e:
            logger.warning(f"[VikunjaClient] 无法连接 Vikunja 服务获取视图/Bucket: {e}")
            return None
        except Exception as e:
            logger.warning(f"[VikunjaClient] 获取 Buckets 异常: {str(e)}")
            return None

        if not buckets:
            logger.warning(
                f"[VikunjaClient] 视图 {kanban_view_id} 没有 bucket（列），返回 None"
            )
            return None

        # debug: 打印当前 bucket 列表
        bucket_preview = [
            f"'{b.get('title')}'→{b.get('id')}" for b in buckets
        ]
        logger.info(
            f"[VikunjaClient] Bucket 列表 (视图 {kanban_view_id}): [{', '.join(bucket_preview)}]"
        )

        if not user_input_stage:
            chosen = buckets[0].get("id")
            logger.info(
                f"[VikunjaClient] user_input_stage 为空，取第一列: id={chosen}"
            )
            return chosen

        best_match_id = buckets[0].get("id")
        highest_score = 0.0
        logger.info(
            f"[VikunjaClient] 开始匹配 bucket: user_input_stage='{user_input_stage}'"
        )

        for bucket in buckets:
            bucket_title = bucket.get("title", "")
            score = difflib.SequenceMatcher(None, user_input_stage, bucket_title).ratio()
            # 增强规则：如果存在包含关系，大幅加分
            if user_input_stage in bucket_title or bucket_title in user_input_stage:
                score += 0.5
            logger.debug(
                f"  [Bucket] 对比 '{user_input_stage}' ↔ '{bucket_title}': score={score:.2f}"
            )
            if score > highest_score:
                highest_score = score
                best_match_id = bucket.get("id")

        logger.info(
            f"[VikunjaClient] Bucket 匹配完成: 最佳匹配 '{user_input_stage}' → "
            f"bucket_id={best_match_id} (score={highest_score:.2f})"
        )
        return best_match_id

    async def ensure_and_bind_labels(self, task_id: int, label_names: list[str]):
        """
        完全不硬编码任何标签！
        系统有这个标签就直接绑；如果没有，自动在后台帮用户创建一个新标签，然后再绑。
        """
        client = self._ensure_client()

        # 1. 获取全局已有标签 pool
        try:
            r = await client.get(f"{self._base_url}/labels")
            r.raise_for_status()
            existing_labels = r.json()
            existing_names = [el.get("title", "") for el in existing_labels]
            logger.info(
                f"[VikunjaClient] 获取标签列表成功，已有标签: {existing_names}"
            )
        except httpx.HTTPStatusError as e:
            logger.error(
                f"[VikunjaClient] 获取标签列表失败，状态码: {e.response.status_code} "
                f"响应内容: {e.response.text[:300]}"
            )
            return
        except httpx.RequestError as e:
            logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
            return

        for name in label_names:
            label_id = None
            # 检查是否已存在（忽略大小写）
            for el in existing_labels:
                if el.get("title", "").lower() == name.lower():
                    label_id = el.get("id")
                    logger.info(
                        f"[VikunjaClient] 标签 '{name}' 已存在，id={label_id}"
                    )
                    break

            # 2. 如果不存在，动态创建
            if not label_id:
                logger.info(f"[VikunjaClient] 标签 '{name}' 不存在，尝试创建...")
                try:
                    create_r = await client.put(
                        f"{self._base_url}/labels",
                        json={"title": name, "hex_color": "3e63dd"},
                    )
                    if create_r.status_code == 201:
                        label_id = create_r.json().get("id")
                        logger.info(
                            f"[VikunjaClient] 标签 '{name}' 创建成功，新 id={label_id}"
                        )
                    else:
                        logger.warning(
                            f"[VikunjaClient] 创建标签 '{name}' 返回状态码 {create_r.status_code} "
                            f"内容: {create_r.text[:200]}"
                        )
                except httpx.HTTPStatusError as e:
                    logger.error(f"[VikunjaClient] 创建标签 '{name}' 失败: {e.response.status_code}")
                    continue
                except httpx.RequestError as e:
                    logger.error(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")
                    continue

            # 3. 执行任务与标签的绑定
            if label_id:
                try:
                    r = await client.post(
                        f"{self._base_url}/tasks/{task_id}/labels",
                        json={"label_id": label_id},
                    )
                    logger.info(
                        f"[VikunjaClient] 绑定标签 '{name}' (id={label_id}) 到任务 #{task_id} 成功"
                    )
                except httpx.HTTPStatusError as e:
                    logger.warning(
                        f"[VikunjaClient] 绑定标签 '{name}' 到任务 #{task_id} 失败: "
                        f"{e.response.status_code} {e.response.text[:200]}"
                    )
                except httpx.RequestError as e:
                    logger.warning(f"[VikunjaClient] 无法连接 Vikunja 服务: {e}")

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
