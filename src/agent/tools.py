"""Agent 工具函数 — 包装 L1/L2 查询供 LLM 调用"""

import logging
from typing import Optional

from ..l1.data_layer import DataLayer
from ..l2.engine import RouteEngine, RouteEnhancer
from ..l2.models import Preference, QueryRequest, RouteResponse

logger = logging.getLogger("agent")


class AgentTools:
    """Agent 可调用的工具集"""

    def __init__(self, data_layer: DataLayer, engine: RouteEngine):
        self.data = data_layer
        self.engine = engine

    def search_places(self, keyword: str) -> list[dict]:
        """搜索地名，返回候选城镇列表"""
        nodes = self.data.fuzzy_find_node(keyword)
        results = []
        for node in nodes:
            if node.type == "Place":
                results.append({
                    "id": node.id,
                    "name": node.name,
                    "level": node.data.get("level", ""),
                    "altitude": node.data.get("avg_altitude", 0),
                })
        # 如果没有 Place 结果，返回所有匹配
        if not results:
            for node in nodes:
                results.append({
                    "id": node.id,
                    "name": node.name,
                    "type": node.type,
                })
        return results

    def get_place_info(self, place_id: str) -> dict:
        """获取城镇详细信息"""
        node = self.data.get_node(place_id)
        if not node:
            return {"error": f"节点 {place_id} 不存在"}
        return {
            "id": node.id,
            "name": node.name,
            "type": node.type,
            "altitude": node.data.get("altitude") or node.data.get("avg_altitude", 0),
            "altitude_risk": node.data.get("altitude_risk", ""),
            "has_accommodation": node.data.get("has_accommodation", False),
            "has_fuel": node.data.get("has_fuel", False),
            "has_hospital": node.data.get("has_hospital", False),
        }

    def search_spots(
        self,
        category: Optional[str] = None,
        altitude_risk: Optional[str] = None,
    ) -> list[dict]:
        """搜索景点，可按类别和海拔过滤"""
        filters = {"type": "Spot"}
        if category:
            filters["category"] = category
        if altitude_risk:
            filters["altitude_risk"] = altitude_risk

        nodes = self.data.get_nodes_by_filter(filters)
        results = []
        for node in nodes[:20]:
            results.append({
                "id": node.id,
                "name": node.name,
                "category": node.data.get("category", []),
                "altitude": node.data.get("altitude", 0),
                "altitude_risk": node.data.get("altitude_risk", ""),
                "scenic_score": node.data.get("scenic_score", 0),
                "near_place": node.data.get("near_place", ""),
            })
        return results

    def plan_route(
        self,
        start: str,
        end: Optional[str] = None,
        days: Optional[int] = None,
        preference: str = "scenic",
        must_include_categories: Optional[list[str]] = None,
        altitude_risk: Optional[list[str]] = None,
        road_grade: Optional[list[str]] = None,
    ) -> dict:
        """调用 L2 引擎规划路线，返回增强格式结果"""
        logger.info("    🗺️  路线规划参数: start=%s, end=%s, days=%s, pref=%s",
                     start, end, days, preference)
        if must_include_categories:
            logger.info("         必含景点: %s", must_include_categories)
        if altitude_risk:
            logger.info("         海拔限制: %s", altitude_risk)
        if road_grade:
            logger.info("         道路等级: %s", road_grade)

        # 解析起点名称到 id
        start_node = self.data.find_node_by_name(start)
        if not start_node:
            candidates = self.data.fuzzy_find_node(start)
            places = [n for n in candidates if n.type == "Place"]
            if places:
                start_node = places[0]
            elif candidates:
                start_node = candidates[0]
            else:
                logger.warning("    ❌ 无法识别起点「%s」", start)
                return {"error": f"无法识别起点「{start}」"}

        start_id = start_node.id
        logger.info("    📍 起点解析: %s → %s", start, start_id)

        # 解析终点
        end_id = None
        if end:
            end_node = self.data.find_node_by_name(end)
            if not end_node:
                candidates = self.data.fuzzy_find_node(end)
                places = [n for n in candidates if n.type == "Place"]
                if places:
                    end_node = places[0]
            if end_node:
                end_id = end_node.id
                logger.info("    📍 终点解析: %s → %s", end, end_id)

        # 构造约束
        constraints = {}
        if altitude_risk:
            constraints["altitude_risk"] = altitude_risk
        if road_grade:
            constraints["road_grade"] = road_grade

        # 构造 must_include
        must_include = {}
        if must_include_categories:
            must_include["category"] = must_include_categories

        # 构造 QueryRequest
        pref = Preference.SCENIC
        pref_map = {
            "scenic": Preference.SCENIC,
            "comfort": Preference.COMFORT,
            "adventure": Preference.ADVENTURE,
        }
        if preference in pref_map:
            pref = pref_map[preference]

        request = QueryRequest(
            start=start_id,
            end=end_id,
            days=days,
            preference=pref,
            must_include=must_include,
            constraints=constraints,
        )

        # 调用引擎
        logger.info("    ⚙️  调用 L2 引擎...")
        try:
            results = self.engine.query(request)
        except Exception as e:
            logger.error("    ❌ 引擎异常: %s", e)
            return {"error": f"规划失败: {str(e)}"}

        if not results:
            logger.warning("    ⚠️  未找到满足条件的路线")
            return {"error": "没有找到满足条件的路线，建议放宽约束条件"}

        logger.info("    🎯 引擎返回 %d 条路线", len(results))

        # 使用 RouteEnhancer 增强结果
        enhancer = RouteEnhancer(self.data)
        enhanced_routes = []
        formatted_texts = []

        for r in results[:3]:
            resp = enhancer.enhance(r)
            enhanced_routes.append(_route_response_to_dict(resp))
            formatted_texts.append(format_route_text(resp))

        return {
            "routes": enhanced_routes,
            "formatted": "\n\n".join(formatted_texts),
            "query": {
                "start": start_node.name,
                "end": self._resolve_name(end_id) if end_id else None,
                "days": days,
                "preference": preference,
            },
        }

    def _resolve_name(self, node_id: str) -> str:
        """将节点 id 解析为中文名"""
        if not node_id:
            return ""
        node = self.data.get_node(node_id)
        return node.name if node else node_id


def _route_response_to_dict(resp: RouteResponse) -> dict:
    """将 RouteResponse 转为可序列化的 dict"""
    from dataclasses import fields as dc_fields

    def _obj_to_dict(obj):
        if hasattr(obj, '__dataclass_fields__'):
            return {f.name: _obj_to_dict(getattr(obj, f.name)) for f in dc_fields(obj)}
        elif isinstance(obj, list):
            return [_route_response_to_dict(item) if hasattr(item, '__dataclass_fields__') else item for item in obj]
        return obj

    return _obj_to_dict(resp)


def format_route_text(resp: RouteResponse) -> str:
    """将 RouteResponse 格式化为用户要求的文本格式"""
    lines = []

    # 总时长
    lines.append(f"总时长：{resp.total_days}天，途经{resp.town_count}个城市(镇)休整处。")

    # 总路程 + 道路等级分布
    road = resp.road_breakdown
    road_parts = []
    if road.highway_km > 0:
        road_parts.append(f"高速{road.highway_km:.0f}公里")
    if road.national_road_km > 0:
        road_parts.append(f"国道{road.national_road_km:.0f}公里")
    if road.provincial_road_km > 0:
        road_parts.append(f"省道{road.provincial_road_km:.0f}公里")
    if road.rural_road_km > 0:
        road_parts.append(f"乡道{road.rural_road_km:.0f}公里")
    road_str = "，".join(road_parts) if road_parts else "暂无数据"
    lines.append(f"总路程：{resp.total_km:.0f}公里，其中{road_str}。")

    # 海拔状况
    elev = resp.elevation
    if resp.passes:
        pass_names = [p.name for p in resp.passes]
        lines.append(
            f"海拔状况：全程海拔{elev.min_altitude:.0f}米至{elev.max_altitude:.0f}米，"
            f"经过{'、'.join(pass_names)}等垭口。"
        )
    else:
        lines.append(
            f"海拔状况：全程海拔{elev.min_altitude:.0f}米至{elev.max_altitude:.0f}米，"
            f"平均海拔{elev.avg_altitude:.0f}米。"
        )

    # 详细路程
    lines.append("")
    lines.append("详细路程：")
    for dp in resp.daily_plans:
        day_line = f"Day {dp.day}: 从{dp.start_place}出发到{dp.end_place}"

        # 途经景点
        if dp.spots_visited:
            day_line += f"，途经{'、'.join(dp.spots_visited)}"

        # 垭口
        if dp.passes:
            pass_info = [f"{p.name}({p.altitude:.0f}米)" for p in dp.passes]
            day_line += f"，翻越{'、'.join(pass_info)}"

        # 最高海拔
        if dp.max_altitude > 0:
            day_line += f"，最高海拔{dp.max_altitude:.0f}米"

        lines.append(day_line)

    return "\n".join(lines)
