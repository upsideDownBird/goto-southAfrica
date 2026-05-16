"""L2计算引擎主类"""

from typing import Optional

from ..l1.data_layer import DataLayer
from .models import (
    QueryRequest, RouteResult, DailyPlan,
    RoadGradeBreakdown, ElevationInfo, PassInfo,
    DayDetail, RouteResponse,
)
from .path_finder import ConstrainedPathFinder
from .loop_planner import LoopRoutePlanner
from .scorer import RouteScorer


class RouteEngine:
    """L2计算引擎主类"""

    def __init__(self, data_layer: DataLayer):
        """
        初始化引擎

        Args:
            data_layer: L1数据层实例
        """
        self.data = data_layer
        self.path_finder = ConstrainedPathFinder(data_layer)
        self.loop_planner = LoopRoutePlanner(data_layer)
        self.scorer = RouteScorer(data_layer)

    def query(self, request: QueryRequest) -> list[RouteResult]:
        """
        处理查询请求

        Args:
            request: 查询请求

        Returns:
            路线方案列表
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
        # 搜索满足约束的路径
        paths = self.path_finder.find_paths(
            start_id=request.start,
            end_id=request.end,
            constraints=request.constraints,
            must_include=request.must_include,
            top_k=10
        )

        # 评分排序
        results = []
        for i, path in enumerate(paths):
            node_ids = [n.id for n in path.nodes]

            # 计算总时间（行驶时间 + 景点游玩时间）
            visit_hours = sum(
                n.data.get('visit_hours', 2)
                for n in path.nodes
                if n.type == 'Spot'
            )
            total_hours = path.total_hours + visit_hours

            score = self.scorer.calculate_score(
                node_ids,
                request.preference.value,
                total_hours=total_hours
            )

            # 生成摘要
            summary = self._generate_path_summary(path)

            # 提取景点
            spots = self._extract_spots(node_ids)

            # 获取最高风险等级
            max_risk = self._get_max_risk(node_ids)

            results.append(RouteResult(
                route_id=f"route_{i + 1}",
                nodes=node_ids,
                total_score=score,
                total_hours=path.total_hours,
                total_km=path.total_km,
                daily_plans=[],
                summary=summary,
                included_spots=spots,
                max_altitude_risk=max_risk
            ))

        # 按评分排序
        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:10]

    def _handle_loop_query(self, request: QueryRequest) -> list[RouteResult]:
        """处理环线查询"""
        loops = self.loop_planner.plan_loop(
            start_id=request.start,
            days=request.days,
            preference=request.preference.value,
            constraints=request.constraints,
            must_include=request.must_include,
            top_k=5
        )

        results = []
        for i, loop in enumerate(loops):
            score = self.scorer.calculate_score(
                loop['route'],
                request.preference.value,
                loop['daily_plans']
            )

            results.append(RouteResult(
                route_id=f"loop_{i + 1}",
                nodes=loop['route'],
                total_score=score,
                total_hours=loop['total_hours'],
                total_km=loop['total_km'],
                daily_plans=loop['daily_plans'],
                summary=loop['summary'],
                included_spots=loop['spots'],
                max_altitude_risk=loop['max_risk']
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results

    def _handle_nearby_query(self, request: QueryRequest) -> list[RouteResult]:
        """处理附近搜索查询"""
        # 计算搜索范围（默认8小时）
        max_hours = request.constraints.get('max_hours', 8)

        # 搜索可达的景点
        reachable = self.data.get_reachable(
            start_id=request.start,
            max_cost=max_hours,
            cost_type='time',
            constraints=request.constraints
        )

        # 过滤只保留景点
        spot_paths = []
        for path in reachable:
            if path.nodes and path.nodes[-1].type == 'Spot':
                # 检查must_include约束
                if self._check_must_include(path, request.must_include):
                    spot_paths.append(path)

        # 评分排序
        results = []
        for i, path in enumerate(spot_paths):
            node_ids = [n.id for n in path.nodes]
            score = self.scorer.calculate_score(
                node_ids,
                request.preference.value
            )

            summary = f"从{self.data.get_node(request.start).name}出发，"
            summary += f"{path.total_hours:.1f}小时到达{path.nodes[-1].name}"

            results.append(RouteResult(
                route_id=f"nearby_{i + 1}",
                nodes=node_ids,
                total_score=score,
                total_hours=path.total_hours,
                total_km=path.total_km,
                daily_plans=[],
                summary=summary,
                included_spots=[path.nodes[-1].name],
                max_altitude_risk=self._get_max_risk(node_ids)
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:10]

    def _check_must_include(self, path, must_include: dict) -> bool:
        """检查路径是否满足must_include约束"""
        if not must_include:
            return True

        required_categories = set(must_include.get('category', []))
        if not required_categories:
            return True

        visited_categories = set()
        for node in path.nodes:
            if node.type == 'Spot':
                visited_categories.update(node.data.get('category', []))

        return required_categories.issubset(visited_categories)

    def _generate_path_summary(self, path) -> str:
        """生成路径摘要"""
        if not path.nodes:
            return ""

        start = path.nodes[0]
        end = path.nodes[-1]

        # 提取沿途景点
        spots = [n.name for n in path.nodes if n.type == 'Spot']

        summary = f"从{start.name}到{end.name}"
        if spots:
            summary += f"，途经{'、'.join(spots[:3])}"
        summary += f"，全程{path.total_hours:.1f}小时，{path.total_km:.1f}公里"

        return summary

    def _extract_spots(self, node_ids: list[str]) -> list[str]:
        """提取路线中的景点"""
        spots = []
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spots.append(node.name)
        return spots

    def _get_max_risk(self, node_ids: list[str]) -> str:
        """获取路线上的最高风险等级"""
        nodes = []
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if node:
                nodes.append(node)

        risk_order = {"低": 0, "中": 1, "高": 2, "极高": 3}
        max_risk = "低"
        max_risk_value = 0

        for node in nodes:
            risk = node.data.get('altitude_risk', '低')
            risk_value = risk_order.get(risk, 0)
            if risk_value > max_risk_value:
                max_risk_value = risk_value
                max_risk = risk

        return max_risk


class RouteEnhancer:
    """将 RouteResult 增强为 RouteResponse，补充道路等级、海拔、垭口等信息"""

    HOURS_PER_DAY = 8

    def __init__(self, data_layer: DataLayer):
        self.data = data_layer

    def enhance(self, result: RouteResult) -> RouteResponse:
        """将 RouteResult 转换为 RouteResponse"""
        # 如果没有每日行程（path/nearby查询），先生成
        daily_plans = result.daily_plans
        if not daily_plans and result.nodes:
            daily_plans = self._split_path_to_days(result.nodes, result.total_hours)

        # 构建每日详情
        day_details = []
        for dp in daily_plans:
            day_details.append(self._build_day_detail(dp))

        # 全程道路等级分布
        all_edges = []
        for dp in daily_plans:
            if hasattr(dp, 'edges'):
                all_edges.extend(dp.edges)
            elif isinstance(dp, dict):
                all_edges.extend(dp.get('edges', []))
        road_breakdown = self._compute_road_breakdown(all_edges)

        # 全程海拔
        elevation = self._compute_elevation(result.nodes)

        # 全程垭口
        passes = self._extract_passes(result.nodes)

        # 住宿城镇数
        overnight_set = set()
        for dd in day_details:
            if dd.overnight_place:
                overnight_set.add(dd.overnight_place)

        return RouteResponse(
            route_id=result.route_id,
            total_days=len(day_details),
            total_km=round(result.total_km, 1),
            total_hours=round(result.total_hours, 1),
            town_count=len(overnight_set),
            road_breakdown=road_breakdown,
            elevation=elevation,
            passes=passes,
            daily_plans=day_details,
            included_spots=result.included_spots,
            max_altitude_risk=result.max_altitude_risk,
            total_score=result.total_score,
            nodes=result.nodes,
        )

    def _build_day_detail(self, dp) -> DayDetail:
        """构建单日行程详情"""
        if hasattr(dp, '__dict__'):
            nodes = dp.nodes
            edges = dp.edges if hasattr(dp, 'edges') else []
            hours = dp.hours
            km = dp.km
            overnight = dp.overnight_place
            spots = dp.spots_visited
            day = dp.day
        elif isinstance(dp, dict):
            nodes = dp.get('nodes', [])
            edges = dp.get('edges', [])
            hours = dp.get('hours', 0)
            km = dp.get('km', 0)
            overnight = dp.get('overnight_place', '')
            spots = dp.get('spots_visited', [])
            day = dp.get('day', 0)
        else:
            return DayDetail()

        # 解析中文名
        start_name = self._resolve_name(nodes[0]) if nodes else ""
        end_name = self._resolve_name(nodes[-1]) if nodes else ""
        overnight_name = self._resolve_name(overnight)

        # 道路等级
        road_breakdown = self._compute_road_breakdown(edges)

        # 海拔
        elevation = self._compute_elevation(nodes)

        # 垭口
        passes = self._extract_passes(nodes)

        # 最高海拔点
        max_name, max_alt = self._find_highest_point(nodes)

        return DayDetail(
            day=day,
            start_place=start_name,
            end_place=end_name,
            nodes=nodes,
            hours=round(hours, 1),
            km=round(km, 1),
            overnight_place=overnight_name,
            spots_visited=spots,
            road_breakdown=road_breakdown,
            elevation=elevation,
            passes=passes,
            max_altitude=round(max_alt, 0),
            max_altitude_point=max_name,
        )

    def _compute_road_breakdown(self, edge_ids: list) -> RoadGradeBreakdown:
        """按道路等级计算距离分布"""
        breakdown = RoadGradeBreakdown()
        for edge_id in edge_ids:
            edge_data = self._get_edge_data(edge_id)
            if not edge_data:
                continue
            km = edge_data.get('distance_km', 0)
            grade = edge_data.get('grade', '')
            if grade == '高速':
                breakdown.highway_km += km
            elif grade in ('国道', '国省道'):
                breakdown.national_road_km += km
            elif grade == '省道':
                breakdown.provincial_road_km += km
            elif grade in ('乡道', '县乡道', '小路'):
                breakdown.rural_road_km += km
        breakdown.highway_km = round(breakdown.highway_km, 1)
        breakdown.national_road_km = round(breakdown.national_road_km, 1)
        breakdown.provincial_road_km = round(breakdown.provincial_road_km, 1)
        breakdown.rural_road_km = round(breakdown.rural_road_km, 1)
        return breakdown

    def _get_edge_data(self, edge_id: str) -> dict:
        """通过边id获取边数据"""
        for _, _, data in self.data.G.edges(data=True):
            if data.get('id') == edge_id:
                return data
        return {}

    def _compute_elevation(self, node_ids: list) -> ElevationInfo:
        """计算海拔统计"""
        altitudes = []
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if not node:
                continue
            alt = node.data.get('avg_altitude') or node.data.get('altitude', 0)
            if alt:
                altitudes.append(alt)
        if not altitudes:
            return ElevationInfo()
        return ElevationInfo(
            min_altitude=round(min(altitudes), 0),
            max_altitude=round(max(altitudes), 0),
            avg_altitude=round(sum(altitudes) / len(altitudes), 0),
        )

    def _extract_passes(self, node_ids: list) -> list:
        """提取垭口信息"""
        passes = []
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if not node or node.type != 'Waypoint':
                continue
            if node.data.get('type') in ('垭口', '达坂', '山口'):
                passes.append(PassInfo(
                    name=node.name,
                    altitude=node.data.get('altitude', 0),
                    altitude_risk=node.data.get('altitude_risk', '低'),
                ))
        return passes

    def _find_highest_point(self, node_ids: list) -> tuple:
        """找到最高海拔点"""
        max_alt = 0
        max_name = ""
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if not node:
                continue
            alt = node.data.get('avg_altitude') or node.data.get('altitude', 0)
            if alt and alt > max_alt:
                max_alt = alt
                max_name = node.name
        return max_name, max_alt

    def _resolve_name(self, node_id: str) -> str:
        """节点id转中文名"""
        if not node_id:
            return ""
        node = self.data.get_node(node_id)
        return node.name if node else node_id

    def _split_path_to_days(self, node_ids: list, total_hours: float) -> list:
        """将单条路径按每日8小时分割为多个DailyPlan"""
        if not node_ids:
            return []

        # 计算每段的时长
        segments = []
        for i in range(len(node_ids) - 1):
            paths = self.data.find_paths(node_ids[i], node_ids[i + 1])
            if paths:
                seg_edges = [e.id for e in paths[0].edges]
                segments.append({
                    'from': node_ids[i],
                    'to': node_ids[i + 1],
                    'hours': paths[0].total_hours,
                    'km': paths[0].total_km,
                    'edges': seg_edges,
                })

        if not segments:
            # 无法计算分段，返回单日
            return [DailyPlan(
                day=1,
                nodes=node_ids,
                hours=total_hours,
                km=0,
                overnight_place=node_ids[-1],
                spots_visited=self._extract_spots_from_nodes(node_ids),
            )]

        # 按8小时分段
        daily_plans = []
        current_day = 1
        current_nodes = [segments[0]['from']]
        current_edges = []
        current_hours = 0
        current_km = 0

        for seg in segments:
            if current_hours + seg['hours'] > self.HOURS_PER_DAY and len(current_nodes) > 1:
                overnight = self._find_nearest_place(current_nodes[-1])
                daily_plans.append(DailyPlan(
                    day=current_day,
                    nodes=current_nodes,
                    hours=round(current_hours, 1),
                    km=round(current_km, 1),
                    overnight_place=overnight,
                    spots_visited=self._extract_spots_from_nodes(current_nodes),
                    edges=current_edges,
                ))
                current_day += 1
                current_nodes = [seg['from']]
                current_edges = []
                current_hours = 0
                current_km = 0

            current_nodes.append(seg['to'])
            current_edges.extend(seg['edges'])
            current_hours += seg['hours']
            current_km += seg['km']

        # 最后一天
        if current_nodes:
            overnight = self._find_nearest_place(current_nodes[-1])
            daily_plans.append(DailyPlan(
                day=current_day,
                nodes=current_nodes,
                hours=round(current_hours, 1),
                km=round(current_km, 1),
                overnight_place=overnight,
                spots_visited=self._extract_spots_from_nodes(current_nodes),
                edges=current_edges,
            ))

        return daily_plans

    def _find_nearest_place(self, node_id: str) -> str:
        """找到最近的有住宿的城镇"""
        node = self.data.get_node(node_id)
        if node and node.type == 'Place' and node.data.get('has_accommodation'):
            return node_id
        # BFS
        from collections import deque
        visited = {node_id}
        queue = deque([(node_id, 0)])
        while queue:
            current, steps = queue.popleft()
            if steps >= 3:
                continue
            for _, neighbor_id, _ in self.data.G.edges(current, data=True):
                if neighbor_id in visited:
                    continue
                visited.add(neighbor_id)
                neighbor = self.data.get_node(neighbor_id)
                if neighbor and neighbor.type == 'Place' and neighbor.data.get('has_accommodation'):
                    return neighbor_id
                queue.append((neighbor_id, steps + 1))
        return node_id

    def _extract_spots_from_nodes(self, node_ids: list) -> list:
        """提取节点中的景点名"""
        spots = []
        for node_id in node_ids:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spots.append(node.name)
        return spots
