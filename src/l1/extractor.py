"""L1 位置提取器 — 从自然语言文本中提取地理位置信息"""

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv

# 配置日志格式
logger = logging.getLogger("extractor")
logger.setLevel(logging.DEBUG)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s │ %(message)s",
        datefmt="%H:%M:%S",
    ))
    logger.addHandler(handler)


@dataclass
class ExtractedLocation:
    """提取到的位置信息"""
    name: str                          # 标准名称
    type: str                          # "Place" | "Spot" | "Waypoint"
    raw_mention: str                   # 原文中的提及文本
    confidence: float                  # 置信度 0-1
    context: str                       # 从原文提取的描述片段
    possible_aliases: list[str] = field(default_factory=list)  # 别名列表
    possible_category: list[str] = field(default_factory=list)  # 景点类别（仅 Spot）


EXTRACT_PROMPT = """你是川西旅游图谱的数据提取助手。从用户提供的文本中提取所有地理位置实体。

## 任务
分析文本，识别所有提到的地理位置（城镇、景点、地标、山口、寺庙等），并判断每个位置的类型。

## 位置类型定义

### Place（城镇）
含义：有常住人口的城镇聚落，包括省会、地级市、县城、乡镇、村落。
判断标准：有行政级别、有住宿/加油/医疗等基础设施。
示例：成都、康定、理塘、丹巴、新都桥

### Spot（景点）
含义：值得游览的自然景观或人文景观。
判断标准：有观赏价值、可能有门票、需要专门花时间游览。
子类别：{spot_categories}
示例：海螺沟（冰川+温泉）、塔公草原（草原+寺庙）、四姑娘山（雪山）

### Waypoint（路点/地标）
含义：道路上的地理标志点，通常是翻越山口、隧道、桥梁等。
判断标准：是道路的必经之处、通常有海拔标识、不是目的地而是经过点。
子类别：垭口、隧道、大桥、观景台、岔路口
示例：折多山垭口、剪子弯山、二郎山隧道

## 输出格式
严格输出 JSON 数组，每个元素格式如下：
[
  {{
    "name": "标准名称",
    "type": "Place/Spot/Waypoint",
    "raw_mention": "原文中的文字",
    "confidence": 0.95,
    "context": "从原文提取的描述该位置的片段",
    "possible_category": ["类别1", "类别2"],
    "possible_aliases": ["别名1", "别名2"]
  }}
]

## 规则
1. 只提取川西地区（四川西部）相关的位置，忽略其他地区
2. 如果文本中提到的位置可能是川西也可能不是，保留但降低 confidence
3. 同一个位置的不同称呼合并为一条，放入 possible_aliases
4. 如果无法确定类型，根据上下文做最佳猜测，降低 confidence
5. 如果文本中没有提到任何川西位置，返回空数组 []
6. name 使用最常用的标准名称"""


class LocationExtractor:
    """从自然语言文本中提取位置信息"""

    def __init__(
        self,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)
        self.api_base = (api_base or os.environ.get("LLM_API_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

        logger.info("[INIT] LocationExtractor 初始化")
        logger.info("  api_base: %s", self.api_base)
        logger.info("  model: %s", self.model)

        if not self.api_base:
            raise ValueError(
                "LLM API base URL 未配置。"
                "请设置环境变量 LLM_API_BASE 或在构造时传入 api_base 参数。"
            )

    def extract(self, text: str, spot_categories: list[str] | None = None) -> list[ExtractedLocation]:
        """从文本中提取所有位置信息

        Args:
            text: 用户输入的文字描述
            spot_categories: 景点类别列表，从 ontology.json 获取

        Returns:
            提取到的位置列表
        """
        logger.info("━" * 60)
        logger.info("[EXTRACT] 开始位置提取")
        logger.info("  输入文本: %s", text[:100] + ("..." if len(text) > 100 else ""))

        if not text.strip():
            logger.info("  [WARN] 输入文本为空，跳过提取")
            return []

        categories = spot_categories or [
            "雪山", "草原", "湖泊", "峡谷", "森林", "温泉", "花海",
            "冰川", "河流", "古镇", "寺庙", "碉楼", "牧场", "观景台",
            "湿地", "石林", "野生动物", "星空营地"
        ]

        system_prompt = EXTRACT_PROMPT.format(
            spot_categories="、".join(categories)
        )

        logger.info("  [LLM] 调用 LLM 提取位置...")
        t0 = __import__('time').time()
        raw_json = self._call_llm(system_prompt, text)
        elapsed = __import__('time').time() - t0
        logger.info("  [LLM] 返回完成 (%.1fs)", elapsed)

        parsed_list = self._parse_json(raw_json)
        logger.info("  [PARSE] 解析到 %d 个原始条目", len(parsed_list))

        locations = []
        for item in parsed_list:
            loc = ExtractedLocation(
                name=item.get("name", ""),
                type=item.get("type", ""),
                raw_mention=item.get("raw_mention", ""),
                confidence=float(item.get("confidence", 0.5)),
                context=item.get("context", ""),
                possible_aliases=item.get("possible_aliases", []),
                possible_category=item.get("possible_category", []),
            )
            if loc.name and loc.type in ("Place", "Spot", "Waypoint"):
                locations.append(loc)
                logger.info("    [FOUND] %s (%s) 置信度=%.2f", loc.name, loc.type, loc.confidence)
                if loc.possible_aliases:
                    logger.info("           别名: %s", ", ".join(loc.possible_aliases))

        logger.info("  [RESULT] 有效位置: %d 个", len(locations))
        logger.info("━" * 60)
        return locations

    def _call_llm(self, system_prompt: str, user_text: str) -> str:
        """调用 LLM API"""
        logger.info("    [LLM] 配置: base=%s, model=%s", self.api_base, self.model)

        url = f"{self.api_base}/chat/completions"
        headers = {"Content-Type": "application/json"}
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

        logger.info("    [LLM] 请求: %s", url)
        try:
            with httpx.Client(timeout=1800) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error("    [LLM] HTTP 错误 %d: %s", e.response.status_code, e.response.text[:200])
            raise ConnectionError(
                f"LLM API 请求失败 (HTTP {e.response.status_code}): "
                f"{e.response.text[:200]}"
            ) from e
        except httpx.RequestError as e:
            logger.error("    [LLM] 连接错误: %s (type=%s)", e, type(e).__name__)
            raise ConnectionError(
                f"无法连接到 LLM API ({self.api_base})，请检查配置。"
            ) from e

        data = resp.json()
        return data["choices"][0]["message"]["content"]

    def _parse_json(self, raw: str) -> list[dict]:
        """从 LLM 输出中提取 JSON 数组"""
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```\s*$", "", cleaned)

        try:
            result = json.loads(cleaned)
            if isinstance(result, list):
                return result
            return []
        except json.JSONDecodeError:
            match = re.search(r"\[.*\]", cleaned, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError:
                    pass
            logger.warning("无法解析 LLM 返回的 JSON:\n%s", raw[:500])
            return []
