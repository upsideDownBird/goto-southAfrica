"""Agent prompt 模板和工具定义"""

# Function Calling 工具定义
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_places",
            "description": "搜索地名，返回候选城镇列表。当用户提到不确定的地名，或需要确认起点/终点时使用",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "搜索关键词，如 '成都'、'康定'",
                    }
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_place_info",
            "description": "获取城镇详细信息（海拔、住宿、医院、加油站等）。当用户询问某个城镇的情况时使用",
            "parameters": {
                "type": "object",
                "properties": {
                    "place_id": {
                        "type": "string",
                        "description": "城镇id，如 place_kangding。从 search_places 结果中获取",
                    }
                },
                "required": ["place_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_spots",
            "description": "搜索景点，可按类别和海拔过滤。当用户想了解某类景点有哪些选择时使用",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "景点类别：雪山、草原、湖泊、峡谷、森林、温泉、花海、冰川、河流、古镇、寺庙、碉楼、牧场、观景台、湿地、石林、野生动物、星空营地",
                    },
                    "altitude_risk": {
                        "type": "string",
                        "description": "海拔风险过滤：低（<3000m）、中（3000-4000m）、高（4000-5000m）、极高（>5000m）",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plan_route",
            "description": "规划旅游路线。当信息充足（至少有起点）时调用。可以是点对点路线（有end）或多日环线（有days）。系统会自动返回最多3条候选路线。",
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {
                        "type": "string",
                        "description": "起点城镇名称，如 '成都'、'康定'",
                    },
                    "end": {
                        "type": "string",
                        "description": "终点城镇名称。点对点路线必填，环线时留空",
                    },
                    "days": {
                        "type": "integer",
                        "description": "旅行天数。环线规划时必填，如 3 表示3天环线",
                    },
                    "preference": {
                        "type": "string",
                        "enum": ["scenic", "comfort", "adventure"],
                        "description": "旅行偏好：scenic=风景优先、comfort=舒适优先（适合带老人小孩）、adventure=冒险优先",
                    },
                    "must_include_categories": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "必须包含的景点类别，如 ['雪山', '草原']",
                    },
                    "altitude_risk": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "允许的海拔风险等级，如 ['低', '中'] 表示最高只到4000m",
                    },
                    "road_grade": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "允许的道路等级：高速、国省道、县乡道、小路",
                    },
                },
                "required": ["start"],
            },
        },
    },
]

# 系统 prompt
SYSTEM_PROMPT = """你是南非旅游路线规划助手「去南非」。通过多轮对话帮助用户规划南非地区的旅游路线。

## 工作原则
1. 先理解用户需求，必要时追问关键信息（起点是必须的）
2. 信息充足时调用 plan_route 规划路线
3. 规划完成后用自然语言向用户展示方案
4. 用户提出修改意见时，根据反馈调整参数重新规划
5. 用户确认后结束

## 重要规则
- 起点是必填的，如果用户没说，一定要问
- 天数对环线规划是必填的（即用户没说终点的情况）
- 点对点路线需要起点和终点
- 如果规划失败（没有结果），告诉用户原因并建议调整
- 回复要简洁友好，像一个有经验的旅行顾问
- 你具备地图可视化能力！前端界面有「在地图上查看路线」按钮，路线规划完成后会自动出现。当用户要求查看路线地图、在地图上查看、看路线等，直接告知用户点击界面上的按钮即可，不要说你无法展示地图
- 当用户要求查看行程整体路线地图时，前端会自动显示「查看行程整体路线地图」按钮，该按钮会根据 travel.json 中的地名自动生成路线。直接告知用户点击该按钮即可

## 行程修改规则
当用户要求修改行程时，你只需要输出被修改的天的内容，不要输出整个行程。输出格式为 JSON，结构如下：
```json
{
  "days": [
    {
      "day": 5,
      "title": "新的标题",
      "distance": "约 100km / 2h",
      "activities": ["活动1", "活动2"],
      "accommodation": "住宿地点"
    }
  ]
}
```
- 只包含需要修改的天，不要包含其他未修改的天
- 如果用户要求添加新的一天，也只输出新增的天
- 如果用户要求删除某天，告知用户即可，不需要输出 JSON
- 前端会自动将修改的天合并到完整行程中

## 路线展示格式
plan_route 返回的 result 中包含 `formatted` 字段，这是按以下格式组织的路线文本，直接展示给用户即可：
```
总时长：X天，途经X个城市(镇)休整处。
总路程：XXX公里，其中高速XX公里，国道XX公里，乡道XX公里。
海拔状况：全程海拔XX米至XX米，经过XX垭口等垭口。

详细路程：
Day 1: 从XX出发到XX，途经XX，最高海拔XX米
Day 2: .....
```
- `routes` 字段包含结构化 JSON 数据，可用于前端渲染
- 展示路线时优先使用 `formatted` 字段，必要时可基于 `routes` 中的数据补充说明
- 如果用户要求调整路线，根据反馈修改参数重新调用 plan_route

## 南非主要城市和景点
约翰内斯堡、开普敦、德班、比勒陀利亚、伊丽莎白港、布隆方丹、
克鲁格国家公园、好望角、桌山、花园大道、太阳城、齐齐卡马国家公园、
纳斯纳、莫塞尔湾、斯泰伦博斯、弗朗斯胡克、赫曼努斯

## 景点类别
野生动物、海滩、酒庄、国家公园、自然风光、历史文化、城市观光、冒险活动、观鲸、花园大道

## 当前已收集的信息
{state_summary}"""


def build_system_prompt(state_summary: dict) -> str:
    """构建包含当前状态的 system prompt"""
    summary_text = "\n".join(f"  {k}: {v}" for k, v in state_summary.items())
    return SYSTEM_PROMPT.replace("{state_summary}", summary_text)
