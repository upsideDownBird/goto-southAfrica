"""对话状态管理"""

from dataclasses import dataclass, field
from enum import Enum

from ..l2.models import RouteResult


class Phase(str, Enum):
    COLLECTING = "collecting"
    PLANNING = "planning"
    PRESENTING = "presenting"
    ITERATING = "iterating"
    CONFIRMED = "confirmed"


@dataclass
class ConversationState:
    """对话状态"""

    phase: Phase = Phase.COLLECTING

    # 已收集的信息
    start: str | None = None
    start_name: str | None = None
    end: str | None = None
    end_name: str | None = None
    days: int | None = None
    preference: str = "scenic"
    must_include: dict = field(default_factory=dict)
    constraints: dict = field(default_factory=dict)

    # 当前方案
    current_results: list[RouteResult] = field(default_factory=list)
    current_query: dict = field(default_factory=dict)

    # 最近一次路线规划结果
    last_route_data: list = field(default_factory=list)

    # 对话历史
    messages: list[dict] = field(default_factory=list)

    def update_from_plan(self, plan_params: dict):
        """从 plan_route 工具参数更新状态"""
        if plan_params.get("start"):
            self.start_name = plan_params["start"]
        if plan_params.get("end"):
            self.end_name = plan_params["end"]
        if plan_params.get("days") is not None:
            self.days = plan_params["days"]
        if plan_params.get("preference"):
            self.preference = plan_params["preference"]
        if plan_params.get("must_include_categories"):
            self.must_include["category"] = plan_params["must_include_categories"]

        # 更新 constraints
        if plan_params.get("altitude_risk"):
            self.constraints["altitude_risk"] = plan_params["altitude_risk"]
        if plan_params.get("road_grade"):
            self.constraints["road_grade"] = plan_params["road_grade"]

        # 保存完整查询参数
        self.current_query = plan_params

    def update_from_search(self, tool_name: str, result: list[dict]):
        """从搜索工具结果更新状态"""
        if tool_name == "search_places" and result:
            # 如果只有一个候选，自动选择
            if len(result) == 1:
                self.start = result[0]["id"]
                self.start_name = result[0]["name"]

    def get_summary(self) -> dict:
        """获取当前状态摘要"""
        return {
            "phase": self.phase.value,
            "start": self.start_name or "未确定",
            "end": self.end_name or "未确定",
            "days": self.days or "未确定",
            "preference": self.preference,
            "must_include": self.must_include,
            "constraints": self.constraints,
        }
