"""L1 信息补全器 — 通过网络搜索补充未知位置的详细信息"""

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol

import httpx
from dotenv import load_dotenv

from .extractor import ExtractedLocation

# 配置日志格式
logger = logging.getLogger("enricher")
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
class SearchResult:
    """搜索结果"""
    title: str
    snippet: str
    url: str


class SearchClient(Protocol):
    """搜索客户端协议"""
    def search(self, query: str, num_results: int = 5) -> list[SearchResult]: ...


class DuckDuckGoClient:
    """DuckDuckGo 搜索客户端（免费，无需 API Key）"""

    def search(self, query: str, num_results: int = 5) -> list[SearchResult]:
        try:
            from ddgs import DDGS
        except ImportError:
            try:
                from duckduckgo_search import DDGS
            except ImportError:
                raise ImportError(
                    "请安装 ddgs: pip install ddgs"
                )

        results = []
        try:
            ddgs = DDGS()
            for r in ddgs.text(query, max_results=num_results):
                results.append(SearchResult(
                    title=r.get("title", ""),
                    snippet=r.get("body", ""),
                    url=r.get("href", ""),
                ))
        except Exception as e:
            logger.warning("DuckDuckGo 搜索失败: %s", e)
        return results


ENRICH_PROMPT = """你是川西旅游图谱的数据填充助手。根据网络搜索结果，为一个位置生成完整的数据记录。

## 目标位置
名称：{name}
类型：{location_type}
用户描述：{context}

## 需要填充的字段

### 如果类型是 Place（城镇）
{{
  "id": "place_拼音",
  "name": "标准中文名",
  "level": "省会/地级市/县城/乡镇/村落",
  "avg_altitude": 数字（平均海拔，米），
  "has_accommodation": true/false,
  "has_fuel": true/false,
  "has_hospital": true/false,
  "lat": 纬度（小数），
  "lng": 经度（小数）
}}

### 如果类型是 Spot（景点）
{{
  "id": "spot_拼音",
  "name": "标准中文名",
  "category": ["类别1", "类别2"],
  "altitude": 数字（景点海拔，米），
  "scenic_score": 1-10,
  "visit_hours": 数字（建议游览时长，小时），
  "ticket_price": 数字（门票价格，元，免费为0），
  "best_season": "描述最佳季节",
  "access_difficulty": "轻松/一般/较难/极限",
  "near_place": "最近的城镇id（格式如 place_xxx）",
  "lat": 纬度，
  "lng": 经度
}}

### 如果类型是 Waypoint（路点）
{{
  "id": "waypoint_拼音",
  "name": "标准中文名",
  "type": "垭口/隧道/大桥/观景台/岔路口",
  "altitude": 数字（海拔，米），
  "road_condition": "良好/一般/较差/越野",
  "season_restriction": [禁行月份列表，如 [11,12,1,2,3]],
  "lat": 纬度，
  "lng": 经度
}}

## altitude_risk 自动计算规则
- < 3000m → "低"
- 3000-4000m → "中"
- 4000-5000m → "高"
- > 5000m → "极高"

## 搜索结果
{search_results}

## 规则
1. 严格使用上面定义的字段格式，不要添加额外字段
2. category 只能从以下选择：{spot_categories}
3. 如果搜索结果中某个字段无法确定，使用合理默认值并在备注中说明
4. near_place 应选择距离最近的已知城镇（从已知城镇列表中选）：{known_places}
5. 经纬度精度至少4位小数
6. altitude_risk 根据 altitude 自动填写，不要手动设置
7. 如果搜索结果相互矛盾，优先采用权威来源（百度百科、高德地图等）
8. 只输出 JSON，不要输出其他内容"""


class LocationEnricher:
    """通过网络搜索补充未知位置的详细信息"""

    def __init__(
        self,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        search_client: Optional[SearchClient] = None,
    ):
        load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)
        self.api_base = (api_base or os.environ.get("LLM_API_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")
        self.search_client = search_client or DuckDuckGoClient()

        logger.info("[INIT] LocationEnricher 初始化")
        logger.info("  api_base: %s", self.api_base)
        logger.info("  model: %s", self.model)

    def enrich(
        self,
        location: ExtractedLocation,
        spot_categories: list[str] | None = None,
        known_places: list[str] | None = None,
    ) -> dict:
        """为未知位置搜索并生成完整数据记录

        Args:
            location: 提取到的位置信息
            spot_categories: 景点类别列表
            known_places: 已知城镇名称列表（用于 near_place 匹配）

        Returns:
            完整的数据记录字典
        """
        logger.info("[ENRICH] 开始搜索补全: %s (%s)", location.name, location.type)

        # 1. 构建搜索查询
        queries = self._build_queries(location)
        logger.info("  [QUERY] 搜索查询: %s", " | ".join(queries))

        # 2. 执行搜索（逐步尝试，直到有结果）
        all_results = []
        for i, query in enumerate(queries):
            logger.info("  [SEARCH] 执行搜索 [%d/%d]: %s", i+1, len(queries), query)
            try:
                results = self.search_client.search(query, num_results=3)
                all_results.extend(results)
                logger.info("           找到 %d 条结果", len(results))
                # 如果已有足够结果，停止搜索
                if len(all_results) >= 3:
                    logger.info("  [SEARCH] 已有足够结果，跳过后续查询")
                    break
            except Exception as e:
                logger.warning("  [SEARCH] 查询失败: %s", e)
                continue

        if not all_results:
            logger.warning("  [FAIL] 未找到搜索结果")
            raise ValueError(f"网络搜索未找到关于「{location.name}」的信息")

        logger.info("  [SEARCH] 共收集 %d 条搜索结果", len(all_results))

        # 3. 用 LLM 解析搜索结果
        logger.info("  [LLM] 调用 LLM 解析搜索结果...")
        t0 = __import__('time').time()
        record = self._parse_search_results(
            location, all_results, spot_categories, known_places
        )
        elapsed = __import__('time').time() - t0
        logger.info("  [LLM] 解析完成 (%.1fs)", elapsed)

        # 4. 自动计算 altitude_risk
        record["altitude_risk"] = self._compute_altitude_risk(record)

        logger.info("  [RECORD] 生成记录:")
        for key, value in record.items():
            logger.info("           %s: %s", key, value)

        logger.info("  [DONE] 补全完成: %s", location.name)
        return record

    def _build_queries(self, location: ExtractedLocation) -> list[str]:
        """构建搜索查询列表 - 使用简洁关键词提高成功率"""
        queries = []
        name = location.name

        # 第一个查询：最简洁，优先尝试
        if location.type == "Place":
            queries.append(f"{name} 海拔")
            queries.append(f"{name} 百科")
        elif location.type == "Spot":
            queries.append(f"{name} 景点")
            queries.append(f"{name} 百科")
        elif location.type == "Waypoint":
            queries.append(f"{name} 海拔")
            queries.append(f"{name} 坐标")

        return queries

    def _parse_search_results(
        self,
        location: ExtractedLocation,
        results: list[SearchResult],
        spot_categories: list[str] | None,
        known_places: list[str] | None,
    ) -> dict:
        """用 LLM 从搜索结果中提取结构化字段"""
        # 拼接搜索结果
        search_text = "\n\n".join(
            f"【{r.title}】\n{r.snippet}\n来源: {r.url}"
            for r in results[:10]
        )

        categories = spot_categories or [
            "雪山", "草原", "湖泊", "峡谷", "森林", "温泉", "花海",
            "冰川", "河流", "古镇", "寺庙", "碉楼", "牧场", "观景台",
            "湿地", "石林", "野生动物", "星空营地"
        ]

        places = known_places or []

        system_prompt = ENRICH_PROMPT.format(
            name=location.name,
            location_type=location.type,
            context=location.context or "无",
            search_results=search_text,
            spot_categories="、".join(categories),
            known_places="、".join(places) if places else "无",
        )

        raw_json = self._call_llm(system_prompt, "请根据搜索结果生成数据记录。")
        return self._parse_json(raw_json)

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

    def _parse_json(self, raw: str) -> dict:
        """从 LLM 输出中提取 JSON"""
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```\s*$", "", cleaned)

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError:
                    pass
            raise ValueError(f"无法解析 LLM 返回的 JSON:\n{raw[:500]}")

    def _compute_altitude_risk(self, record: dict) -> str:
        """根据海拔自动计算风险等级"""
        altitude = record.get("altitude") or record.get("avg_altitude", 0)
        if altitude < 3000:
            return "低"
        elif altitude < 4000:
            return "中"
        elif altitude < 5000:
            return "高"
        else:
            return "极高"
