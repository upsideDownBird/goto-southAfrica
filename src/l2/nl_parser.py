"""L2自然语言解析器 — 将自然语言查询转换为 QueryRequest"""

import json
import os
import re
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv

from ..l1.data_layer import DataLayer
from .models import Preference, QueryRequest


class NaturalLanguageParser:
    """通过 LLM API 将自然语言解析为 QueryRequest"""

    SYSTEM_PROMPT_TEMPLATE = """你是一个川西旅游路线规划助手。你的任务是将用户的自然语言查询解析为结构化的 JSON 查询参数。

## 系统知识

### 可用的出发地/目的地（30个城镇）
{place_names}

### 可用的景点类别（18个）
{categories}

### 偏好选项
- scenic: 风景优先（看美景、拍照、风景好）
- comfort: 舒适优先（轻松、不累、安逸、带老人小孩）
- adventure: 冒险优先（刺激、挑战、探险、越野）

### 约束条件类型
- max_hours: 最大时间（小时），如"8小时内" → 8
- hospital: 是否需要医院，如"要有医院" → true
- fuel: 是否需要加油站，如"要加油" → true
- altitude_risk: 海拔风险限制，如"海拔不要太高" → ["低", "中"]，"避免高海拔" → ["低", "中"]
- accommodation: 是否需要住宿，如"要有住宿" → true
- road_grade: 道路等级，如"走高速" → ["高速", "国省道"]

## 解析规则

1. **起点**：识别"从XX出发"、"从XX"、"XX出发"等模式中的地名
2. **终点**：识别"到XX"、"去XX"、"到达XX"等模式中的地名
3. **天数**：识别"X天"、"X日"、"X日游"中的数字
4. **偏好**：根据用户描述的旅行风格匹配偏好
5. **必须包含**：识别"要看XX"、"要有XX"、"包含XX"、"想看XX"中的景点类别
6. **约束**：识别时间限制、设施需求等约束条件

## 输出格式

严格输出以下 JSON 格式，不要输出任何其他内容：

{{
  "start": "地名或null",
  "end": "地名或null",
  "days": 数字或null,
  "preference": "scenic/comfort/adventure或null",
  "must_include": ["类别1", "类别2"],
  "constraints": {{
    "max_hours": 数字,
    "hospital": true/false,
    "fuel": true/false,
    "altitude_risk": ["低", "中"],
    "accommodation": true/false,
    "road_grade": ["高速", "国省道"]
  }}
}}

注意：
- 地名必须从上面的可用城镇列表中选择
- 景点类别必须从上面的类别列表中选择
- 不确定的字段设为 null
- 没有提到的约束不要添加到 constraints 中
- 如果用户没有提到某个字段，该字段设为 null 或空"""


    def __init__(
        self,
        data_layer: DataLayer,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.data = data_layer

        # 从项目根目录的 .env 文件加载配置
        load_dotenv(Path(__file__).resolve().parents[2] / ".env")

        self.api_base = (api_base or os.environ.get("LLM_API_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

        if not self.api_base:
            raise ValueError(
                "LLM API base URL 未配置。"
                "请设置环境变量 LLM_API_BASE 或在构造时传入 api_base 参数。"
            )

    def parse(self, text: str) -> QueryRequest:
        """将自然语言解析为 QueryRequest

        Args:
            text: 用户的自然语言查询

        Returns:
            解析后的 QueryRequest 对象
        """
        system_prompt = self._build_system_prompt()
        raw_json = self._call_llm(system_prompt, text)
        parsed = self._parse_json(raw_json)
        return self._build_query_request(parsed)

    def _build_system_prompt(self) -> str:
        """构建包含系统知识的 system prompt"""
        place_names = "、".join(
            node.name for node in self.data.get_nodes_by_type("Place")
        )
        categories = "、".join(self.data.ontology.get("spot_category", []))

        return self.SYSTEM_PROMPT_TEMPLATE.format(
            place_names=place_names,
            categories=categories,
        )

    def _call_llm(self, system_prompt: str, user_text: str) -> str:
        """调用 LLM API"""
        url = f"{self.api_base}/chat/completions"
        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            "temperature": 0,
        }

        try:
            with httpx.Client(timeout=1800) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise ConnectionError(
                f"LLM API 请求失败 (HTTP {e.response.status_code}): "
                f"{e.response.text[:200]}"
            ) from e
        except httpx.RequestError as e:
            raise ConnectionError(
                f"无法连接到 LLM API ({self.api_base})，请检查 LLM_API_BASE 和网络配置。"
            ) from e

        data = resp.json()
        return data["choices"][0]["message"]["content"]

    def _parse_json(self, raw: str) -> dict:
        """从 LLM 输出中提取 JSON"""
        # 去除可能的 markdown 代码块包裹
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            # 去掉首尾的 ```json 和 ```
            cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```\s*$", "", cleaned)

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            # 尝试提取第一个 JSON 对象
            match = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if match:
                return json.loads(match.group())
            raise ValueError(
                f"无法解析 LLM 返回的 JSON:\n{raw[:500]}"
            )

    def _build_query_request(self, parsed: dict) -> QueryRequest:
        """将解析后的 JSON 转换为 QueryRequest"""
        start_name = parsed.get("start")
        end_name = parsed.get("end")
        days = parsed.get("days")
        preference_str = parsed.get("preference")
        must_include_list = parsed.get("must_include", [])
        constraints = parsed.get("constraints", {})

        # 地名消歧
        start_id = self._resolve_place(start_name) if start_name else None
        end_id = self._resolve_place(end_name) if end_name else None

        # 偏好映射
        preference = Preference.SCENIC  # 默认风景优先
        if preference_str:
            preference_map = {
                "scenic": Preference.SCENIC,
                "comfort": Preference.COMFORT,
                "adventure": Preference.ADVENTURE,
            }
            preference = preference_map.get(preference_str.lower(), Preference.SCENIC)

        # must_include 映射
        must_include = {}
        if must_include_list:
            must_include["category"] = list(must_include_list)

        # 清理 constraints 中的 null/空值
        clean_constraints = {k: v for k, v in constraints.items() if v is not None}

        if not start_id:
            raise ValueError("未识别到出发地，请在查询中明确指定起点，如'从成都出发'")

        return QueryRequest(
            start=start_id,
            end=end_id,
            days=days,
            preference=preference,
            must_include=must_include,
            constraints=clean_constraints,
        )

    def _resolve_place(self, name: str) -> Optional[str]:
        """将中文地名解析为节点 ID"""
        # 精确匹配
        node = self.data.find_node_by_name(name)
        if node:
            return node.id

        # 模糊匹配
        candidates = self.data.fuzzy_find_node(name)
        if candidates:
            # 优先选择 Place 类型的节点
            places = [n for n in candidates if n.type == "Place"]
            if places:
                return places[0].id
            return candidates[0].id

        # 无法识别
        available = "、".join(
            node.name for node in self.data.get_nodes_by_type("Place")
        )
        raise ValueError(
            f"无法识别地名「{name}」。可用的城镇有：{available}"
        )
