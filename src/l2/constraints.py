"""L2约束定义与过滤"""

from typing import Optional
from ..l1.models import Node, Edge, Path


class ConstraintChecker:
    """约束检查器"""

    # 海拔风险等级排序
    RISK_ORDER = {
        "低": 0,
        "中": 1,
        "高": 2,
        "极高": 3
    }

    # 道路等级排序
    GRADE_ORDER = {
        "高速": 0,
        "国省道": 1,
        "县乡道": 2,
        "小路": 3
    }

    @staticmethod
    def check_node(node: Node, constraints: dict) -> bool:
        """
        检查节点是否满足约束

        Args:
            node: 节点对象
            constraints: 约束条件字典

        Returns:
            是否满足约束
        """
        if not constraints:
            return True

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

        # 医疗约束（仅对Place类型检查）
        if constraints.get('hospital') and node.type == 'Place':
            if not node.data.get('has_hospital'):
                return False

        # 加油站约束（仅对Place类型检查）
        if constraints.get('fuel') and node.type == 'Place':
            if not node.data.get('has_fuel'):
                return False

        return True

    @staticmethod
    def check_edge(edge_data: dict, constraints: dict) -> bool:
        """
        检查边是否满足约束

        Args:
            edge_data: 边数据字典
            constraints: 约束条件字典

        Returns:
            是否满足约束
        """
        if not constraints:
            return True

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

        # 只走主干路约束
        if constraints.get('main_road_only') and edge_data.get('is_branch', False):
            return False

        return True

    @staticmethod
    def check_path(path: Path, must_include: dict) -> bool:
        """
        检查路径是否满足must_include约束

        Args:
            path: 路径对象
            must_include: 必须包含的条件

        Returns:
            是否满足约束
        """
        if not must_include:
            return True

        # 景点类型约束
        required_categories = set(must_include.get('category', []))
        if required_categories:
            visited_categories = set()
            for node in path.nodes:
                if node.type == 'Spot':
                    visited_categories.update(node.data.get('category', []))

            if not required_categories.issubset(visited_categories):
                return False

        # 必须经过的节点
        required_nodes = set(must_include.get('nodes', []))
        if required_nodes:
            path_node_ids = {node.id for node in path.nodes}
            if not required_nodes.issubset(path_node_ids):
                return False

        return True

    @staticmethod
    def get_max_risk(nodes: list) -> str:
        """
        获取路径上的最高海拔风险等级

        Args:
            nodes: 节点列表

        Returns:
            最高风险等级
        """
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

    @staticmethod
    def categorize_constraints(constraints: dict) -> tuple[dict, dict, dict]:
        """
        将约束分类为节点约束、边约束和路径约束

        Args:
            constraints: 原始约束条件

        Returns:
            (节点约束, 边约束, 路径约束) 元组
        """
        node_constraints = {}
        edge_constraints = {}
        path_constraints = {}

        node_keys = {'altitude_risk', 'accommodation', 'hospital', 'fuel'}
        edge_keys = {'road_grade', 'season', 'main_road_only'}
        path_keys = {'category', 'nodes'}

        for key, value in constraints.items():
            if key in node_keys:
                node_constraints[key] = value
            elif key in edge_keys:
                edge_constraints[key] = value
            elif key in path_keys:
                path_constraints[key] = value

        return node_constraints, edge_constraints, path_constraints
