"""
astrbot_plugin_vikunja — Vikunja 看板联动
通过自然语言将任务自动同步到 Vikunja 看板，支持 LLM Function Calling。

指令总览（前缀 /）：
  /todo <标题> [描述]        创建一条新的待办任务
  /tasks [项目ID]           查询指定项目下的任务列表
  /done <任务ID>             标记任务已完成
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

import requests

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register


@register(
    "astrbot_plugin_vikunja",
    "GoNull",
    "自动同步任务到 Vikunja 看板，支持 LLM Function Calling",
    "1.0.0",
)
class VikunjaPlugin(Star):
    """Vikunja 看板联动插件"""

    def __init__(self, context: Context, config: Optional[dict] = None):
        super().__init__(context)
        self.config: Dict[str, Any] = config or {}
        # 从 WebUI 配置中读取 Vikunja 连接信息
        self.api_url = (self.config.get("vikunja_api_url") or
                        "http://localhost:8080/api/v1").rstrip("/")
        self.token = self.config.get("vikunja_api_token") or ""
        self.default_project_id = self.config.get("default_project_id") or 1
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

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
        result = self._create_task(task_title, description)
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
        pid = int(project_id) if project_id else self.default_project_id
        result = self._list_tasks(pid)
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
        result = self._complete_task(task_id)
        yield event.plain_result(result)

    # ──────────────────────────────
    # LLM Function Calling 工具方法
    # 框架自动将 Docstring 解析为 JSON Schema 喂给大模型
    # ──────────────────────────────

    async def create_task(self, task_title: str, description: str = "",
                          project_id: Optional[int] = None) -> str:
        """
        在 Vikunja 项目管理工具中创建一条新的待办任务。
        当用户表达"记一个待办"、"帮我创建一个任务"等意图时调用此工具。

        Args:
            task_title (str): 核心任务标题，例如"完成 RS485 驱动测试"
            description (str): 任务的补充描述或截止时间信息，例如"明天下午之前完成"
            project_id (int): Vikunja 项目 ID，缺省时使用默认项目

        Returns:
            str: 创建结果的文本描述
        """
        pid = project_id if project_id else self.default_project_id
        return self._create_task(task_title, description, pid)

    async def list_tasks(self, project_id: Optional[int] = None) -> str:
        """
        查询 Vikunja 项目中所有未完成的任务列表。
        当用户想查看待办任务或询问"有哪些任务"时调用此工具。

        Args:
            project_id (int): Vikunja 项目 ID，缺省时使用默认项目

        Returns:
            str: 任务列表的文本描述
        """
        pid = project_id if project_id else self.default_project_id
        return self._list_tasks(pid)

    async def complete_task(self, task_id: int) -> str:
        """
        将 Vikunja 中指定的任务标记为已完成。
        当用户说"完成某个任务"、"标记任务 X 为完成"时调用此工具。

        Args:
            task_id (int): 要完成的 Vikunja 任务 ID

        Returns:
            str: 操作结果的文本描述
        """
        return self._complete_task(str(task_id))

    # ──────────────────────────────
    # 内部 API 调用封装
    # ──────────────────────────────

    def _create_task(self, title: str, description: str = "",
                     project_id: Optional[int] = None) -> str:
        pid = project_id if project_id else self.default_project_id
        url = f"{self.api_url}/projects/{pid}/tasks"
        payload = {
            "title": title,
            "description": description,
            "done": False,
        }

        try:
            # Vikunja 创建任务使用 PUT 请求
            response = requests.put(url, json=payload, headers=self.headers,
                                    timeout=15)

            if response.status_code in (200, 201):
                res_data = response.json()
                task_id = res_data.get("id", "未知")
                return (
                    f"🎯 【AI 自动排程】任务已成功同步至看板！\n"
                    f"项目 ID：{pid}\n"
                    f"任务名称：{title}\n"
                    f"任务 ID：{task_id}"
                )
            else:
                return (
                    f"❌ 看板后端返回异常状态码: {response.status_code}\n"
                    f"{response.text[:500]}"
                )

        except requests.RequestException as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {str(e)}"

    def _list_tasks(self, project_id: int) -> str:
        url = f"{self.api_url}/projects/{project_id}/tasks"
        params = {"done": "false"}

        try:
            response = requests.get(url, headers=self.headers,
                                    params=params, timeout=15)

            if response.status_code == 200:
                tasks = response.json()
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
            else:
                return (
                    f"❌ 查询任务列表失败，状态码: {response.status_code}\n"
                    f"{response.text[:500]}"
                )

        except requests.RequestException as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {str(e)}"

    def _complete_task(self, task_id: str) -> str:
        # Vikunja API：POST /api/v1/tasks/{task_id} 并设置 done=true
        url = f"{self.api_url}/tasks/{task_id}"
        payload = {"done": True}

        try:
            response = requests.post(url, json=payload, headers=self.headers,
                                     timeout=15)

            if response.status_code in (200, 201):
                return f"✅ 任务 #{task_id} 已标记为完成！"
            else:
                return (
                    f"❌ 标记任务 #{task_id} 完成失败，状态码: {response.status_code}\n"
                    f"{response.text[:500]}"
                )

        except requests.RequestException as e:
            return f"⚠️ 无法连接到本地 Vikunja 服务: {str(e)}"