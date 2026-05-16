"""L2路径搜索算法"""

import heapq
from typing import Optional

from ..l1.data_layer import DataLayer
from ..l1.models import Node, Edge, Path
from .constraints import ConstraintChecker


class ConstrainedPathFinder:
    """带多约束的路径搜索器"""

    def __init__(self, data_layer: DataLayer):
        self.data = data_layer
        self.checker = ConstraintChecker()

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

        Args:
            start_id: 起点节点id
            end_id: 终点节点id
            constraints: 约束条件
            must_include: 必须包含的条件
            top_k: 返回路径数量

        Returns:
            满足约束的路径列表
        """
        if constraints is None:
            constraints = {}
        if must_include is None:
            must_include = {}

        # 分类约束
        node_constraints, edge_constraints, path_constraints = \
            self.checker.categorize_constraints(constraints)

        # 合并must_include到path_constraints
        path_constraints.update(must_include)

        # 使用Yen's K最短路径算法
        paths = self._find_k_shortest_paths(
            start=start_id,
            end=end_id,
            k=top_k * 2,  # 多找一些，后续过滤
            node_constraints=node_constraints,
            edge_constraints=edge_constraints
        )

        # 过滤不满足路径约束的路径
        filtered_paths = []
        for path in paths:
            if self.checker.check_path(path, path_constraints):
                filtered_paths.append(path)
                if len(filtered_paths) >= top_k:
                    break

        # 如果没有满足约束的路径，检查是否需要绕行
        if not filtered_paths and must_include.get('category'):
            # 找到骨架路径，然后尝试插入支路景点
            skeleton_paths = self._find_skeleton_paths(
                start_id, end_id, node_constraints, edge_constraints
            )
            for skeleton in skeleton_paths:
                detour_paths = self._insert_branch_visits(
                    skeleton,
                    set(must_include['category']),
                    node_constraints,
                    edge_constraints
                )
                filtered_paths.extend(detour_paths)
                if len(filtered_paths) >= top_k:
                    break

        return filtered_paths[:top_k]

    def _find_k_shortest_paths(
        self,
        start: str,
        end: str,
        k: int,
        node_constraints: dict,
        edge_constraints: dict
    ) -> list[Path]:
        """
        Yen's K最短路径算法

        Args:
            start: 起点
            end: 终点
            k: 路径数量
            node_constraints: 节点约束
            edge_constraints: 边约束

        Returns:
            K条最短路径
        """
        paths = []
        candidates = []  # (cost, counter, path)
        counter = 0

        # 找到第一条路径
        first_path = self._astar_with_constraints(
            start, end, node_constraints, edge_constraints
        )
        if not first_path:
            return []
        paths.append(first_path)

        for _ in range(1, k):
            prev_path = paths[-1]

            # 对前一条路径的每个节点生成偏离路径
            for i in range(len(prev_path.nodes) - 1):
                spur_node = prev_path.nodes[i]
                root_path = Path(
                    nodes=prev_path.nodes[:i + 1],
                    edges=prev_path.edges[:i] if i > 0 else [],
                    total_hours=sum(
                        e.data.get('duration_hr', 0)
                        for e in prev_path.edges[:i]
                    ) if i > 0 else 0,
                    total_km=sum(
                        e.data.get('distance_km', 0)
                        for e in prev_path.edges[:i]
                    ) if i > 0 else 0
                )

                # 临时移除已选路径的边
                removed_edges = self._remove_conflicting_edges(paths, root_path)

                # 从偏离节点搜索到终点
                spur_path = self._astar_with_constraints(
                    spur_node.id, end, node_constraints, edge_constraints
                )

                # 恢复移除的边
                self._restore_edges(removed_edges)

                if spur_path:
                    # 合并root_path和spur_path
                    total_path = self._merge_paths(root_path, spur_path)

                    # 检查是否重复
                    path_signature = tuple(n.id for n in total_path.nodes)
                    if not any(
                        tuple(n.id for n in p.nodes) == path_signature
                        for p in paths
                    ):
                        counter += 1
                        heapq.heappush(candidates, (total_path.total_hours, counter, total_path))

            if not candidates:
                break

            # 选择最优候选路径
            _, _, best = heapq.heappop(candidates)
            paths.append(best)

        return paths

    def _astar_with_constraints(
        self,
        start: str,
        end: str,
        node_constraints: dict,
        edge_constraints: dict
    ) -> Optional[Path]:
        """
        带约束的A*搜索

        Args:
            start: 起点
            end: 终点
            node_constraints: 节点约束
            edge_constraints: 边约束

        Returns:
            最短路径或None
        """
        visited = {}
        counter = 0
        # (f_score, counter, g_score, node_id, path_nodes, path_edges)
        heap = [(0, counter, 0, start, [], [])]

        while heap:
            _, _, g_score, node_id, path_nodes, path_edges = heapq.heappop(heap)

            if node_id == end:
                current_node = self.data.get_node(node_id)
                if current_node:
                    return Path(
                        nodes=path_nodes + [current_node],
                        edges=path_edges,
                        total_hours=g_score,
                        total_km=sum(e.data.get('distance_km', 0) for e in path_edges)
                    )

            if node_id in visited and visited[node_id] <= g_score:
                continue
            visited[node_id] = g_score

            current_node = self.data.get_node(node_id)
            if not current_node:
                continue

            # 检查节点约束
            if not self.checker.check_node(current_node, node_constraints):
                continue

            # 扩展邻居
            for _, neighbor_id, edge_data in self.data.G.edges(node_id, data=True):
                # 只走主干路
                if edge_data.get('is_branch', False):
                    continue

                # 检查边约束
                if not self.checker.check_edge(edge_data, edge_constraints):
                    continue

                edge_cost = edge_data.get('duration_hr', 0)
                new_g_score = g_score + edge_cost

                # 启发式函数：估计到终点的距离
                h_score = self._heuristic(neighbor_id, end)
                new_f_score = new_g_score + h_score

                edge = Edge(
                    id=edge_data.get('id', ''),
                    from_id=node_id,
                    to_id=neighbor_id,
                    data=edge_data
                )

                counter += 1
                heapq.heappush(heap, (
                    new_f_score,
                    counter,
                    new_g_score,
                    neighbor_id,
                    path_nodes + [current_node],
                    path_edges + [edge]
                ))

        return None

    def _heuristic(self, node_id: str, end_id: str) -> float:
        """
        启发式函数：估计两点间的最短时间

        使用直线距离除以最大可能速度，确保不会高估（可接纳性）
        """
        node = self.data.get_node(node_id)
        end = self.data.get_node(end_id)

        if not node or not end:
            return 0

        # 计算直线距离（简化版，使用欧几里得距离）
        lat1, lng1 = node.data.get('lat', 0), node.data.get('lng', 0)
        lat2, lng2 = end.data.get('lat', 0), end.data.get('lng', 0)

        # 简化的距离计算（度转公里）
        distance = ((lat2 - lat1) ** 2 + (lng2 - lng1) ** 2) ** 0.5 * 111

        # 使用最大可能速度120km/h，确保不会高估（可接纳性）
        MAX_SPEED = 120
        return distance / MAX_SPEED

    def _remove_conflicting_edges(self, paths: list[Path], root_path: Path) -> list:
        """临时移除已选路径的边

        Yen's算法要求：移除从root_path中所有节点出发的边，这些边在已选路径中出现过
        """
        removed = []
        root_node_ids = {node.id for node in root_path.nodes}

        for path in paths:
            for edge in path.edges:
                # 移除从root_path中任意节点出发的边
                if edge.from_id in root_node_ids:
                    if self.data.G.has_edge(edge.from_id, edge.to_id):
                        edge_data = self.data.G.edges[edge.from_id, edge.to_id]
                        self.data.G.remove_edge(edge.from_id, edge.to_id)
                        removed.append((edge.from_id, edge.to_id, edge_data))

        return removed

    def _restore_edges(self, removed_edges: list):
        """恢复移除的边"""
        for u, v, data in removed_edges:
            self.data.G.add_edge(u, v, **data)

    def _merge_paths(self, root_path: Path, spur_path: Path) -> Path:
        """合并两条路径"""
        # 去重：root_path的最后一个节点和spur_path的第一个节点相同
        merged_nodes = root_path.nodes + spur_path.nodes[1:]
        merged_edges = root_path.edges + spur_path.edges
        total_hours = root_path.total_hours + spur_path.total_hours
        total_km = root_path.total_km + spur_path.total_km

        return Path(
            nodes=merged_nodes,
            edges=merged_edges,
            total_hours=total_hours,
            total_km=total_km
        )

    def _find_skeleton_paths(
        self,
        start_id: str,
        end_id: str,
        node_constraints: dict,
        edge_constraints: dict
    ) -> list[Path]:
        """找到骨架路径（主干路）"""
        # 使用Dijkstra找到多条骨架路径
        return self._find_k_shortest_paths(
            start_id, end_id, 5, node_constraints, edge_constraints
        )

    def _insert_branch_visits(
        self,
        skeleton_path: Path,
        required_categories: set,
        node_constraints: dict,
        edge_constraints: dict
    ) -> list[Path]:
        """
        在骨架路径中插入支路景点访问

        Args:
            skeleton_path: 骨架路径
            required_categories: 必须包含的景点类型
            node_constraints: 节点约束
            edge_constraints: 边约束

        Returns:
            包含支路景点的路径列表
        """
        # 找出所有可达的支路景点
        available_spots = []
        for i, node in enumerate(skeleton_path.nodes):
            branch_edges = [
                (v, data) for _, v, data in self.data.G.edges(node.id, data=True)
                if data.get('is_branch', False)
            ]

            for neighbor_id, edge_data in branch_edges:
                spot = self.data.get_node(neighbor_id)
                if not spot or spot.type != 'Spot':
                    continue

                # 检查景点是否满足类型要求
                spot_categories = set(spot.data.get('category', []))
                if not spot_categories.intersection(required_categories):
                    continue

                # 检查节点约束
                if not self.checker.check_node(spot, node_constraints):
                    continue

                # 检查边约束
                if not self.checker.check_edge(edge_data, edge_constraints):
                    continue

                # 计算绕行成本（往返）
                return_edges = self.data.get_edges_between(spot.id, node.id)
                if return_edges:
                    return_edge = return_edges[0]
                    detour_hours = (
                        edge_data.get('duration_hr', 0) +
                        return_edge.data.get('duration_hr', 0)
                    )
                    detour_km = (
                        edge_data.get('distance_km', 0) +
                        return_edge.data.get('distance_km', 0)
                    )

                    # 计算价值（景点评分）
                    value = spot.data.get('scenic_score', 5)

                    available_spots.append({
                        'spot': spot,
                        'insert_after': i,
                        'detour_hours': detour_hours,
                        'detour_km': detour_km,
                        'value': value,
                        'ratio': value / detour_hours if detour_hours > 0 else 0,
                        'out_edge': edge_data,
                        'return_edge': return_edge.data
                    })

        if not available_spots:
            return []

        # 贪心选择：按价值/成本比排序，选择满足约束的景点
        available_spots.sort(key=lambda x: x['ratio'], reverse=True)

        selected = []
        covered_categories = set()

        for spot_info in available_spots:
            spot_categories = set(spot_info['spot'].data.get('category', []))
            new_categories = spot_categories - covered_categories

            if new_categories:
                selected.append(spot_info)
                covered_categories.update(new_categories)

            # 检查是否已满足所有要求
            if covered_categories.issuperset(required_categories):
                break

        if not selected:
            return []

        # 生成绕行路径
        return self._build_detour_paths(skeleton_path, selected)

    def _build_detour_paths(
        self,
        skeleton_path: Path,
        selected_spots: list
    ) -> list[Path]:
        """生成绕行路径"""
        # 按插入位置分组
        spots_by_position = {}
        for spot_info in selected_spots:
            pos = spot_info['insert_after']
            if pos not in spots_by_position:
                spots_by_position[pos] = []
            spots_by_position[pos].append(spot_info)

        # 构建新路径
        new_nodes = []
        new_edges = []
        new_hours = 0
        new_km = 0

        for i, node in enumerate(skeleton_path.nodes):
            new_nodes.append(node)

            # 检查是否需要在此位置插入支路
            if i in spots_by_position:
                for spot_info in spots_by_position[i]:
                    spot = spot_info['spot']

                    # 添加去程边
                    out_edge = Edge(
                        id=spot_info['out_edge'].get('id', ''),
                        from_id=node.id,
                        to_id=spot.id,
                        data=spot_info['out_edge']
                    )
                    new_edges.append(out_edge)
                    new_hours += spot_info['out_edge'].get('duration_hr', 0)
                    new_km += spot_info['out_edge'].get('distance_km', 0)

                    # 添加景点节点
                    new_nodes.append(spot)

                    # 添加返程边
                    return_edge = Edge(
                        id=spot_info['return_edge'].get('id', ''),
                        from_id=spot.id,
                        to_id=node.id,
                        data=spot_info['return_edge']
                    )
                    new_edges.append(return_edge)
                    new_hours += spot_info['return_edge'].get('duration_hr', 0)
                    new_km += spot_info['return_edge'].get('distance_km', 0)

                    # 添加景点游玩时间
                    visit_hours = spot.data.get('visit_hours', 2)
                    new_hours += visit_hours

            # 添加主干路边
            if i < len(skeleton_path.edges):
                edge = skeleton_path.edges[i]
                new_edges.append(edge)
                new_hours += edge.data.get('duration_hr', 0)
                new_km += edge.data.get('distance_km', 0)

        return [Path(
            nodes=new_nodes,
            edges=new_edges,
            total_hours=new_hours,
            total_km=new_km
        )]
