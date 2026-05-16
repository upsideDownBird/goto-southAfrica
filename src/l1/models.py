"""L1数据层数据模型定义"""

from dataclasses import dataclass, field


@dataclass
class Node:
    """图节点"""
    id: str
    type: str          # "Place" | "Spot" | "Waypoint"
    name: str
    data: dict = field(default_factory=dict)


@dataclass
class Edge:
    """图边（道路）"""
    id: str
    from_id: str
    to_id: str
    data: dict = field(default_factory=dict)


@dataclass
class Path:
    """路径"""
    nodes: list = field(default_factory=list)   # list[Node]
    edges: list = field(default_factory=list)   # list[Edge]
    total_hours: float = 0.0
    total_km: float = 0.0
