from __future__ import annotations

import calendar
from datetime import datetime, timedelta

from .models import TimeHorizonEnum


class DeadlineCalculator:
    @staticmethod
    def calculate(
        time_horizon: TimeHorizonEnum, explicit_description: str = ""
    ) -> tuple:
        if time_horizon == TimeHorizonEnum.specified:
            return (explicit_description, explicit_description)

        now = datetime.now()
        if time_horizon == TimeHorizonEnum.this_week:
            end = DeadlineCalculator._end_of_week(now)
            label = "本周内截止（AI 评估：简单/紧急事件）"
        elif time_horizon == TimeHorizonEnum.this_month:
            end = DeadlineCalculator._end_of_month(now)
            label = "本月内截止（AI 评估：中期复杂项目）"
        elif time_horizon == TimeHorizonEnum.this_quarter:
            end = DeadlineCalculator._end_of_quarter(now)
            label = "本季度内截止（AI 评估：长线宏观规划）"
        else:
            return ("", "")

        due_date_iso = end.strftime("%Y-%m-%dT23:59:59Z")
        return (due_date_iso, label)

    @staticmethod
    def _end_of_week(dt: datetime) -> datetime:
        days_until_sunday = 6 - dt.weekday()
        if days_until_sunday < 0:
            days_until_sunday += 7
        return dt + timedelta(days=days_until_sunday)

    @staticmethod
    def _end_of_month(dt: datetime) -> datetime:
        last_day = calendar.monthrange(dt.year, dt.month)[1]
        return dt.replace(day=last_day)

    @staticmethod
    def _end_of_quarter(dt: datetime) -> datetime:
        current_quarter = (dt.month - 1) // 3
        quarter_end_month = current_quarter * 3 + 3
        last_day = calendar.monthrange(dt.year, quarter_end_month)[1]
        return dt.replace(month=quarter_end_month, day=last_day)