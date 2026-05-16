# 川西旅游图谱

基于本体论思想构建的川西地区旅游路线图谱系统，通过LLM理解用户自然语言需求，在图谱中进行结构化查询，为用户推荐个性化旅游路线。

## 快速启动

### 一键启动（推荐）

```bash
# Linux/Mac
./start.sh

# Windows
start.bat
```

启动后会自动打开浏览器访问前端页面。

- **前端页面**: http://localhost:3000
- **后端API**: http://localhost:8000
- **API文档**: http://localhost:8000/docs

### 手动启动

如果需要分别启动：

```bash
# 终端1：启动后端API
pip install -r requirements.txt
python3 -m uvicorn api.main:app --host 0.0.0.0 --port 8000

# 终端2：启动前端服务
python3 -m http.server 3000 --directory frontend
```

## 项目结构

```
goto-west/
├── data/                      # 数据文件
│   ├── ontology.json          # 本体定义
│   ├── places.json            # 城镇节点
│   ├── spots.json             # 景点节点
│   ├── waypoints.json         # 垭口/路标节点
│   ├── roads.json             # 道路边
│   └── name_index.json        # 名称索引
├── src/
│   ├── l1/                    # L1数据层
│   │   ├── __init__.py
│   │   ├── models.py          # 数据模型
│   │   └── data_layer.py      # DataLayer实现
│   └── l2/                    # L2计算引擎层
│       ├── __init__.py
│       ├── models.py          # 数据模型
│       ├── constraints.py     # 约束检查器
│       ├── path_finder.py     # 路径搜索算法
│       ├── loop_planner.py    # 环线规划算法
│       ├── scorer.py          # 评分排序
│       └── engine.py          # 引擎主类
├── tests/                     # 单元测试
│   ├── test_l1.py
│   └── test_l2.py
├── examples/                  # 示例脚本
│   └── demo.py
├── requirements.txt           # 依赖
└── design.md                  # 设计文档
```

## 快速开始

### 安装依赖

```bash
pip install -r requirements.txt
```

### 运行演示

```bash
python examples/demo.py
```

### 运行测试

```bash
python -m pytest tests/ -v
```

## 核心功能

### 1. 路径规划

从起点到终点，带约束的路径搜索。

```python
from src.l1 import DataLayer
from src.l2 import RouteEngine, QueryRequest, Preference

data_layer = DataLayer('data')
engine = RouteEngine(data_layer)

request = QueryRequest(
    start='place_chengdu',
    end='place_kangding',
    preference=Preference.SCENIC,
    constraints={'altitude_risk': ['低', '中']}
)
results = engine.query(request)
```

### 2. 环线规划

多日环线推荐，平衡风景、舒适度、时间。

```python
request = QueryRequest(
    start='place_chengdu',
    days=3,
    preference=Preference.SCENIC,
    must_include={'category': ['草原']}
)
results = engine.query(request)
```

### 3. 附近搜索

给定节点，查找N小时内可达的景点。

```python
request = QueryRequest(
    start='place_kangding',
    preference=Preference.SCENIC,
    constraints={'max_hours': 8}
)
results = engine.query(request)
```

## 约束类型

| 约束 | 说明 | 示例 |
|------|------|------|
| altitude_risk | 海拔风险等级 | `['低', '中']` |
| road_grade | 道路等级 | `['高速', '国省道']` |
| season | 季节（月份） | `7` |
| accommodation | 需要住宿 | `True` |

## 用户偏好

| 偏好 | 说明 |
|------|------|
| scenic | 风景优先 |
| comfort | 舒适优先 |
| adventure | 冒险优先 |

## 算法设计

### 路径搜索

- A* + Yen's K最短路径算法
- 约束在节点/边扩展时实时过滤
- 支路景点绕行算法

### 环线规划

- 贪心构造初始环线
- 2-opt局部优化
- 每日行程分割

### 评分体系

- scenic: 景点评分(40%) + 多样性(30%) + 道路风景(20%) + 时间效率(10%)
- comfort: 景点评分(20%) + 住宿质量(30%) + 道路质量(30%) + 海拔风险(20%)
- adventure: 景点评分(30%) + 景点难度(20%) + 道路挑战(20%) + 多样性(30%)

## 数据规模

- 节点: 15个城镇 + 15个景点 + 8个垭口/路标
- 边: 约70条道路（含主干路和支路）

## 详细设计

详见 [design.md](design.md)
