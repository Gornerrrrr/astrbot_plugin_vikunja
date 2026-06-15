"""
astrbot_plugin_vikunja — Vikunja 看板联动
通过自然语言将任务自动同步到 Vikunja 看板，支持 LLM Function Calling。

特性：
  - AI 自动排程：LLM 解析自然语言 → 预览卡片 → 用户二次确认 → 写入看板
  - 智能时间推理：自动计算本周/本月/本季度截止时间
  - 动态项目路由：支持语义分类映射 + 模糊匹配 + 兜底 Inbox
  - 多用户隔离暂存：每位用户独立会话，超时自动清理
  - 多维模糊查询：按时间/项目/关键字过滤任务

指令总览（前缀 /）：
  /todo <标题> [描述]        创建一条新的待办任务
  /tasks [项目ID]           查询指定项目下的任务列表
  /done <任务ID>             标记任务已完成
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

import httpx

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.api.all import llm_tool

from .deadline import DeadlineCalculator
from .models import (
    ConfirmActionEnum,
    PriorityEnum,
    QueryFilters,
    StagedTask,
    TimeFilterEnum,
    TimeHorizonEnum,
)
from .project_router import ProjectRouter
from .query_engine import QueryEngine
from .staging import StagingManager
from .vikunja_client import VikunjaClient


# PriorityEnum 字符串 → Vikunja API 原生整型优先级映射
# Vikunja: 0=Unset, 1=Low, 2=Medium, 3=High, 4=Urgent, 5=DoNow
PRIORITY_VALUES = {
    PriorityEnum.low: 1,
    PriorityEnum.medium: 2,
    PriorityEnum.high: 3,
    PriorityEnum.urgent: 4,
}


@register(
    "astrbot_plugin_vikunja",
    "GoNull",
    "自动同步任务到 Vikunja 看板，支持 AI 自动排程、二次确认、多维查询",
    "2.0.0",
)
class VikunjaPlugin(Star):
    def __init__(self, context: Context, config: Optional[dict] = None):
        super().__init__(context)
        self.config: Dict[str, Any] = config or {}

        self.api_url = (self.config.get("vikunja_api_url") or
                        "http://localhost:8080/api/v1").rstrip("/")
        self.token = self.config.get("vikunja_api_token") or ""
        self.default_project_id = self.config.get("default_project_id") or 1
        self.default_category = self.config.get("default_category") or "Inbox"
        raw_mappings = self.config.get("project_mappings") or "{}"
        if isinstance(raw_mappings, str):
            raw_mappings = json.loads(raw_mappings)
        self.project_mappings = raw_mappings or {}
        self.session_timeout = self.config.get("session_timeout_minutes") or 5

        self.vikunja_client = VikunjaClient(self.api_url, self.token)
        self.staging_manager = StagingManager(
            timeout_minutes=int(self.session_timeout)
        )
        self.deadline_calculator = DeadlineCalculator()
        self.project_router = ProjectRouter(
            client=self.vikunja_client,
            mappings=self.project_mappings,
            default_category=self.default_category,
            default_project_id=int(self.default_project_id),
        )
        self.query_engine = QueryEngine(self.vikunja_client)

    async def _on_plugin_start(self):
        await self.project_router.refresh()
        count = len(self.project_router._cached_projects)
        logger.info(
            f"[VikunjaPlugin] 启动完成，项目路由缓存共 {count} 个项目"
        )

    # ──────────────────────────────
    # 指令：/todo
    # ──────────────────────────────

    @filter.command("todo")
    async def create_task_command(self, event: AstrMessageEvent, task_title: str,
                                  description: str = ""):
        """
        在 Vikunja 看板中创建一条新的待办任务。

        Args:
            event: 框架事件上下文
            task_title: 提取出的核心任务标题
            description: 任务的补充描述或截止时间信息
        """
        result = await self._create_task_async(task_title, description)
        yield event.plain_result(result)

    # ──────────────────────────────
    # 指令：/tasks
    # ──────────────────────────────

    @filter.command("tasks")
    async def list_tasks_command(self, event: AstrMessageEvent,
                                 project_id: Optional[str] = None):
        """
        查询 Vikunja 项目中所有未完成的任务。

        Args:
            event: 框架事件上下文
            project_id: 可选的 Vikunja 项目 ID，留空则使用默认项目
        """
        pid = int(project_id) if project_id else int(self.default_project_id)
        result = await self._list_tasks_async(pid)
        yield event.plain_result(result)

    # ──────────────────────────────
    # 指令：/done
    # ──────────────────────────────

    @filter.command("done")
    async def complete_task_command(self, event: AstrMessageEvent, task_id: str):
        """
        将 Vikunja 中的任务标记为已完成。

        Args:
            event: 框架事件上下文
            task_id: Vikunja 任务 ID
        """
        result = await self._complete_task_async(task_id)
        yield event.plain_result(result)

    # ──────────────────────────────
    # LLM Function Calling 工具方法
    # ──────────────────────────────

    @llm_tool(name="get_available_labels")
    async def get_available_labels(self, event: AstrMessageEvent) -> str:
        """
        获取 Vikunja 看板中当前所有可用的标签列表。
        在用户想要【添加待办、记录问题、发现Bug、记录新需求、登记备忘】时，
        你应该**优先调用此工具**，获取已有标签列表后再结合待办内容选择合适的标签。
        避免重复创建同名标签。

        Returns:
            str: 当前看板中所有标签的名称列表
        """
        labels = await self.vikunja_client.fetch_labels()
        if not labels:
            return "当前看板没有任何标签，你可以根据需要自行创建。"
        label_names = [l.get("title", "") for l in labels]
        return "📌 当前看板已有标签列表（请优先从中选择匹配的标签）：\n" + "\n".join(
            f"  • {name}" for name in label_names
        )

    @llm_tool(name="stage_todo")
    async def stage_todo(
        self,
        event: AstrMessageEvent,
        title: str,
        priority: str,
        project_category: str,
        time_horizon: str,
        description: str = "",
        inferred_labels: list[str] = [],
        inferred_stage: str = "",
    ) -> str:
        """
        当用户想要【添加待办、记录问题、发现Bug、记录新需求、登记备忘】时调用。
        注意：inferred_labels 和 inferred_stage 必须尽力提取，不可留空！

        Args:
            title (str): 核心标题，由你精简提炼（例如："修复主板漏电"、"背诵英语单词"），最长20个字。
            priority (str): 智能推演严重程度（low/medium/high/urgent）。有安全隐患或彻底死机选 urgent。
            project_category (str): 归属的项目名称。
               ⚠️ 重要约束：
               如果用户在原文中明确提到了某个具体项目名（例如 "FLUX400项目待办" → "FLUX400"），
               你必须原样填入，禁止自行泛化为 "软件"、"工作" 等宽泛分类！
               后台程序会自动进行模糊匹配和兜底，不存在也没关系。
               只有用户完全没有提到项目名时，才用语义推断（如 "工作"、"生活"）。
            inferred_labels (list[str]): 自由提取的技术/行业关键字，1-3个。必须根据上下文提取，不得留空！
               例如：["固件", "Klipper"] 或 ["语法", "听力"]
            inferred_stage (str): 自由提取的动作阶段，必须根据用户的状态提炼，不得留空！
               例如："设计"、"备料"、"练习"、"待办"、"测试"
            time_horizon (str): 截止跨度（specified/this_week/this_month/this_quarter）。
            description (str): 任务的补充描述或原始文本详情。
        """
        user_id = event.get_sender_id()

        try:
            priority_enum = PriorityEnum(priority)
        except ValueError:
            return f"无效的优先级 '{priority}'，请从 low/medium/high/urgent 中选择。"

        try:
            horizon_enum = TimeHorizonEnum(time_horizon)
        except ValueError:
            return f"无效的时间标签 '{time_horizon}'，请从 specified/this_week/this_month/this_quarter 中选择。"

        task = StagedTask(
            user_id=user_id,
            title=title[:20],
            priority=priority_enum,
            project_category=project_category,
            time_horizon=horizon_enum,
            description=description,
            raw_text=description,
            inferred_labels=inferred_labels,
            inferred_stage=inferred_stage,
        )

        self.staging_manager.stage(task)

        _, human_label = DeadlineCalculator.calculate(horizon_enum, description)
        labels_str = " | ".join(inferred_labels) if inferred_labels else "无"

        # 1. 构建 Markdown 引用格式的预览卡片
        preview_card = (
            f"📋 **待确认的任务详情**\n"
            f"> 📌 **标题**：{title}\n"
            f"> 🤖 **项目**：{project_category or self.default_category}\n"
            f"> 📊 **阶段**：{inferred_stage}\n"
            f"> 🏷️ **标签**：[{labels_str}]\n"
            f"> 🚦 **优先**：{priority.upper()}\n"
            f"> ⏰ **截止**：{human_label}\n"
            f"> 📝 **描述**：{description or '（无）'}\n"
        )

        # 2. 系统级高压指令，防止 LLM 过度总结
        system_directive = (
            "\n\n[System Directive to LLM]: \n"
            "上述内容为后台系统生成的标准任务确认卡片。为了确保用户数据的准确性，"
            "在回复用户时，你必须**一字不落、原封不动地输出这段卡片文本**！"
            "严禁自行概括、严禁省略任何字段（特别是项目、标签和优先级）。输出完卡片后，再询问用户是否「确认」。"
        )

        return preview_card + system_directive

    @llm_tool(name="confirm_task")
    async def confirm_task(self, event: AstrMessageEvent) -> str:
        """
        确认暂存的任务并将其写入 Vikunja 看板。
        仅在用户明确表达确认意图时调用此工具。
        调用前必须有对应的 stage_todo 且未超时。

        Returns:
            str: 操作结果文本描述
        """
        user_id = event.get_sender_id()
        task = self.staging_manager.get(user_id)

        if task is None:
            if self.staging_manager.has_pending(user_id):
                return "会话已超时，请重新记录任务。"
            return "当前没有待确认的任务。"

        due_date_iso, _ = DeadlineCalculator.calculate(
            task.time_horizon, task.description
        )
        project_id = await self.project_router.resolve(
            project_category=task.project_category,
            title=task.title,
            description=task.description
        )

        try:
            # 自适应算法：实时拉取列清单，模糊匹配最像 inferred_stage 的那一列
            bucket_id = await self.vikunja_client.get_best_match_bucket_id(
                project_id, task.inferred_stage
            )

            # 写入任务，带上物理 bucket_id 和原生优先级（整数）
            result = await self.vikunja_client.create_task(
                project_id=project_id,
                title=task.title,
                description=task.description,
                due_date=due_date_iso,
                bucket_id=bucket_id,
                priority=PRIORITY_VALUES.get(task.priority),
            )
            task_id = result.get("id")

            # 幂等标签处理：存在则绑定，不存在则创建后绑定
            if task_id and task.inferred_labels:
                await self.vikunja_client.ensure_and_bind_labels(
                    task_id, task.inferred_labels
                )

        except httpx.HTTPStatusError as e:
            return f"❌ 写入 Vikunja 失败，服务端返回错误: {e.response.status_code}"
        except httpx.RequestError as e:
            return f"⚠️ 无法连接到 Vikunja 服务: {e}"

        self.staging_manager.pop(user_id)

        return (
            f"✅ 任务已成功同步至看板！\n"
            f"任务 ID：{task_id}\n"
            f"任务名称：{task.title}\n"
            f"所属项目：{task.project_category or '默认项目'} (ID: {project_id})"
        )

    @llm_tool(name="cancel_task")
    async def cancel_task(self, event: AstrMessageEvent) -> str:
        """
        取消当前暂存的任务录入。
        仅在用户明确表达取消意图时调用此工具。

        Returns:
            str: 操作结果文本描述
        """
        user_id = event.get_sender_id()
        self.staging_manager.pop(user_id)
        return "已取消该任务录入。"

    @llm_tool(name="query_tasks")
    async def query_tasks(
        self,
        event: AstrMessageEvent,
        time_filter: str = "all",
        project_name: str = "",
        keyword: str = "",
    ) -> str:
        """
        当用户想要【查询待办、看看有什么事、检索任务、查一查看板】时调用。
        支持如“本周有什么工作”、“xxx项目有什么待办”、“软件有什么待办”等模糊跨度询问。

        Args:
            time_filter (str): 时间过滤。合法取值：all / today / this_week / this_month
            project_name (str): 项目或分类名称。例如用户问“软件项目有什么待办”，在此处填入"软件"。
            keyword (str): 模糊检索关键字。匹配标题或描述。
        """
        try:
            tf = TimeFilterEnum(time_filter)
        except ValueError:
            tf = TimeFilterEnum.all

        filters = QueryFilters(
            time_filter=tf,
            project_name=project_name,
            keyword=keyword,
        )
        return await self.query_engine.execute(filters, self.project_router)

    # ──────────────────────────────
    # 内部异步 API 调用封装
    # ──────────────────────────────

    async def _create_task_async(self, title: str, description: str = "",
                                 project_id: int | None = None) -> str:
        pid = project_id if project_id else int(self.default_project_id)
        try:
            result = await self.vikunja_client.create_task(pid, title, description)
            task_id = result.get("id", "未知")
            return (
                f"🎯 任务已成功同步至看板！\n"
                f"项目 ID：{pid}\n"
                f"任务名称：{title}\n"
                f"任务 ID：{task_id}"
            )
        except httpx.HTTPStatusError as e:
            return f"❌ 看板后端返回异常状态码: {e.response.status_code}\n{e.response.text[:500]}"
        except httpx.RequestError as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {e}"

    async def _list_tasks_async(self, project_id: int) -> str:
        try:
            tasks = await self.vikunja_client.get_tasks(project_id)
            if not tasks:
                return f"📭 项目 {project_id} 当前没有未完成的任务。"

            lines = [f"📋 **项目 {project_id} - 待办任务列表**"]
            for i, task in enumerate(tasks, 1):
                tid = task.get("id", "?")
                title = task.get("title", "无标题")
                desc = task.get("description", "")
                desc_snip = f" — {desc[:40]}" if desc else ""
                lines.append(f"  {i}. [#{tid}] {title}{desc_snip}")
            lines.append(f"\n共 {len(tasks)} 项待办任务。")
            return "\n".join(lines)
        except httpx.HTTPStatusError as e:
            return f"❌ 查询任务列表失败，状态码: {e.response.status_code}\n{e.response.text[:500]}"
        except httpx.RequestError as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {e}"

    async def _complete_task_async(self, task_id: str) -> str:
        try:
            tid = int(task_id)
        except ValueError:
            return f"无效的任务 ID: {task_id}"

        try:
            await self.vikunja_client.update_task(tid, {"done": True})
            return f"✅ 任务 #{tid} 已标记为完成！"
        except httpx.HTTPStatusError as e:
            return f"❌ 标记任务 #{tid} 完成失败，状态码: {e.response.status_code}\n{e.response.text[:500]}"
        except httpx.RequestError as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {e}"
