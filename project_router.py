from __future__ import annotations

import difflib
from typing import Dict, List

from astrbot.api import logger

from .vikunja_client import VikunjaClient


class ProjectRouter:
    def __init__(
        self,
        client: VikunjaClient,
        mappings: Dict[str, int],
        default_category: str = "Inbox",
        default_project_id: int = 1,
    ):
        self._client = client
        self._name_to_id: Dict[str, int] = mappings or {}
        self._cached_projects: Dict[str, int] = {}
        self._default_category = default_category
        self._default_project_id = default_project_id

    async def refresh(self):
        projects = await self._client.fetch_projects()
        self._cached_projects = {
            p.get("title", ""): p.get("id", 0) for p in projects if p.get("title")
        }
        logger.info(f"[ProjectRouter] 已刷新项目缓存，共 {len(self._cached_projects)} 个项目")

    def resolve(self, project_category: str) -> int:
        if not project_category:
            return self._default_project_id

        if project_category in self._name_to_id:
            pid = self._name_to_id[project_category]
            logger.info(f"[ProjectRouter] 静态映射命中: {project_category} → {pid}")
            return pid

        if project_category in self._cached_projects:
            pid = self._cached_projects[project_category]
            logger.info(f"[ProjectRouter] 缓存精确匹配: {project_category} → {pid}")
            return pid

        if self._cached_projects:
            names = list(self._cached_projects.keys())
            matches = difflib.get_close_matches(project_category, names, n=1, cutoff=0.5)
            if matches:
                pid = self._cached_projects[matches[0]]
                logger.info(f"[ProjectRouter] 模糊匹配: {project_category} → {matches[0]} ({pid})")
                return pid

        logger.warning(
            f"[ProjectRouter] 未找到项目 '{project_category}'，使用兜底项目 "
            f"{self._default_category}({self._default_project_id})"
        )
        return self._default_project_id

    def get_all_category_names(self) -> List[str]:
        names = list(self._name_to_id.keys()) + list(self._cached_projects.keys())
        return list(dict.fromkeys(names))
