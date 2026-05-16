# 川西旅游图谱 — 设计文档

## 1. 概述

### 1.1 项目目标

构建一个川西（四川西部）地区的旅游路线图谱，基于本体论思想对地理实体及其关系建模。最终通过 LLM 理解用户自然语言需求，在图谱中进行结构化查询，为用户推荐个性化旅游路线。

### 1.2 核心场景

- "从泸定到康定，想路过雪山和草原，海拔不能太高"
- "三天时间，成都出发，要有雪山和温泉，住的地方要方便，最后回成都"
- "带老人小孩，有什么轻松的路线推荐"

---

## 2. 三层架构

```
┌─────────────────────────────────────────────────────────┐
│                  L3: LLM 交互层                          │
│                                                         │
│  输入: 用户自然语言                                      │
│  输出: 自然语言回复                                      │
│  职责: 意图解析、查询翻译、结果汇总、多轮对话             │
├─────────────────────────────────────────────────────────┤
│                  L2: 计算引擎层                          │
│                                                         │
│  输入: 结构化查询请求                                    │
│  输出: 排序后的路线方案列表                              │
│  职责: 路径搜索、约束过滤、评分排序、行程规划             │
├─────────────────────────────────────────────────────────┤
│                  L1: 数据本体层                          │
│                                                         │
│  输入: 实例数据（城市、景点、垭口、道路）                 │
│  输出: 结构化图数据                                      │
│  职责: 数据定义、存储、查询、维护                        │
└─────────────────────────────────────────────────────────┘
```

### 2.1 各层职责边界

| 层 | 输入 | 输出 | 不关心 |
|----|------|------|--------|
| L1 数据层 | 实例数据 | 结构化图 | 用户意图、推荐逻辑 |
| L2 引擎层 | 结构化查询请求 | 路线方案列表 | 用户语言、数据存储方式 |
| L3 交互层 | 自然语言 | 自然语言 | 图遍历算法、数据结构 |

### 2.2 层间接口

**L1 → L2：数据访问接口**

L2 通过 DataLayer 类调用 L1，获取节点、边、路径等数据。

**L2 → L3：查询/响应接口**

L3 向 L2 发送结构化查询请求，L2 返回排序后的路线方案。

```json
// L3 → L2 请求
{
  "start": "泸定",
  "end": "康定",
  "must_include": { "category": ["雪山", "草原"] },
  "constraints": { "altitude_risk": ["低", "中"] },
  "days": 3,
  "preference": "scenic"
}

// L2 → L3 响应
{
  "routes": [
    {
      "nodes": ["place_luding", "spot_xxx", "waypoint_xxx", "place_kangding"],
      "total_score": 8.5,
      "total_hours": 26.0,
      "total_km": 180.0,
      "summary": "经泸定桥→翻越垭口→塔公草原→康定，沿途风景绝佳"
    }
  ]
}
```

---

## 3. L1 数据层设计

### 3.1 技术选型

| 组件 | 选型 | 理由 |
|------|------|------|
| 数据存储 | JSON 文件 | 数据量小（节点 < 500，边 < 500），可读性强，Git 可追踪 |
| 图计算 | NetworkX | Python 原生图库，路径算法齐全，零外部依赖 |
| 运行时 | 内存加载 | 启动时一次性读入 JSON 构建 DiGraph，查询在内存完成 |

### 3.2 本体定义

#### 3.2.1 节点类型

**Place（城镇）**

| 属性 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | string | 是 | 唯一标识，格式 `place_{拼音}` |
| name | string | 是 | 中文名称 |
| level | enum | 是 | 省会 / 地级市 / 县城 / 乡镇 / 村落 |
| avg_altitude | int | 是 | 平均海拔（米） |
| altitude_risk | enum | 是 | 低 / 中 / 高 / 极高 |
| has_accommodation | bool | 是 | 有住宿 |
| has_fuel | bool | 是 | 有加油站 |
| has_hospital | bool | 是 | 有医疗 |
| lat | float | 是 | 纬度 |
| lng | float | 是 | 经度 |

**Spot（景点）**

| 属性 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | string | 是 | 唯一标识，格式 `spot_{拼音}` |
| name | string | 是 | 中文名称 |
| category | enum[] | 是 | 至少一个值，见枚举定义 |
| altitude | int | 是 | 海拔（米） |
| altitude_risk | enum | 是 | 低 / 中 / 高 / 极高 |
| scenic_score | int | 是 | 风景评分 1-10 |
| visit_hours | float | 是 | 建议游玩时长（小时） |
| ticket_price | int | 是 | 门票（元），0 表示免费 |
| best_season | string | 是 | 最佳季节，如 "5-10月" |
| access_difficulty | enum | 是 | 轻松 / 一般 / 较难 / 极限 |
| near_place | string | 是 | 归属城镇/节点 id，如 "place_kangding"。表示景点入口最近的主路节点 |
| lat | float | 是 | 纬度 |
| lng | float | 是 | 经度 |

**Waypoint（垭口/路标）**

| 属性 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | string | 是 | 唯一标识，格式 `waypoint_{拼音}` |
| name | string | 是 | 中文名称 |
| type | enum | 是 | 垭口 / 隧道 / 大桥 / 观景台 / 岔路口 |
| altitude | int | 是 | 海拔（米） |
| altitude_risk | enum | 是 | 低 / 中 / 高 / 极高 |
| road_condition | enum | 是 | 良好 / 一般 / 较差 / 越野 |
| season_restriction | int[] | 否 | 禁行月份，如 [11,12,1,2,3,4]，空数组 [] 表示全年通行 |
| lat | float | 是 | 纬度 |
| lng | float | 是 | 经度 |

#### 3.2.2 边类型

**Road（道路）**

| 属性 | 类型 | 必填 | 说明 |
|------|------|------|------|
| id | string | 是 | 唯一标识，格式 `road_{from}_{to}` |
| from_id | string | 是 | 起点节点 id |
| to_id | string | 是 | 终点节点 id |
| grade | enum | 是 | 高速 / 国省道 / 县乡道 / 小路 |
| distance_km | float | 是 | 长度（公里） |
| duration_hr | float | 是 | 基准通行时间（小时） |
| scenic_score | int | 是 | 沿途风景 1-10 |
| is_branch | bool | 是 | 是否为景点支路（详见 3.2.4） |
| season_open | int[] | 是 | 可通行月份，如 [1,2,3,4,5,6,7,8,9,10,11,12]（全年）或 [5,6,7,8,9,10] |

Road 为有向边。A→B 与 B→A 分别存储，因上山/下山耗时不同。

#### 3.2.3 枚举值定义

```json
{
  "place_level": ["省会", "地级市", "县城", "乡镇", "村落"],
  "altitude_risk": ["低", "中", "高", "极高"],
  "altitude_risk_rule": {
    "低": "< 3000m",
    "中": "3000-4000m",
    "高": "4000-5000m",
    "极高": "> 5000m"
  },
  "month_range": {
    "format": "int[]，取值 1-12",
    "examples": {
      "全年通行": [1,2,3,4,5,6,7,8,9,10,11,12],
      "5-10月通行": [5,6,7,8,9,10],
      "冬季禁行(11-次年4月)": [11,12,1,2,3,4]
    }
  },
  "spot_category": [
    "雪山", "草原", "湖泊", "峡谷", "森林", "温泉", "花海",
    "冰川", "河流", "古镇", "寺庙", "碉楼", "牧场", "观景台",
    "湿地", "石林", "野生动物", "星空营地"
  ],
  "access_difficulty": ["轻松", "一般", "较难", "极限"],
  "waypoint_type": ["垭口", "隧道", "大桥", "观景台", "岔路口"],
  "road_condition": ["良好", "一般", "较差", "越野"],
  "road_grade": ["高速", "国省道", "县乡道", "小路"],
  "user_preference": ["scenic", "comfort", "adventure"]
}
```

#### 3.2.4 景点接入拓扑

景点（Spot）通常不在主干道上，需要从主路"绕进去"再折返。设计方案如下：

**主干路 vs 支路**

| 类型 | is_branch | 特征 | 示例 |
|------|-----------|------|------|
| 主干路 | false | 连接 Place / Waypoint，构成路径骨架 | 康定 → 折多山垭口 |
| 支路 | true | 从主路节点通往 Spot，通常是往返路段 | 康定 → 木格措 |

**拓扑规则**

1. 支路的 `from_id` 必须是 Place 或 Waypoint（主路节点），`to_id` 必须是 Spot。
2. Spot 通过 `near_place` 属性声明其接入点（主路节点 id）。
3. 每个支路 Spot 应有往返两条 Road 边（主干节点 → Spot，Spot → 主干节点），因为上山/下山耗时可能不同。
4. 路径搜索时，主干路连续通行，支路需要额外计算"绕行成本"（往返耗时）。

**绕行成本计算**

```
从 A 经 B 到 C 的路径中，如果用户想游览 Spot S（接入点为 B）：
  实际成本 = A→B 主干路耗时 + B→S 支路耗时 + S→B 返程耗时 + B→C 主干路耗时
```

**数据示例**

```
主干路: 康定 ──(国省道)──→ 折多山垭口
支路:   康定 ──(县乡道, is_branch=true)──→ 木格措(景点)
        木格措 ──(县乡道, is_branch=true)──→ 康定
```

**对 L2 的意义**

- `find_paths` 只在主干路（`is_branch=false`）上搜索骨架路径，保证连通性。
- 找到骨架路径后，检查沿途节点的支路 Spot 是否满足 `must_include` 约束。
- 如需绕行，将支路往返耗时累加到路径总耗时中。

---

### 3.3 数据文件结构

```
data/
├── ontology.json      # 本体定义（枚举值、属性约束、校验规则）
├── places.json        # Place 节点列表
├── spots.json         # Spot 节点列表
├── waypoints.json     # Waypoint 节点列表
├── roads.json         # Road 边列表
└── name_index.json    # 名称 → {id, type} 映射
```

#### 3.3.1 places.json 示例

```json
[
  {
    "id": "place_kangding",
    "name": "康定",
    "level": "县级市",
    "avg_altitude": 2560,
    "altitude_risk": "低",
    "has_accommodation": true,
    "has_fuel": true,
    "has_hospital": true,
    "lat": 30.0554,
    "lng": 101.9577
  }
]
```

#### 3.3.2 spots.json 示例

```json
[
  {
    "id": "spot_hailuogou",
    "name": "海螺沟",
    "category": ["冰川", "温泉", "森林"],
    "altitude": 2850,
    "altitude_risk": "低",
    "scenic_score": 9,
    "visit_hours": 6.0,
    "ticket_price": 90,
    "best_season": "10-次年4月",
    "access_difficulty": "一般",
    "near_place": "place_luding",
    "lat": 29.5712,
    "lng": 102.0133
  }
]
```

#### 3.3.3 waypoints.json 示例

```json
[
  {
    "id": "waypoint_zheduoshan",
    "name": "折多山垭口",
    "type": "垭口",
    "altitude": 4298,
    "altitude_risk": "高",
    "road_condition": "一般",
    "season_restriction": [],
    "lat": 30.0554,
    "lng": 101.8665
  }
]
```

#### 3.3.4 roads.json 示例

```json
[
  {
    "id": "road_kangding_zheduoshan",
    "from_id": "place_kangding",
    "to_id": "waypoint_zheduoshan",
    "grade": "国省道",
    "distance_km": 25.0,
    "duration_hr": 1.0,
    "scenic_score": 8,
    "is_branch": false,
    "season_open": [1,2,3,4,5,6,7,8,9,10,11,12]
  },
  {
    "id": "road_zheduoshan_kangding",
    "from_id": "waypoint_zheduoshan",
    "to_id": "place_kangding",
    "grade": "国省道",
    "distance_km": 25.0,
    "duration_hr": 0.7,
    "scenic_score": 7,
    "is_branch": false,
    "season_open": [1,2,3,4,5,6,7,8,9,10,11,12]
  }
]
```

#### 3.3.5 name_index.json 示例

```json
{
  "康定": { "id": "place_kangding", "type": "Place" },
  "泸定": { "id": "place_luding", "type": "Place" },
  "折多山": { "id": "waypoint_zheduoshan", "type": "Waypoint" },
  "折多山垭口": { "id": "waypoint_zheduoshan", "type": "Waypoint" },
  "海螺沟": { "id": "spot_hailuogou", "type": "Spot" }
}
```

> 一个节点可以有多个名称别名，都指向同一个 id。供 L3 识别用户提到的地名。

---

### 3.4 运行时加载流程

```
启动
  │
  ├─ 1. 读取 ontology.json → 校验规则
  │
  ├─ 2. 读取 places.json, spots.json, waypoints.json → 节点字典
  │
  ├─ 3. 读取 roads.json → 边列表
  │
  ├─ 4. 构建 NetworkX DiGraph
  │       G.add_node(id, **node_data)
  │       G.add_edge(from_id, to_id, **road_data)
  │
  ├─ 5. 读取 name_index.json → 名称映射表
  │
  └─ 6. DataLayer 实例就绪，可接受查询
```

### 3.5 DataLayer 接口定义

```python
from dataclasses import dataclass

@dataclass
class Node:
    id: str
    type: str          # "Place" | "Spot" | "Waypoint"
    name: str
    data: dict         # 完整属性

@dataclass
class Edge:
    id: str
    from_id: str
    to_id: str
    data: dict         # 完整属性

@dataclass
class Path:
    nodes: list[Node]
    edges: list[Edge]
    total_hours: float
    total_km: float

class DataLayer:

    def __init__(self, data_dir: str):
        """
        初始化：加载所有 JSON 文件，构建 NetworkX DiGraph
        """
        ...

    # ---- 节点查询 ----

    def get_node(self, node_id: str) -> Node | None:
        """按 id 获取单个节点"""

    def get_nodes_by_type(self, node_type: str) -> list[Node]:
        """获取指定类型的所有节点"""

    def get_nodes_by_filter(self, filters: dict) -> list[Node]:
        """
        按属性过滤节点
        filters 示例:
          {"type": "Spot", "category": "雪山", "altitude_risk": ["低", "中"]}
          {"type": "Place", "has_accommodation": true}
        """

    def find_node_by_name(self, name: str) -> Node | None:
        """按名称查找节点（精确匹配 name_index）"""

    def fuzzy_find_node(self, text: str) -> list[Node]:
        """模糊匹配，返回可能的节点列表（供 L3 消歧）"""

    # ---- 边查询 ----

    def get_edges_from(self, node_id: str) -> list[Edge]:
        """获取从某节点出发的所有道路"""

    def get_edges_between(self, from_id: str, to_id: str) -> list[Edge]:
        """获取两点间的道路（可能有多条不同路线）"""

    # ---- 图遍历 ----

    def get_reachable(
        self,
        start_id: str,
        max_cost: float,
        cost_type: str = "time",
        constraints: dict = None
    ) -> list[Path]:
        """
        从起点出发，在给定成本内可达的所有路径
        cost_type: "time"(小时) | "distance"(公里)
        constraints 示例: {"road_grade": ["高速","国省道"], "season": "7月"}
        """

    def find_paths(
        self,
        start_id: str,
        end_id: str,
        constraints: dict = None
    ) -> list[Path]:
        """
        起点到终点的路径（满足约束）
        constraints 示例:
          {"max_altitude_risk": "中", "must_include_category": ["雪山","草原"]}
        """

    def find_loop_routes(
        self,
        start_id: str,
        days: int,
        preference: str,
        constraints: dict = None
    ) -> list[dict]:
        """
        多日环线推荐
        preference: "scenic" | "comfort" | "adventure"
        返回: [{"days": [...], "total_score": float, "summary": str}]
        """
```

---

### 3.6 数据校验规则

数据加载时自动校验，不通过则报错拒绝启动：

| 编号 | 规则 | 说明 |
|------|------|------|
| V1 | 每个节点 id 全局唯一 | 跨 Place/Spot/Waypoint 不可重复 |
| V2 | Road 的 from_id 和 to_id 必须已注册为节点 | 不能引用不存在的节点 |
| V3 | Spot.category 至少有一个值 | 景点必须有分类 |
| V4 | altitude_risk 与 altitude 值一致 | <3000→低, 3000-4000→中, 4000-5000→高, >5000→极高 |
| V5 | Road 为有向边，需分别定义 A→B 和 B→A | 不自动生成反向边 |
| V6 | 不允许自环（A→A） | 节点不能连向自身 |
| V7 | enum 属性值必须在枚举定义范围内 | 如 category 只能用预定义的 18 个值 |
| V8 | 主干路图必须连通 | 仅保留 `is_branch=false` 的边，提取 Place 和 Waypoint 子图，检查是否存在孤立连通分量。不连通则报错并列出各分量的代表节点 |
| V9 | 支路必须形成闭环 | 每个 `is_branch=true` 的边，必须存在反向边（Spot→主干节点），确保可以往返。缺反回边则报错 |
| V10 | Spot.near_place 必须指向有效的主干节点 | near_place 值必须是已注册的 Place 或 Waypoint 的 id |
| V11 | season_open 和 season_restriction 的月份值合法 | 每个元素必须在 1-12 范围内，且不允许重复 |

---

### 3.7 NetworkX 图结构

```python
import networkx as nx

# 构建有向图
G = nx.DiGraph()

# 添加节点（以 Spot 为例）
G.add_node("spot_hailuogou", type="Spot", name="海螺沟",
           category=["冰川","温泉","森林"], altitude=2850,
           altitude_risk="低", scenic_score=9, ...)

# 添加边
G.add_edge("place_kangding", "waypoint_zheduoshan",
           id="road_kangding_zheduoshan", grade="国省道",
           distance_km=25.0, duration_hr=1.0, scenic_score=8,
           is_branch=False, season_open=[1,2,3,4,5,6,7,8,9,10,11,12])

# 查询示例：康定出发 1 小时内可达的景点
import heapq

def find_spots_within(start_id, max_hours, G):
    visited = {}
    heap = [(0, start_id, [])]  # (累计时间, 当前节点, 路径)
    results = []

    while heap:
        cost, node, path = heapq.heappop(heap)
        if node in visited and visited[node] <= cost:
            continue
        visited[node] = cost

        node_data = G.nodes[node]
        if node_data.get("type") == "Spot":
            results.append({"node": node, "hours": cost, "path": path})

        for _, neighbor, edge_data in G.edges(node, data=True):
            new_cost = cost + edge_data["duration_hr"]
            if new_cost <= max_hours:
                heapq.heappush(heap, (new_cost, neighbor, path + [node]))

    return results
```

---

## 4. L2 计算引擎层

### 4.1 整体架构

```
src/l2/
├── __init__.py
├── engine.py           # 引擎主类 RouteEngine
├── constraints.py      # 约束定义与过滤
├── path_finder.py      # 路径搜索算法
├── loop_planner.py     # 环线规划算法
├── scorer.py           # 评分排序
└── models.py           # 数据模型定义
```

### 4.2 核心数据模型

```python
from dataclasses import dataclass, field
from enum import Enum

class AltitudeRisk(str, Enum):
    LOW = "低"        # < 3000m
    MEDIUM = "中"     # 3000-4000m
    HIGH = "高"       # 4000-5000m
    EXTREME = "极高"  # > 5000m

class Preference(str, Enum):
    SCENIC = "scenic"       # 风景优先
    COMFORT = "comfort"     # 舒适优先
    ADVENTURE = "adventure" # 冒险优先

@dataclass
class QueryRequest:
    """L3层发送的结构化查询请求"""
    start: str                          # 起点节点id
    end: str | None = None              # 终点节点id（环线时为None）
    days: int | None = None             # 天数
    preference: Preference = Preference.SCENIC
    must_include: dict = field(default_factory=dict)
    # must_include 示例: {"category": ["雪山", "草原"]}
    constraints: dict = field(default_factory=dict)
    # constraints 示例:
    # {
    #   "altitude_risk": ["低", "中"],
    #   "road_grade": ["高速", "国省道"],
    #   "season": 7,
    #   "accommodation": true
    # }

@dataclass
class RouteResult:
    """路线方案结果"""
    route_id: str
    nodes: list[str]              # 节点id列表
    total_score: float            # 综合评分
    total_hours: float            # 总时长
    total_km: float               # 总距离
    daily_plans: list[dict]       # 每日行程
    summary: str                  # 文字摘要
    included_spots: list[str]     # 包含的景点
    max_altitude_risk: str        # 最高海拔风险

@dataclass
class DailyPlan:
    """单日行程"""
    day: int
    nodes: list[str]              # 当日节点列表
    hours: float                  # 当日时长
    km: float                     # 当日距离
    overnight_place: str          # 住宿城镇id
    spots_visited: list[str]      # 游览的景点
```

### 4.3 核心能力

| 能力 | 说明 |
|------|------|
| 附近搜索 | 给定节点，查找 N 小时/公里内满足条件的目标 |
| 路径规划 | 起点到终点，带约束的路径搜索 |
| 环线推荐 | 多日环线，平衡风景、舒适度、时间 |
| 评分排序 | 根据用户偏好对路线方案打分排序 |

### 4.4 约束类型

| 约束 | 应用位置 | 过滤时机 | 示例 |
|------|----------|----------|------|
| altitude_risk | 路径上所有节点 | 节点扩展时 | "不能太高" → risk IN [低, 中] |
| category | 路径上的 Spot | 路径完成后 | "要路过雪山" → category CONTAINS 雪山 |
| road_grade | 路径上的 Road | 边扩展时 | "不想走烂路" → grade IN [高速, 国省道] |
| accommodation | 每日终点 Place | 节点扩展时 | "要住得下" → has_accommodation = true |
| season | 路径上的 Road 和 Waypoint | 边扩展时 | "1月去" → season_open 包含 1月 |

**约束分类：**

| 类型 | 过滤时机 | 说明 |
|------|----------|------|
| 节点约束 | 路径扩展时 | altitude_risk, has_accommodation |
| 边约束 | 路径扩展时 | road_grade, season |
| 路径约束 | 路径完成后 | must_include_category |

### 4.5 多约束路径搜索算法

#### 4.5.1 算法概述

采用 **A* + Yen's K最短路径** 的组合方案：

1. **A*搜索**：在主干路上高效搜索骨架路径
2. **Yen's算法**：保证路径多样性，返回K条不同路径
3. **约束剪枝**：在节点/边扩展时立即检查约束，减少无效搜索

#### 4.5.2 带约束的A*搜索

```python
class ConstrainedPathFinder:
    """带多约束的路径搜索器"""

    def find_paths(
        self,
        start_id: str,
        end_id: str,
        constraints: dict = None,
        must_include: dict = None,
        top_k: int = 10
    ) -> list[Path]:
        """
        带约束的K最短路径搜索

        算法流程：
        1. 使用A*在主干路上搜索骨架路径（忽略is_branch=true的边）
        2. 对每条骨架路径，检查支路景点是否满足must_include
        3. 如需绕行，计算绕行成本并插入路径
        4. 返回top_k条最优路径
        """

    def _is_node_valid(self, node_id: str, constraints: dict) -> bool:
        """检查节点是否满足约束"""
        node = self.data.get_node(node_id)
        if not node:
            return False

        # 海拔风险约束
        if "altitude_risk" in constraints:
            if node.data.get("altitude_risk") not in constraints["altitude_risk"]:
                return False

        # 住宿约束（仅对Place类型检查）
        if constraints.get("accommodation") and node.type == "Place":
            if not node.data.get("has_accommodation"):
                return False

        return True

    def _is_edge_valid(self, edge_data: dict, constraints: dict) -> bool:
        """检查边是否满足约束"""
        # 道路等级约束
        if "road_grade" in constraints:
            if edge_data.get("grade") not in constraints["road_grade"]:
                return False

        # 季节约束
        if "season" in constraints:
            month = constraints["season"]
            if month not in edge_data.get("season_open", []):
                return False

        # 只走主干路
        if edge_data.get("is_branch"):
            return False

        return True
```

#### 4.5.3 K最短路径算法（Yen's Algorithm）

```python
def _find_k_shortest_paths(
    self,
    start: str,
    end: str,
    k: int,
    constraints: dict
) -> list[Path]:
    """
    Yen's K最短路径算法的约束版本

    核心思想：
    1. 找到最短路径P1
    2. 对P1的每个节点，计算"偏离路径"
    3. 将偏离路径加入候选集
    4. 从候选集中选择最优的作为P2
    5. 重复直到找到K条路径
    """
    paths = []
    candidates = []

    # 找到第一条满足约束的路径
    first_path = self._astar_with_constraints(start, end, constraints)
    if not first_path:
        return []
    paths.append(first_path)

    for k_idx in range(1, k):
        prev_path = paths[-1]

        # 对前一条路径的每个节点生成偏离路径
        for i in range(len(prev_path.nodes) - 1):
            spur_node = prev_path.nodes[i]
            root_path = prev_path.nodes[:i+1]

            # 临时移除已选路径的边
            removed_edges = self._remove_conflicting_edges(paths, root_path)

            # 从偏离节点搜索到终点
            spur_path = self._astar_with_constraints(
                spur_node.id, end, constraints
            )

            # 恢复移除的边
            self._restore_edges(removed_edges)

            if spur_path:
                # 合并root_path和spur_path
                total_path = self._merge_paths(root_path, spur_path)
                if total_path not in candidates:
                    heapq.heappush(candidates, (total_path.total_hours, total_path))

        if not candidates:
            break

        # 选择最优候选路径
        _, best = heapq.heappop(candidates)
        paths.append(best)

    return paths
```

#### 4.5.4 支路景点绕行算法

景点（Spot）通常不在主干道上，需要从主路"绕进去"再折返。算法流程：

1. 找出骨架路径上每个主干节点附近的支路景点
2. 筛选出满足 `must_include` 的景点
3. 使用贪心策略选择绕行成本最低的景点组合
4. 生成完整的绕行路径

```python
def _insert_branch_visits(
    self,
    skeleton_path: Path,
    must_include_categories: set[str]
) -> list[Path]:
    """在骨架路径中插入支路景点访问"""

    # 找出所有可达的支路景点
    available_spots = []
    for i, node in enumerate(skeleton_path.nodes):
        branch_edges = [
            e for e in self.data.get_edges_from(node.id)
            if e.data.get("is_branch")
        ]
        for edge in branch_edges:
            spot = self.data.get_node(edge.to_id)
            if spot and self._spot_matches_categories(spot, must_include_categories):
                # 计算绕行成本（往返）
                return_edge = self.data.get_edges_between(spot.id, node.id)
                if return_edge:
                    detour_hours = edge.data["duration_hr"] + return_edge[0].data["duration_hr"]
                    available_spots.append({
                        "spot": spot,
                        "insert_after": i,
                        "detour_hours": detour_hours,
                        "detour_km": edge.data["distance_km"] * 2
                    })

    # 贪心选择：按价值/成本比排序
    selected = self._greedy_select_spots(available_spots, must_include_categories)

    # 生成绕行路径
    return self._build_detour_paths(skeleton_path, selected)
```

**绕行成本计算公式：**

```
从 A 经 B 到 C 的路径中，如果用户想游览 Spot S（接入点为 B）：
  实际成本 = A→B 主干路耗时 + B→S 支路耗时 + S→B 返程耗时 + B→C 主干路耗时
```

### 4.6 环线规划算法

#### 4.6.1 算法概述

采用 **贪心构造 + 2-opt优化** 的方案：

1. **贪心构造**：快速生成初始可行环线
2. **2-opt优化**：局部优化改善路径质量
3. **行程分割**：按天数切分，生成每日计划

#### 4.6.2 贪心构造初始环线

核心策略：每次选择 **价值/成本比** 最高的景点

```
                景点价值
选择比 = ─────────────────
          到达成本 + 游玩成本

其中：
  景点价值 = scenic_score × 偏好权重
  到达成本 = 从当前位置到景点的路径时间
  游玩成本 = 景点建议游玩时间
```

```python
class LoopRoutePlanner:
    """多日环线规划器"""

    HOURS_PER_DAY = 8  # 每日有效行驶时间

    def _greedy_construct_loop(
        self,
        start_id: str,
        candidates: list[Node],
        days: int,
        preference: str
    ) -> list[str]:
        """
        贪心构造初始环线

        策略：
        1. 从起点出发，选择"价值/成本"比最高的下一个目标
        2. 价值 = scenic_score × preference_weight
        3. 成本 = 路径时间 + 景点游玩时间
        4. 保证每天有住宿点
        5. 最后一天必须返回起点
        """
        total_hours_budget = days * self.HOURS_PER_DAY
        route = [start_id]
        visited = {start_id}
        current = start_id
        remaining_hours = total_hours_budget

        while remaining_hours > 0:
            best_next = None
            best_ratio = -1

            for spot in candidates:
                if spot.id in visited:
                    continue

                # 计算到该景点的路径
                path = self.data.find_paths(current, spot.id)
                if not path:
                    continue

                # 计算价值/成本比
                visit_hours = spot.data.get("visit_hours", 2)
                total_cost = path[0].total_hours + visit_hours

                if total_cost > remaining_hours:
                    continue

                value = self._calculate_value(spot, preference)
                ratio = value / total_cost

                # 检查是否能在剩余时间内返回起点
                return_path = self.data.find_paths(spot.id, start_id)
                if not return_path:
                    continue
                return_hours = return_path[0].total_hours

                if total_cost + return_hours <= remaining_hours:
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_next = spot

            if not best_next:
                break

            route.append(best_next.id)
            visited.add(best_next.id)

            # 更新剩余时间
            path = self.data.find_paths(current, best_next.id)
            visit_hours = best_next.data.get("visit_hours", 2)
            remaining_hours -= (path[0].total_hours + visit_hours)

            current = best_next.id

        # 返回起点
        route.append(start_id)
        return route
```

#### 4.6.3 2-opt局部优化

贪心构造的路径可能不是最优顺序，使用2-opt算法进行局部优化：

```python
def _two_opt_improve(self, route: list[str], max_iterations: int = 100) -> list[str]:
    """
    2-opt局部优化

    原理：反复交换路径中的两条边，直到无法改善

    对于环线A-B-C-D-E-A：
    尝试交换B-C和D-E为B-D和C-E
    如果新路径更优则保留
    """
    improved = True
    iteration = 0

    while improved and iteration < max_iterations:
        improved = False
        iteration += 1

        for i in range(1, len(route) - 2):
            for j in range(i + 1, len(route) - 1):
                # 计算当前路径长度
                current_cost = self._calculate_route_cost(route)

                # 生成新路径（反转i到j之间的路径）
                new_route = route[:i] + route[i:j+1][::-1] + route[j+1:]
                new_cost = self._calculate_route_cost(new_route)

                if new_cost < current_cost:
                    route = new_route
                    improved = True

    return route
```

**2-opt示例：**

```
原始路径: 成都 → A → B → C → D → 成都
尝试交换: 反转 B→C 为 C→B
新路径:   成都 → A → C → B → D → 成都
如果新路径更短，则保留交换
```

#### 4.6.4 每日行程分割

将连续路径按天数切分，生成每日行程计划：

```python
def _split_into_days(
    self,
    route: list[str],
    days: int,
    constraints: dict
) -> list[DailyPlan]:
    """
    将连续路径分割为每日行程

    规则：
    1. 每日行驶时间不超过HOURS_PER_DAY（8小时）
    2. 每日终点必须是有住宿的Place
    3. 尽量让每天的行程时间均衡
    """
    daily_plans = []
    current_day = 1
    current_nodes = []
    current_hours = 0
    current_km = 0

    for i in range(len(route) - 1):
        from_id = route[i]
        to_id = route[i + 1]

        path = self.data.find_paths(from_id, to_id)[0]

        # 检查是否超时
        if current_hours + path.total_hours > self.HOURS_PER_DAY:
            # 结束当前天
            if current_nodes:
                overnight = self._find_nearest_accommodation(route[i])
                daily_plans.append(DailyPlan(
                    day=current_day,
                    nodes=current_nodes,
                    hours=current_hours,
                    km=current_km,
                    overnight_place=overnight,
                    spots_visited=self._extract_spots(current_nodes)
                ))

                current_day += 1
                current_nodes = [route[i]]
                current_hours = 0
                current_km = 0

        current_nodes.append(route[i + 1])
        current_hours += path.total_hours
        current_km += path.total_km

    # 最后一天
    if current_nodes:
        daily_plans.append(DailyPlan(
            day=current_day,
            nodes=current_nodes,
            hours=current_hours,
            km=current_km,
            overnight_place=route[-1],
            spots_visited=self._extract_spots(current_nodes)
        ))

    return daily_plans
```

### 4.7 评分体系

#### 4.7.1 偏好权重配置

```python
PREFERENCE_WEIGHTS = {
    "scenic": {           # 风景优先
        "scenic_score": 0.4,
        "spot_diversity": 0.3,
        "road_scenic": 0.2,
        "time_efficiency": 0.1
    },
    "comfort": {          # 舒适优先
        "scenic_score": 0.2,
        "accommodation_quality": 0.3,
        "road_quality": 0.3,
        "altitude_risk": 0.2
    },
    "adventure": {        # 冒险优先
        "scenic_score": 0.3,
        "spot_difficulty": 0.2,
        "road_challenge": 0.2,
        "spot_diversity": 0.3
    }
}
```

#### 4.7.2 评分维度

| 维度 | 说明 | 计算方式 |
|------|------|----------|
| scenic_score | 景点评分 | 沿途景点的scenic_score加权平均 |
| spot_diversity | 景点多样性 | 不同category的数量（最多18种） |
| road_scenic | 道路风景 | 沿途道路的scenic_score平均 |
| time_efficiency | 时间效率 | 实际游玩时间 / 总时间 |
| accommodation_quality | 住宿质量 | 住宿地的便利性评分 |
| road_quality | 道路质量 | 道路等级评分（高速>国省道>县乡道） |
| altitude_risk | 海拔风险 | 路径上最高海拔风险等级 |
| spot_difficulty | 景点难度 | 景点access_difficulty评分 |
| road_challenge | 道路挑战 | 道路condition评分 |

```python
def calculate_score(
    self,
    route: list[str],
    preference: str,
    daily_plans: list[DailyPlan]
) -> float:
    """
    计算路线综合评分

    评分维度：
    1. 景点评分：沿途景点的scenic_score加权平均
    2. 景点多样性：不同category的数量
    3. 道路评分：沿途道路的scenic_score
    4. 时间效率：实际游玩时间/总时间
    5. 舒适度：海拔风险、道路质量、住宿便利性
    """
    weights = self.PREFERENCE_WEIGHTS.get(preference, self.PREFERENCE_WEIGHTS["scenic"])

    scores = {}
    scores["scenic_score"] = self._calc_spot_score(route)
    scores["spot_diversity"] = self._calc_spot_diversity(route)
    scores["road_scenic"] = self._calc_road_score(route)
    scores["time_efficiency"] = self._calc_time_efficiency(route, daily_plans)
    scores["accommodation_quality"] = self._calc_accommodation_score(daily_plans)
    scores["road_quality"] = self._calc_road_quality(route)
    scores["altitude_risk"] = self._calc_altitude_score(route)
    scores["spot_difficulty"] = self._calc_spot_difficulty(route)
    scores["road_challenge"] = self._calc_road_challenge(route)

    # 加权求和
    total = 0
    for key, weight in weights.items():
        total += scores.get(key, 0) * weight

    return round(total, 2)
```

### 4.8 引擎主类

```python
class RouteEngine:
    """L2计算引擎主类"""

    def __init__(self, data_layer):
        self.data = data_layer
        self.path_finder = ConstrainedPathFinder(data_layer)
        self.loop_planner = LoopRoutePlanner(data_layer)
        self.scorer = RouteScorer(data_layer)

    def query(self, request: QueryRequest) -> list[RouteResult]:
        """
        处理查询请求

        根据请求类型分发到不同的处理逻辑：
        1. 有start和end → 路径规划
        2. 只有start和days → 环线推荐
        3. 只有start → 附近搜索
        """
        if request.start and request.end:
            return self._handle_path_query(request)
        elif request.start and request.days:
            return self._handle_loop_query(request)
        elif request.start:
            return self._handle_nearby_query(request)
        else:
            raise ValueError("Invalid query: need at least start")

    def _handle_path_query(self, request: QueryRequest) -> list[RouteResult]:
        """处理路径查询"""
        paths = self.path_finder.find_paths(
            start_id=request.start,
            end_id=request.end,
            constraints=request.constraints,
            must_include=request.must_include,
            top_k=10
        )

        results = []
        for i, path in enumerate(paths):
            score = self.scorer.calculate_score(
                [n.id for n in path.nodes],
                request.preference.value,
                []
            )
            results.append(RouteResult(
                route_id=f"route_{i+1}",
                nodes=[n.id for n in path.nodes],
                total_score=score,
                total_hours=path.total_hours,
                total_km=path.total_km,
                daily_plans=[],
                summary=self._generate_summary(path),
                included_spots=self._extract_spots(path.nodes),
                max_altitude_risk=self._get_max_risk(path.nodes)
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:10]

    def _handle_loop_query(self, request: QueryRequest) -> list[RouteResult]:
        """处理环线查询"""
        loops = self.loop_planner.plan_loop(
            start_id=request.start,
            days=request.days,
            preference=request.preference.value,
            constraints=request.constraints,
            top_k=5
        )

        results = []
        for i, loop in enumerate(loops):
            score = self.scorer.calculate_score(
                loop["route"],
                request.preference.value,
                loop["daily_plans"]
            )
            results.append(RouteResult(
                route_id=f"loop_{i+1}",
                nodes=loop["route"],
                total_score=score,
                total_hours=loop["total_hours"],
                total_km=loop["total_km"],
                daily_plans=loop["daily_plans"],
                summary=loop["summary"],
                included_spots=loop["spots"],
                max_altitude_risk=loop["max_risk"]
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results
```

### 4.9 搜索示例

#### 4.9.1 路径规划示例

**查询：** "从泸定到康定，想路过雪山和草原，海拔不能太高"

```json
// L3 → L2 请求
{
  "start": "place_luding",
  "end": "place_kangding",
  "preference": "scenic",
  "must_include": {"category": ["雪山", "草原"]},
  "constraints": {"altitude_risk": ["低", "中"]}
}
```

**执行过程：**

```
Step 1: 约束预处理
  altitude_risk=["低","中"] → 过滤掉海拔>4000m的节点
  ❌ 折多山垭口 (4298m, 高)
  ❌ 贡嘎雪山 (4500m, 高)

Step 2: 主干路A*搜索
  候选路径1: 泸定 → 磨西镇 → 康定 (5h) → 无雪山/草原 ❌
  候选路径2: 泸定 → 新都桥 → 康定 (6h) → 有塔公草原 ✓

Step 3: 支路景点检查
  候选路径2的支路景点:
    塔公草原 (草原) → 满足"草原" ✓
    但无"雪山"类景点（所有雪山海拔>4000m）

Step 4: 返回结果
  结论: 无满足所有约束的路径
  建议: 放宽海拔限制到"高"，或放弃雪山要求
```

#### 4.9.2 环线规划示例

**查询：** "三天时间，成都出发，要有草原和雪山，最后回成都"

```json
// L3 → L2 请求
{
  "start": "place_chengdu",
  "days": 3,
  "preference": "comfort",
  "must_include": {"category": ["草原", "雪山"]},
  "constraints": {"accommodation": true}
}
```

**贪心构造过程：**

```
总时间预算: 3天 × 8小时 = 24小时

第1轮选择: 从成都出发
  塔公草原: 5h(到达) + 3h(游玩) = 8h, 价值/成本 = 1.00 ✓
  毕棚沟: 3h(到达) + 4h(游玩) = 7h, 价值/成本 = 1.00
  → 选择 塔公草原 (满足"草原"约束)

第2轮选择: 从塔公草原出发
  四姑娘山: 3h(到达) + 6h(游玩) = 9h, 价值/成本 = 1.00 ✓
  → 选择 四姑娘山 (满足"雪山"约束)

第3轮选择: 约束已满足，检查能否返回
  返回成都: 4h
  剩余时间: 24h - 8h - 9h = 7h > 4h ✓

最终环线: 成都 → 塔公草原 → 四姑娘山 → 成都
总时间: 5h + 3h + 3h + 6h + 4h = 21h
```

**每日行程分割：**

```
Day 1: 成都 → 塔公草原
       路程: 5h, 游玩: 3h, 合计: 8h
       住宿: 塔公镇 ✓

Day 2: 塔公草原 → 四姑娘山
       路程: 3h, 游玩: 6h, 合计: 9h
       住宿: 四姑娘山镇 ✓

Day 3: 四姑娘山 → 成都
       路程: 4h, 合计: 4h
       住宿: 返回成都 ✓
```

**最终结果：**

```json
{
  "routes": [{
    "route_id": "loop_1",
    "nodes": ["place_chengdu", "spot_tagong", "spot_siguniang", "place_chengdu"],
    "total_score": 8.5,
    "total_hours": 21.0,
    "total_km": 530.0,
    "daily_plans": [
      {"day": 1, "hours": 8.0, "overnight": "塔公镇", "spots": ["塔公草原(草原)"]},
      {"day": 2, "hours": 9.0, "overnight": "四姑娘山镇", "spots": ["四姑娘山(雪山)"]},
      {"day": 3, "hours": 4.0, "overnight": "成都", "spots": []}
    ],
    "summary": "成都出发，经塔公草原、四姑娘山，3天舒适环线，涵盖草原和雪山"
  }]
}
```

### 4.10 关键设计决策

| 决策点 | 选择 | 理由 |
|--------|------|------|
| 路径搜索算法 | A* + Yen's K最短路径 | A*高效，Yen's保证多样性 |
| 约束过滤时机 | 扩展时过滤 | 减少无效搜索，提高效率 |
| 环线构造 | 贪心 + 2-opt | 贪心快速构造初始解，2-opt局部优化 |
| 评分体系 | 加权多维度 | 灵活适应不同偏好 |

---

## 5. L3 交互层（概要）

> 详细设计待 L2 确认后展开。

### 5.1 核心流程

```
用户自然语言
  │
  ├─ 1. LLM 意图解析 → 提取实体、约束、偏好
  │     "从泸定到康定，路过雪山，海拔不能太高"
  │     → start="泸定", end="康定", category=["雪山"], altitude_risk=["低","中"]
  │
  ├─ 2. 实体消歧 → 查 name_index.json
  │     "泸定" → place_luding
  │
  ├─ 3. 构造结构化查询 → 调用 L2
  │
  ├─ 4. L2 返回路线方案列表
  │
  └─ 5. LLM 汇总结果 → 自然语言回复用户
```

### 5.2 LLM 需理解的查询槽位

| 槽位 | 用户表述示例 | 映射 |
|------|-------------|------|
| 起点/终点 | "从…到…" | start / end |
| 途经要求 | "要路过…" / "想看…" | must_include.category |
| 海拔限制 | "海拔不能太高" / "带老人" | constraints.altitude_risk |
| 时间约束 | "三天时间" / "周末两天" | days |
| 偏好 | "风景好的" / "轻松的" | preference |
| 道路偏好 | "不想走烂路" | constraints.road_grade |
| 季节 | "冬天去" / "现在去" | constraints.season |
