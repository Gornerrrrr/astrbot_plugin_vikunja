from __future__ import annotations

import difflib
from typing import Dict, List, Optional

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
        """从 Vikunja 拉取最新项目列表并缓存。附带完整 debug 日志。"""
        projects = await self._client.fetch_projects()
        self._cached_projects = {
            p.get("title", ""): p.get("id", 0) for p in projects if p.get("title")
        }
        count = len(self._cached_projects)
        if count == 0:
            logger.warning(
                f"[ProjectRouter] 刷新项目缓存后列表为空！请检查 Vikunja 服务或 API Token 是否有效"
            )
        else:
            names_repr = ", ".join(
                f"'{n}'→{i}" for n, i in self._cached_projects.items()
            )
            logger.info(
                f"[ProjectRouter] 已刷新项目缓存，共 {count} 个项目: [{names_repr}]"
            )

    async def resolve(self, project_category: str, title: str = "", description: str = "") -> int:
        """
        解析项目 ID，支持静态映射、精确匹配、子串包含、模糊算法以及文本关键词反向救场。
        返回 int 类型的项目 ID。
        """

        # ── 0. 缓存为空时自动补救 ──
        if not self._cached_projects:
            logger.warning(
                f"[ProjectRouter] 缓存为空，将自动刷新一次。当前传入的 project_category='{project_category}'"
            )
            await self.refresh()

        # 1. 兜底策略：如果 AI 没提供分类，先尝试从文本里捞一把
        if not project_category:
            pid = self._scan_text_for_project(f"{title} {description}")
            if pid:
                return pid
            return self._default_project_id

        # 2. 静态映射精确匹配
        if project_category in self._name_to_id:
            pid = self._name_to_id[project_category]
            logger.info(f"[ProjectRouter] 静态映射命中: {project_category} → {pid}")
            return pid

        # 3. 缓存精确匹配
        if project_category in self._cached_projects:
            pid = self._cached_projects[project_category]
            logger.info(f"[ProjectRouter] 缓存精确匹配: {project_category} → {pid}")
            return pid

        # 4. 子字符串包含匹配（防止 "FLUX400" 无法匹配 "FLUX400 & FLUX410"）
        logger.info(f"[ProjectRouter] 开始子字符串包含匹配: '{project_category}' ↔ 缓存项目列表...")
        for real_name, pid in self._cached_projects.items():
            a_lower = project_category.lower()
            b_lower = real_name.lower()
            matched = a_lower in b_lower or b_lower in a_lower
            logger.debug(
                f"  [Substr] 对比 '{project_category}' ↔ '{real_name}': "
                f"包含={matched}"
            )
            if matched:
                logger.info(
                    f"[ProjectRouter] 子字符串包含匹配成功: '{project_category}' → '{real_name}' ({pid})"
                )
                return pid

        # 5. 传统 difflib 模糊匹配
        if self._cached_projects:
            names = list(self._cached_projects.keys())
            matches = difflib.get_close_matches(project_category, names, n=1, cutoff=0.4)
            if matches:
                pid = self._cached_projects[matches[0]]
                logger.info(
                    f"[ProjectRouter] 模糊匹配: {project_category} → {matches[0]} ({pid})"
                )
                return pid
            else:
                logger.debug(
                    f"[ProjectRouter] difflib 模糊匹配未命中，候选名称: {names}"
                )

        # 6. ✨ 终极救场：如果 AI 提取了错误的分类（如 "软件"），但标题或描述里提到了真实的机器代号
        pid = self._scan_text_for_project(f"{title} {description}")
        if pid:
            return pid

        # 7. 彻底没办法，走默认兜底
        cache_snapshot = ", ".join(
            f"'{k}'={v}" for k, v in self._cached_projects.items()
        ) or "(空)"
        logger.warning(
            f"[ProjectRouter] ⚠️ 所有匹配策略均未命中，使用兜底项目 "
            f"'{self._default_category}'({self._default_project_id})\n"
            f"    project_category='{project_category}'\n"
            f"    title='{title}'\n"
            f"    description='{description}'\n"
            f"    缓存项目列表=[{cache_snapshot}]"
        )
        return self._default_project_id

    def _scan_text_for_project(self, text: str) -> Optional[int]:
        """
        扫描文本内容，利用真实项目名中的硬核关键词（如 FLUX400）进行反向拯救
        """
        if not text:
            logger.debug(f"[ProjectRouter][scan] 文本为空，跳过扫词")
            return None
        if not self._cached_projects:
            logger.debug(f"[ProjectRouter][scan] 缓存为空，跳过扫词")
            return None

        text_lower = text.lower()
        logger.info(
            f"[ProjectRouter][scan] 开始全文反向扫词, 文本='{text_lower[:80]}'"
        )

        for real_name, pid in self._cached_projects.items():
            # 将类似 "FLUX400 & FLUX410" 拆分为 ["flux400", "flux410"]
            raw_keywords = real_name.replace("&", " ").split()
            keywords = [k.strip().lower() for k in raw_keywords if len(k.strip()) > 2]
            logger.debug(
                f"  [scan] 项目 '{real_name}' → 关键词 {keywords}"
            )
            for kw in keywords:
                if kw in text_lower:
                    logger.info(
                        f"[ProjectRouter] 🚀 触发文本反向救场机制: 发现关键词 "
                        f"'{kw}' → 修正目标项目为 '{real_name}' ({pid})"
                    )
                    return pid

        logger.debug(f"[ProjectRouter][scan] 全文扫词结束，未匹配任何关键词")
        return None

    def get_all_category_names(self) -> List[str]:
        names = list(self._name_to_id.keys()) + list(self._cached_projects.keys())
        return list(dict.fromkeys(names))