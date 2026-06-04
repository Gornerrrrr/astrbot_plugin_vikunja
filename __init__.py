"""
astrbot_plugin_vikunja — Vikunja 看板联动插件
通过自然语言将任务自动同步到 Vikunja 看板，支持 LLM Function Calling。
"""

from .main import VikunjaPlugin

# 显式导出，以便 AstrBot 框架能够动态加载
__all__ = ["VikunjaPlugin"]