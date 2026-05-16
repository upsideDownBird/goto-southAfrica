"""L1数据层实现"""

import json
import os
from typing import Optional

import networkx as nx

from .models import Node, Edge, Path


class DataLayer:
    """
    L1数据层

    负责加载JSON数据文件，构建NetworkX有向图，提供数据查询接口
    """

    def __init__(self, data_dir: str):
        """
        初始化：加载所有JSON文件，构建NetworkX DiGraph

        Args:
            data_dir: 数据文件目录路径
        """
        self.data_dir = data_dir
        self.G = nx.DiGraph()
        self.nodes: dict[str, Node] = {}
        self.name_index: dict[str, dict] = {}
        self.ontology: dict = {}

        self._load_data()

    def _load_data(self):
        """加载所有数据文件"""
        # 1. 加载本体定义
        self._load_ontology()

        # 2. 加载节点数据
        self._load_places()
        self._load_spots()
        self._load_waypoints()

        # 3. 加载边数据
        self._load_roads()

        # 4. 加载名称索引
        self._load_name_index()

        # 5. 验证数据
        self._validate()

    def _load_json(self, filename: str) -> list | dict:
        """加载JSON文件"""
        filepath = os.path.join(self.data_dir, filename)
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _load_ontology(self):
        """加载本体定义"""
        self.ontology = self._load_json('ontology.json')

    def _load_places(self):
        """加载Place节点"""
        places = self._load_json('places.json')
        for place in places:
            node = Node(
                id=place['id'],
                type='Place',
                name=place['name'],
                data=place
            )
            self.nodes[node.id] = node
            node_data = {k: v for k, v in place.items() if k != 'type'}
            self.G.add_node(node.id, type='Place', **node_data)

    def _load_spots(self):
        """加载Spot节点"""
        spots = self._load_json('spots.json')
        for spot in spots:
            node = Node(
                id=spot['id'],
                type='Spot',
                name=spot['name'],
                data=spot
            )
            self.nodes[node.id] = node
            node_data = {k: v for k, v in spot.items() if k != 'type'}
            self.G.add_node(node.id, type='Spot', **node_data)

    def _load_waypoints(self):
        """加载Waypoint节点"""
        waypoints = self._load_json('waypoints.json')
        for wp in waypoints:
            node = Node(
                id=wp['id'],
                type='Waypoint',
                name=wp['name'],
                data=wp
            )
            self.nodes[node.id] = node
            node_data = {k: v for k, v in wp.items() if k != 'type'}
            self.G.add_node(node.id, type='Waypoint', **node_data)

    def _load_roads(self):
        """加载Road边"""
        roads = self._load_json('roads.json')
        for road in roads:
            edge = Edge(
                id=road['id'],
                from_id=road['from_id'],
                to_id=road['to_id'],
                data=road
            )
            edge_data = {k: v for k, v in road.items() if k not in ('from_id', 'to_id')}
            self.G.add_edge(
                road['from_id'],
                road['to_id'],
                **edge_data
            )

    def _load_name_index(self):
        """加载名称索引"""
        self.name_index = self._load_json('name_index.json')

    def _validate(self):
        """数据校验"""
        ontology = self.ontology

        # V1: 节点id唯一性
        node_ids = list(self.nodes.keys())
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("V1: 存在重复的节点id")

        # V2: Road的from_id和to_id必须已注册为节点
        for u, v, data in self.G.edges(data=True):
            if u not in self.nodes:
                raise ValueError(f"V2: Road引用不存在的节点 {u}")
            if v not in self.nodes:
                raise ValueError(f"V2: Road引用不存在的节点 {v}")

        # V3: Spot.category至少有一个值
        for node in self.nodes.values():
            if node.type == 'Spot':
                if not node.data.get('category'):
                    raise ValueError(f"V3: Spot {node.id} 没有category")

        # V4: altitude_risk与altitude值一致
        risk_rules = {
            '低': (0, 3000),
            '中': (3000, 4000),
            '高': (4000, 5000),
            '极高': (5000, 10000)
        }
        for node in self.nodes.values():
            altitude = node.data.get('altitude') or node.data.get('avg_altitude', 0)
            risk = node.data.get('altitude_risk')
            if risk and altitude:
                low, high = risk_rules.get(risk, (0, 0))
                if not (low <= altitude < high):
                    raise ValueError(
                        f"V4: 节点 {node.id} 海拔 {altitude}m 与风险等级 {risk} 不匹配"
                    )

        # V5: Road为有向边，需分别定义A→B和B→A
        # （已通过数据结构保证）

        # V6: 不允许自环
        for u, v in self.G.edges():
            if u == v:
                raise ValueError(f"V6: 存在自环 {u} → {v}")

        # V7: enum属性值必须在枚举定义范围内
        spot_categories = set(ontology.get('spot_category', []))
        for node in self.nodes.values():
            if node.type == 'Spot':
                for cat in node.data.get('category', []):
                    if cat not in spot_categories:
                        raise ValueError(f"V7: Spot {node.id} 包含无效的category {cat}")

        # V8: 主干路图必须连通
        self._validate_main_road_connectivity()

        # V9: 支路必须形成闭环
        self._validate_branch_roads()

        # V10: Spot.near_place必须指向有效的主干节点
        for node in self.nodes.values():
            if node.type == 'Spot':
                near_place = node.data.get('near_place')
                if near_place and near_place not in self.nodes:
                    raise ValueError(f"V10: Spot {node.id} 的near_place {near_place} 不存在")

        # V11: season_open和season_restriction的月份值合法且无重复
        for u, v, data in self.G.edges(data=True):
            season_open = data.get('season_open', [])
            for month in season_open:
                if not (1 <= month <= 12):
                    raise ValueError(f"V11: Road {data.get('id')} 包含无效月份 {month}")
            if len(season_open) != len(set(season_open)):
                raise ValueError(f"V11: Road {data.get('id')} 包含重复月份")

        for node in self.nodes.values():
            if node.type == 'Waypoint':
                restriction = node.data.get('season_restriction', [])
                for month in restriction:
                    if not (1 <= month <= 12):
                        raise ValueError(f"V11: Waypoint {node.id} 包含无效月份 {month}")
                if len(restriction) != len(set(restriction)):
                    raise ValueError(f"V11: Waypoint {node.id} 包含重复月份")

    def _validate_main_road_connectivity(self):
        """V8: 主干路图必须连通"""
        # 提取主干路子图
        main_nodes = {
            nid for nid, data in self.G.nodes(data=True)
            if data.get('type') in ('Place', 'Waypoint')
        }
        main_edges = [
            (u, v) for u, v, data in self.G.edges(data=True)
            if not data.get('is_branch', False)
        ]

        # 构建主干路子图
        main_graph = nx.DiGraph()
        main_graph.add_nodes_from(main_nodes)
        main_graph.add_edges_from(main_edges)

        # 检查弱连通性
        if not nx.is_weakly_connected(main_graph):
            components = list(nx.weakly_connected_components(main_graph))
            representatives = [list(comp)[0] for comp in components]
            raise ValueError(
                f"V8: 主干路图不连通，存在 {len(components)} 个连通分量，"
                f"代表节点: {representatives}"
            )

    def _validate_branch_roads(self):
        """V9: 支路必须形成闭环"""
        branch_edges = [
            (u, v, data) for u, v, data in self.G.edges(data=True)
            if data.get('is_branch', False)
        ]

        for u, v, data in branch_edges:
            # 检查是否存在反向边
            if not self.G.has_edge(v, u):
                raise ValueError(f"V9: 支路 {u} → {v} 缺少反向边")

            reverse_data = self.G.edges[v, u]
            if not reverse_data.get('is_branch', False):
                raise ValueError(f"V9: 支路 {u} → {v} 的反向边不是支路")

    # ---- 节点查询 ----

    def get_node(self, node_id: str) -> Optional[Node]:
        """按id获取单个节点"""
        return self.nodes.get(node_id)

    def get_nodes_by_type(self, node_type: str) -> list[Node]:
        """获取指定类型的所有节点"""
        return [n for n in self.nodes.values() if n.type == node_type]

    def get_nodes_by_filter(self, filters: dict) -> list[Node]:
        """
        按属性过滤节点

        Args:
            filters: 过滤条件字典
                示例: {"type": "Spot", "category": "雪山", "altitude_risk": ["低", "中"]}

        Returns:
            满足条件的节点列表
        """
        result = []
        for node in self.nodes.values():
            if self._node_matches_filters(node, filters):
                result.append(node)
        return result

    def _node_matches_filters(self, node: Node, filters: dict) -> bool:
        """检查节点是否匹配过滤条件"""
        for key, value in filters.items():
            if key == 'type':
                if node.type != value:
                    return False
            elif key == 'category':
                # Spot的category是列表
                if node.type == 'Spot':
                    categories = node.data.get('category', [])
                    if isinstance(value, list):
                        if not any(v in categories for v in value):
                            return False
                    else:
                        if value not in categories:
                            return False
            elif key == 'altitude_risk':
                risk = node.data.get('altitude_risk')
                if isinstance(value, list):
                    if risk not in value:
                        return False
                else:
                    if risk != value:
                        return False
            else:
                # 通用属性匹配
                node_value = node.data.get(key)
                if isinstance(value, list):
                    if node_value not in value:
                        return False
                else:
                    if node_value != value:
                        return False
        return True

    def find_node_by_name(self, name: str) -> Optional[Node]:
        """按名称查找节点（精确匹配name_index）"""
        entry = self.name_index.get(name)
        if entry:
            return self.nodes.get(entry['id'])
        return None

    def fuzzy_find_node(self, text: str) -> list[Node]:
        """模糊匹配，返回可能的节点列表（供L3消歧）"""
        results = []

        # 精确匹配
        node = self.find_node_by_name(text)
        if node:
            results.append(node)
            return results

        # 包含匹配
        for name, entry in self.name_index.items():
            if text in name or name in text:
                node = self.nodes.get(entry['id'])
                if node and node not in results:
                    results.append(node)

        return results

    # ---- 边查询 ----

    def get_edges_from(self, node_id: str) -> list[Edge]:
        """获取从某节点出发的所有道路"""
        edges = []
        for _, v, data in self.G.edges(node_id, data=True):
            edge = Edge(
                id=data.get('id', ''),
                from_id=node_id,
                to_id=v,
                data=data
            )
            edges.append(edge)
        return edges

    def get_edges_between(self, from_id: str, to_id: str) -> list[Edge]:
        """获取两点间的道路（可能有多条不同路线）"""
        edges = []
        if self.G.has_edge(from_id, to_id):
            data = self.G.edges[from_id, to_id]
            edge = Edge(
                id=data.get('id', ''),
                from_id=from_id,
                to_id=to_id,
                data=data
            )
            edges.append(edge)
        return edges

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

        Args:
            start_id: 起点节点id
            max_cost: 最大成本（时间或距离）
            cost_type: 成本类型 "time"(小时) | "distance"(公里)
            constraints: 约束条件

        Returns:
            可达路径列表
        """
        import heapq

        if constraints is None:
            constraints = {}

        cost_key = 'duration_hr' if cost_type == 'time' else 'distance_km'
        visited = {}
        # 使用元组 (cost, counter, node_id, path_nodes, path_edges) 避免比较Node
        counter = 0
        heap = [(0, counter, start_id, [], [])]
        results = []

        while heap:
            cost, _, node_id, path_nodes, path_edges = heapq.heappop(heap)

            if node_id in visited and visited[node_id] <= cost:
                continue
            visited[node_id] = cost

            current_node = self.nodes.get(node_id)
            if not current_node:
                continue

            # 检查节点约束
            if not self._check_node_constraints(current_node, constraints):
                continue

            # 记录路径
            if node_id != start_id:
                results.append(Path(
                    nodes=path_nodes + [current_node],
                    edges=path_edges,
                    total_hours=cost if cost_type == 'time' else 0,
                    total_km=cost if cost_type == 'distance' else 0
                ))

            # 扩展邻居
            for _, neighbor_id, edge_data in self.G.edges(node_id, data=True):
                # 检查边约束
                if not self._check_edge_constraints(edge_data, constraints):
                    continue

                edge_cost = edge_data.get(cost_key, 0)
                new_cost = cost + edge_cost

                if new_cost <= max_cost:
                    edge = Edge(
                        id=edge_data.get('id', ''),
                        from_id=node_id,
                        to_id=neighbor_id,
                        data=edge_data
                    )
                    counter += 1
                    heapq.heappush(heap, (
                        new_cost,
                        counter,
                        neighbor_id,
                        path_nodes + [current_node],
                        path_edges + [edge]
                    ))

        return results

    def find_paths(
        self,
        start_id: str,
        end_id: str,
        constraints: dict = None
    ) -> list[Path]:
        """
        起点到终点的路径（满足约束）

        Args:
            start_id: 起点节点id
            end_id: 终点节点id
            constraints: 约束条件

        Returns:
            满足约束的路径列表
        """
        import heapq

        if constraints is None:
            constraints = {}

        visited = {}
        counter = 0
        heap = [(0, counter, start_id, [], [])]  # (累计时间, counter, 当前节点, 路径节点, 路径边)

        while heap:
            cost, _, node_id, path_nodes, path_edges = heapq.heappop(heap)

            if node_id == end_id:
                current_node = self.nodes.get(node_id)
                if current_node:
                    return [Path(
                        nodes=path_nodes + [current_node],
                        edges=path_edges,
                        total_hours=cost,
                        total_km=sum(e.data.get('distance_km', 0) for e in path_edges)
                    )]

            if node_id in visited and visited[node_id] <= cost:
                continue
            visited[node_id] = cost

            current_node = self.nodes.get(node_id)
            if not current_node:
                continue

            # 检查节点约束
            if not self._check_node_constraints(current_node, constraints):
                continue

            # 扩展邻居
            for _, neighbor_id, edge_data in self.G.edges(node_id, data=True):
                # 只走主干路
                if edge_data.get('is_branch', False):
                    continue

                # 检查边约束
                if not self._check_edge_constraints(edge_data, constraints):
                    continue

                edge_cost = edge_data.get('duration_hr', 0)
                new_cost = cost + edge_cost

                edge = Edge(
                    id=edge_data.get('id', ''),
                    from_id=node_id,
                    to_id=neighbor_id,
                    data=edge_data
                )
                counter += 1
                heapq.heappush(heap, (
                    new_cost,
                    counter,
                    neighbor_id,
                    path_nodes + [current_node],
                    path_edges + [edge]
                ))

        return []  # 无路径

    def _check_node_constraints(self, node: Node, constraints: dict) -> bool:
        """检查节点是否满足约束"""
        # 海拔风险约束
        if 'altitude_risk' in constraints:
            allowed_risks = constraints['altitude_risk']
            if isinstance(allowed_risks, str):
                allowed_risks = [allowed_risks]
            if node.data.get('altitude_risk') not in allowed_risks:
                return False

        # 住宿约束（仅对Place类型检查）
        if constraints.get('accommodation') and node.type == 'Place':
            if not node.data.get('has_accommodation'):
                return False

        return True

    def _check_edge_constraints(self, edge_data: dict, constraints: dict) -> bool:
        """检查边是否满足约束"""
        # 道路等级约束
        if 'road_grade' in constraints:
            allowed_grades = constraints['road_grade']
            if isinstance(allowed_grades, str):
                allowed_grades = [allowed_grades]
            if edge_data.get('grade') not in allowed_grades:
                return False

        # 季节约束
        if 'season' in constraints:
            month = constraints['season']
            season_open = edge_data.get('season_open', [])
            if month not in season_open:
                return False

        return True

    def find_loop_routes(
        self,
        start_id: str,
        days: int,
        preference: str,
        constraints: dict = None
    ) -> list[dict]:
        """
        多日环线推荐

        Args:
            start_id: 起点节点id
            days: 天数
            preference: 偏好 "scenic" | "comfort" | "adventure"
            constraints: 约束条件

        Returns:
            环线路线列表
        """
        # 这个方法将在L2层实现
        # 这里只是接口定义
        raise NotImplementedError("环线推荐功能在L2层实现")
