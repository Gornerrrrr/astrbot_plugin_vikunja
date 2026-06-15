from __future__ import annotations

import time
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class PriorityEnum(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class TimeHorizonEnum(str, Enum):
    specified = "specified"
    this_week = "this_week"
    this_month = "this_month"
    this_quarter = "this_quarter"


class ConfirmActionEnum(str, Enum):
    commit = "commit"
    cancel = "cancel"


class TimeFilterEnum(str, Enum):
    all = "all"
    today = "today"
    this_week = "this_week"
    this_month = "this_month"


class StagedTask(BaseModel):
    user_id: str = Field(..., description="用户唯一标识，作为隔离 Key")
    title: str = Field(..., max_length=20, description="任务标题，最长 20 字")
    priority: PriorityEnum = Field(..., description="任务优先级")
    project_category: str = Field(default="", description="语义分类名，如 工作/生活/学习")
    time_horizon: TimeHorizonEnum = Field(default=TimeHorizonEnum.specified, description="时间标签")
    description: str = Field(default="", description="任务补充描述或截止时间")
    raw_text: str = Field(default="", description="用户原始输入文本")
    inferred_labels: List[str] = Field(default_factory=list, description="AI 动态提取的行业/技术关键词")
    inferred_stage: Optional[str] = Field(default=None, description="AI 动态提取的阶段关键词，如 测试/加工/设计")
    timestamp: float = Field(default_factory=time.time, frozen=True)


class QueryFilters(BaseModel):
    time_filter: TimeFilterEnum = Field(default=TimeFilterEnum.all, description="时间过滤器")
    project_name: str = Field(default="", description="项目名称（语义分类名）")
    keyword: str = Field(default="", description="关键字搜索")


StagedTask.model_rebuild()
QueryFilters.model_rebuild()
