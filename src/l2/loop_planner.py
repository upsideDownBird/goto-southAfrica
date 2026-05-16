"""L2环线规划算法"""

from typing import Optional

from ..l1.data_layer import DataLayer
from ..l1.models import Node, Path
from .constraints import ConstraintChecker
from .models import DailyPlan


class LoopRoutePlanner:
    """多日环线规划器"""

    HOURS_PER_DAY = 8  # 每日有效行驶时间

    def __init__(self, data_layer: DataLayer):
        self.data = data_layer
        self.checker = ConstraintChecker()

    def plan_loop(
        self,
        start_id: str,
        days: int,
        preference: str,
        constraints: dict = None,
        must_include: dict = None,
        top_k: int = 5
    ) -> list[dict]:
        """
        多日环线规划

        Args:
            start_id: 起点节点id
            days: 天数
            preference: 偏好 "scenic" | "comfort" | "adventure"
            constraints: 约束条件
            must_include: 必须包含的条件
            top_k: 返回路线数量

        Returns:
            环线路线列表
        """
        if constraints is None:
            constraints = {}
        if must_include is None:
            must_include = {}

        # 1. 构建候选景点池
        candidates = self._build_candidate_spots(constraints, must_include)

        # 2. 生成多条环线
        routes = []
        for _ in range(top_k * 2):
            route = self._greedy_construct_loop(
                start_id, candidates, days, preference, constraints
            )
            if route:
                # 3. 2-opt优化
                optimized_route = self._two_opt_improve(route)

                # 4. 分割每日行程
                daily_plans = self._split_into_days(optimized_route, days, constraints)

                # 5. 计算总时长和距离
                total_hours, total_km = self._calculate_route_totals(optimized_route)

                # 6. 生成摘要
                summary = self._generate_summary(optimized_route, daily_plans)

                # 7. 提取景点信息
                spots = self._extract_spots(optimized_route)

                # 8. 获取最高风险等级
                max_risk = self._get_max_risk(optimized_route)

                routes.append({
                    'route': optimized_route,
                    'total_hours': total_hours,
                    'total_km': total_km,
                    'daily_plans': daily_plans,
                    'summary': summary,
                    'spots': spots,
                    'max_risk': max_risk
                })

        # 去重并返回top_k条
        unique_routes = self._deduplicate_routes(routes)
        return unique_routes[:top_k]

    def _build_candidate_spots(
        self,
        constraints: dict,
        must_include: dict
    ) -> list[Node]:
        """构建候选景点池"""
        spots = self.data.get_nodes_by_type('Spot')
        candidates = []

        # 分类约束
        node_constraints, edge_constraints, _ = \
            self.checker.categorize_constraints(constraints)

        for spot in spots:
            # 检查节点约束
            if not self.checker.check_node(spot, node_constraints):
                continue

            # 检查must_include中的category
            if must_include.get('category'):
                required_categories = set(must_include['category'])
                spot_categories = set(spot.data.get('category', []))
                if not spot_categories.intersection(required_categories):
                    continue

            candidates.append(spot)

        # 按评分排序
        candidates.sort(
            key=lambda s: s.data.get('scenic_score', 0),
            reverse=True
        )

        return candidates

    def _greedy_construct_loop(
        self,
        start_id: str,
        candidates: list[Node],
        days: int,
        preference: str,
        constraints: dict
    ) -> Optional[list[str]]:
        """
        贪心构造初始环线

        Args:
            start_id: 起点
            candidates: 候选景点列表
            days: 天数
            preference: 偏好
            constraints: 约束条件

        Returns:
            环线路线节点id列表
        """
        total_hours_budget = days * self.HOURS_PER_DAY
        route = [start_id]
        visited = {start_id}
        current = start_id
        remaining_hours = total_hours_budget

        # 最多尝试访问候选景点数量的2倍
        max_iterations = len(candidates) * 2

        for _ in range(max_iterations):
            if remaining_hours <= 0:
                break

            best_next = None
            best_ratio = -1
            best_nearest_place = None

            for spot in candidates:
                if spot.id in visited:
                    continue

                # 获取景点的最近主路节点
                near_place = spot.data.get('near_place')
                if not near_place:
                    continue

                # 计算到最近主路节点的路径
                path = self.data.find_paths(current, near_place, constraints)
                if not path:
                    continue

                # 计算支路时间（往返）
                branch_hours = self._get_branch_hours(near_place, spot.id)
                if branch_hours is None:
                    continue

                # 计算价值/成本比
                visit_hours = spot.data.get('visit_hours', 2)
                total_cost = path[0].total_hours + branch_hours + visit_hours

                if total_cost > remaining_hours:
                    continue

                value = self._calculate_value(spot, preference)
                ratio = value / total_cost if total_cost > 0 else 0

                # 检查是否能在剩余时间内返回起点
                return_path = self.data.find_paths(near_place, start_id, constraints)
                if not return_path:
                    continue
                return_hours = return_path[0].total_hours

                if total_cost + return_hours <= remaining_hours:
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_next = spot
                        best_nearest_place = near_place

            if not best_next:
                break

            # 添加到路线：先到最近主路节点，再到景点，再返回主路节点
            route.append(best_nearest_place)
            route.append(best_next.id)
            route.append(best_nearest_place)
            visited.add(best_next.id)

            # 更新剩余时间
            path = self.data.find_paths(current, best_nearest_place, constraints)
            branch_hours = self._get_branch_hours(best_nearest_place, best_next.id)
            visit_hours = best_next.data.get('visit_hours', 2)
            remaining_hours -= (path[0].total_hours + branch_hours + visit_hours)

            current = best_nearest_place

        # 返回起点
        if current != start_id:
            route.append(start_id)

        return route if len(route) > 2 else None

    def _get_branch_hours(self, near_place: str, spot_id: str) -> Optional[float]:
        """获取支路往返时间"""
        # 去程
        out_edges = self.data.get_edges_between(near_place, spot_id)
        if not out_edges:
            return None

        # 返程
        return_edges = self.data.get_edges_between(spot_id, near_place)
        if not return_edges:
            return None

        return out_edges[0].data.get('duration_hr', 0) + return_edges[0].data.get('duration_hr', 0)

    def _calculate_value(self, spot: Node, preference: str) -> float:
        """
        计算景点价值

        Args:
            spot: 景点节点
            preference: 偏好

        Returns:
            价值分数
        """
        scenic_score = spot.data.get('scenic_score', 5)

        if preference == 'scenic':
            return scenic_score * 1.0
        elif preference == 'comfort':
            # 舒适偏好：考虑海拔风险和访问难度
            risk_penalty = {
                '低': 0,
                '中': -0.5,
                '高': -1.0,
                '极高': -2.0
            }
            difficulty_penalty = {
                '轻松': 0,
                '一般': -0.3,
                '较难': -0.8,
                '极限': -1.5
            }
            risk = spot.data.get('altitude_risk', '低')
            difficulty = spot.data.get('access_difficulty', '一般')
            return scenic_score + risk_penalty.get(risk, 0) + difficulty_penalty.get(difficulty, 0)
        elif preference == 'adventure':
            # 冒险偏好：高难度和高海拔加分
            risk_bonus = {
                '低': 0,
                '中': 0.5,
                '高': 1.0,
                '极高': 1.5
            }
            difficulty_bonus = {
                '轻松': 0,
                '一般': 0.3,
                '较难': 0.8,
                '极限': 1.5
            }
            risk = spot.data.get('altitude_risk', '低')
            difficulty = spot.data.get('access_difficulty', '一般')
            return scenic_score + risk_bonus.get(risk, 0) + difficulty_bonus.get(difficulty, 0)

        return scenic_score

    def _two_opt_improve(
        self,
        route: list[str],
        max_iterations: int = 100
    ) -> list[str]:
        """
        2-opt局部优化

        Args:
            route: 原始路线
            max_iterations: 最大迭代次数

        Returns:
            优化后的路线
        """
        if len(route) <= 3:
            return route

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
                    new_route = route[:i] + route[i:j + 1][::-1] + route[j + 1:]
                    new_cost = self._calculate_route_cost(new_route)

                    if new_cost < current_cost:
                        route = new_route
                        improved = True

        return route

    def _calculate_route_cost(self, route: list[str]) -> float:
        """计算路线总成本（时间）"""
        total_cost = 0

        for i in range(len(route) - 1):
            from_id = route[i]
            to_id = route[i + 1]

            path = self.data.find_paths(from_id, to_id)
            if path:
                total_cost += path[0].total_hours
            else:
                # 如果找不到路径，返回一个大值
                return float('inf')

        return total_cost

    def _split_into_days(
        self,
        route: list[str],
        days: int,
        constraints: dict
    ) -> list[DailyPlan]:
        """
        将连续路径分割为每日行程

        Args:
            route: 路线路线节点id列表
            days: 天数
            constraints: 约束条件

        Returns:
            每日行程列表
        """
        daily_plans = []
        current_day = 1
        current_nodes = []
        current_edges = []
        current_hours = 0
        current_km = 0

        for i in range(len(route) - 1):
            from_id = route[i]
            to_id = route[i + 1]

            path = self.data.find_paths(from_id, to_id, constraints)
            if not path:
                continue

            path_hours = path[0].total_hours
            path_km = path[0].total_km

            # 检查是否超时
            if current_hours + path_hours > self.HOURS_PER_DAY and current_nodes:
                # 结束当前天
                overnight = self._find_nearest_accommodation(route[i])
                daily_plans.append(DailyPlan(
                    day=current_day,
                    nodes=current_nodes,
                    hours=current_hours,
                    km=current_km,
                    overnight_place=overnight,
                    spots_visited=self._extract_day_spots(current_nodes),
                    edges=current_edges
                ))

                current_day += 1
                current_nodes = [route[i]]
                current_edges = []
                current_hours = 0
                current_km = 0

            current_nodes.append(route[i + 1])
            current_edges.extend([e.id for e in path[0].edges])
            current_hours += path_hours
            current_km += path_km

        # 最后一天
        if current_nodes:
            overnight = self._find_nearest_accommodation(route[-1])
            daily_plans.append(DailyPlan(
                day=current_day,
                nodes=current_nodes,
                hours=current_hours,
                km=current_km,
                overnight_place=overnight,
                spots_visited=self._extract_day_spots(current_nodes),
                edges=current_edges
            ))

        return daily_plans

    def _find_nearest_accommodation(self, node_id: str, max_steps: int = 3) -> str:
        """使用BFS找到最近的有住宿的Place"""
        from collections import deque

        node = self.data.get_node(node_id)
        if node and node.type == 'Place' and node.data.get('has_accommodation'):
            return node_id

        # BFS搜索
        visited = {node_id}
        queue = deque([(node_id, 0)])

        while queue:
            current_id, steps = queue.popleft()
            if steps >= max_steps:
                continue

            for _, neighbor_id, data in self.data.G.edges(current_id, data=True):
                if neighbor_id in visited:
                    continue
                visited.add(neighbor_id)

                neighbor = self.data.get_node(neighbor_id)
                if neighbor and neighbor.type == 'Place' and neighbor.data.get('has_accommodation'):
                    return neighbor_id

                queue.append((neighbor_id, steps + 1))

        # 找不到则返回起点（兜底）
        return node_id

    def _extract_day_spots(self, nodes: list[str]) -> list[str]:
        """提取当日游览的景点"""
        spots = []
        for node_id in nodes:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spots.append(f"{node.name}({','.join(node.data.get('category', []))})")
        return spots

    def _calculate_route_totals(self, route: list[str]) -> tuple[float, float]:
        """计算路线总时长和总距离"""
        total_hours = 0
        total_km = 0

        for i in range(len(route) - 1):
            from_id = route[i]
            to_id = route[i + 1]

            path = self.data.find_paths(from_id, to_id)
            if path:
                total_hours += path[0].total_hours
                total_km += path[0].total_km

            # 如果是景点，添加游玩时间
            node = self.data.get_node(to_id)
            if node and node.type == 'Spot':
                total_hours += node.data.get('visit_hours', 2)

        return total_hours, total_km

    def _generate_summary(self, route: list[str], daily_plans: list[DailyPlan]) -> str:
        """生成路线摘要"""
        # 提取主要景点
        spots = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spots.append(node.name)

        # 生成摘要
        start = self.data.get_node(route[0])
        spot_names = '、'.join(spots[:3]) if spots else '沿途风景'

        summary = f"从{start.name}出发，"
        if len(daily_plans) > 1:
            summary += f"{len(daily_plans)}天环线，"
        summary += f"游览{spot_names}等景点"

        return summary

    def _extract_spots(self, route: list[str]) -> list[str]:
        """提取路线中的景点"""
        spots = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spots.append(node.name)
        return spots

    def _get_max_risk(self, route: list[str]) -> str:
        """获取路线上的最高风险等级"""
        nodes = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node:
                nodes.append(node)
        return self.checker.get_max_risk(nodes)

    def _deduplicate_routes(self, routes: list[dict]) -> list[dict]:
        """去重路线"""
        unique = []
        seen = set()

        for route in routes:
            route_key = tuple(route['route'])
            if route_key not in seen:
                seen.add(route_key)
                unique.append(route)

        return unique
