from __future__ import annotations

from datetime import datetime, timedelta

from astrbot.api import logger

from .models import QueryFilters, TimeFilterEnum
from .project_router import ProjectRouter
from .vikunja_client import VikunjaClient


class QueryEngine:
    def __init__(self, client: VikunjaClient):
        self._client = client

    async def execute(self, filters: QueryFilters, project_router: ProjectRouter) -> str:
        project_id: int | None = None
        if filters.project_name:
            project_id = await project_router.resolve(filters.project_name)

        tasks: list[dict] = []
        if project_id is not None:
            try:
                tasks = await self._client.get_tasks(project_id)
            except Exception as e:
                logger.error(f"[QueryEngine] 获取项目 {project_id} 任务失败: {e}")
                return f"查询项目 '{filters.project_name}' 的任务失败，请检查 Vikunja 服务状态。"

        if filters.time_filter != TimeFilterEnum.all:
            tasks = self._filter_by_time(tasks, filters.time_filter)

        if filters.keyword:
            kw = filters.keyword.lower()
            tasks = [
                t for t in tasks
                if kw in (t.get("title", "") or "").lower()
                or kw in (t.get("description", "") or "").lower()
            ]

        return self._format_tasks(tasks, filters)

    @staticmethod
    def _filter_by_time(tasks: list[dict], time_filter: TimeFilterEnum) -> list[dict]:
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)

        if time_filter == TimeFilterEnum.today:
            start = today_start
            end = today_end
        elif time_filter == TimeFilterEnum.this_week:
            days_until_sunday = 6 - now.weekday()
            start = today_start
            end = (now + timedelta(days=days_until_sunday)).replace(
                hour=23, minute=59, second=59
            )
        elif time_filter == TimeFilterEnum.this_month:
            import calendar
            last_day = calendar.monthrange(now.year, now.month)[1]
            start = today_start
            end = now.replace(day=last_day, hour=23, minute=59, second=59)
        else:
            return tasks

        result = []
        for t in tasks:
            due_str = t.get("due_date")
            if not due_str:
                continue
            try:
                due_date = datetime.strptime(due_str, "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                try:
                    due_date = datetime.strptime(due_str, "%Y-%m-%d")
                except ValueError:
                    continue
            if start <= due_date <= end:
                result.append(t)

        return result

    @staticmethod
    def _format_tasks(tasks: list[dict], filters: QueryFilters) -> str:
        time_label = {
            TimeFilterEnum.all: "全部",
            TimeFilterEnum.today: "今日",
            TimeFilterEnum.this_week: "本周",
            TimeFilterEnum.this_month: "本月",
        }.get(filters.time_filter, "全部")

        parts = [f"📋 查询结果（时间：{time_label}"]
        if filters.project_name:
            parts[0] += f"，项目：{filters.project_name}"
        if filters.keyword:
            parts[0] += f"，关键字：{filters.keyword}"
        parts[0] += "）"

        if not tasks:
            parts.append("暂无匹配的任务。")
            return "\n".join(parts)

        for i, t in enumerate(tasks, 1):
            tid = t.get("id", "?")
            title = t.get("title", "无标题")
            due = t.get("due_date", "")
            desc = t.get("description", "")
            desc_snip = f" — {desc[:40]}" if desc else ""
            due_snip = f" ⏰ {due[:10]}" if due else ""
            parts.append(f"  {i}. [#{tid}] {title}{desc_snip}{due_snip}")

        parts.append(f"\n共 {len(tasks)} 项任务。")
        return "\n".join(parts)
