"""L2计算引擎层数据模型定义"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class AltitudeRisk(str, Enum):
    """海拔风险等级"""
    LOW = "低"        # < 3000m
    MEDIUM = "中"     # 3000-4000m
    HIGH = "高"       # 4000-5000m
    EXTREME = "极高"  # > 5000m


class Preference(str, Enum):
    """用户偏好"""
    SCENIC = "scenic"       # 风景优先
    COMFORT = "comfort"     # 舒适优先
    ADVENTURE = "adventure" # 冒险优先


@dataclass
class QueryRequest:
    """L3层发送的结构化查询请求"""
    start: str                                          # 起点节点id
    end: Optional[str] = None                           # 终点节点id（环线时为None）
    days: Optional[int] = None                          # 天数
    preference: Preference = Preference.SCENIC          # 偏好
    must_include: dict = field(default_factory=dict)    # 必须包含的条件
    constraints: dict = field(default_factory=dict)     # 约束条件


@dataclass
class DailyPlan:
    """单日行程"""
    day: int                           # 第几天
    nodes: list = field(default_factory=list)          # 当日节点id列表
    hours: float = 0.0                 # 当日时长
    km: float = 0.0                    # 当日距离
    overnight_place: str = ""          # 住宿城镇id
    spots_visited: list = field(default_factory=list)  # 游览的景点
    edges: list = field(default_factory=list)          # 边id列表


@dataclass
class RouteResult:
    """路线方案结果"""
    route_id: str                                    # 路线id
    nodes: list = field(default_factory=list)        # 节点id列表
    total_score: float = 0.0                         # 综合评分
    total_hours: float = 0.0                         # 总时长
    total_km: float = 0.0                            # 总距离
    daily_plans: list = field(default_factory=list)  # 每日行程
    summary: str = ""                                # 文字摘要
    included_spots: list = field(default_factory=list)  # 包含的景点
    max_altitude_risk: str = "低"                    # 最高海拔风险


# ============ 增强响应模型 ============

@dataclass
class RoadGradeBreakdown:
    """道路等级分布"""
    highway_km: float = 0.0          # 高速
    national_road_km: float = 0.0    # 国道
    provincial_road_km: float = 0.0  # 省道
    rural_road_km: float = 0.0       # 乡道


@dataclass
class ElevationInfo:
    """海拔信息"""
    min_altitude: float = 0.0
    max_altitude: float = 0.0
    avg_altitude: float = 0.0


@dataclass
class PassInfo:
    """垭口信息"""
    name: str = ""
    altitude: float = 0.0
    altitude_risk: str = "低"


@dataclass
class SpotDetail:
    """景点详情"""
    name: str = ""
    category: list = field(default_factory=list)
    altitude: float = 0.0


@dataclass
class DayDetail:
    """单日行程详情"""
    day: int = 0
    start_place: str = ""            # 中文名
    end_place: str = ""              # 中文名
    nodes: list = field(default_factory=list)
    hours: float = 0.0
    km: float = 0.0
    overnight_place: str = ""        # 中文名
    spots_visited: list = field(default_factory=list)
    road_breakdown: RoadGradeBreakdown = field(default_factory=RoadGradeBreakdown)
    elevation: ElevationInfo = field(default_factory=ElevationInfo)
    passes: list = field(default_factory=list)       # list[PassInfo]
    max_altitude: float = 0.0
    max_altitude_point: str = ""


@dataclass
class RouteResponse:
    """增强路线响应"""
    route_id: str = ""
    total_days: int = 0
    total_km: float = 0.0
    total_hours: float = 0.0
    town_count: int = 0
    road_breakdown: RoadGradeBreakdown = field(default_factory=RoadGradeBreakdown)
    elevation: ElevationInfo = field(default_factory=ElevationInfo)
    passes: list = field(default_factory=list)       # list[PassInfo]
    daily_plans: list = field(default_factory=list)   # list[DayDetail]
    included_spots: list = field(default_factory=list)
    max_altitude_risk: str = "低"
    total_score: float = 0.0
    nodes: list = field(default_factory=list)
