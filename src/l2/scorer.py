"""L2评分排序"""

from ..l1.data_layer import DataLayer
from .models import DailyPlan


class RouteScorer:
    """路线评分器"""

    # 偏好权重配置
    PREFERENCE_WEIGHTS = {
        "scenic": {
            "scenic_score": 0.4,
            "spot_diversity": 0.3,
            "road_scenic": 0.2,
            "time_efficiency": 0.1
        },
        "comfort": {
            "scenic_score": 0.2,
            "accommodation_quality": 0.3,
            "road_quality": 0.3,
            "altitude_risk": 0.2
        },
        "adventure": {
            "scenic_score": 0.3,
            "spot_difficulty": 0.2,
            "road_challenge": 0.2,
            "spot_diversity": 0.3
        }
    }

    # 道路等级评分
    GRADE_SCORES = {
        "高速": 10,
        "国省道": 8,
        "县乡道": 6,
        "小路": 4
    }

    # 访问难度评分
    DIFFICULTY_SCORES = {
        "轻松": 3,
        "一般": 5,
        "较难": 8,
        "极限": 10
    }

    # 海拔风险评分
    RISK_SCORES = {
        "低": 10,
        "中": 7,
        "高": 4,
        "极高": 1
    }

    def __init__(self, data_layer: DataLayer):
        self.data = data_layer

    def calculate_score(
        self,
        route: list[str],
        preference: str,
        daily_plans: list = None,
        total_hours: float = None
    ) -> float:
        """
        计算路线综合评分

        Args:
            route: 路线节点id列表
            preference: 偏好
            daily_plans: 每日行程（环线查询时提供）
            total_hours: 总时间（路径查询时提供）

        Returns:
            综合评分（0-10）
        """
        if daily_plans is None:
            daily_plans = []

        weights = self.PREFERENCE_WEIGHTS.get(preference, self.PREFERENCE_WEIGHTS['scenic'])

        scores = {}

        # 1. 景点评分
        scores['scenic_score'] = self._calc_spot_score(route)

        # 2. 景点多样性
        scores['spot_diversity'] = self._calc_spot_diversity(route)

        # 3. 道路风景
        scores['road_scenic'] = self._calc_road_score(route)

        # 4. 时间效率
        scores['time_efficiency'] = self._calc_time_efficiency(route, daily_plans, total_hours)

        # 5. 住宿质量
        scores['accommodation_quality'] = self._calc_accommodation_score(daily_plans)

        # 6. 道路质量
        scores['road_quality'] = self._calc_road_quality(route)

        # 7. 海拔风险（舒适度）
        scores['altitude_risk'] = self._calc_altitude_score(route)

        # 8. 景点难度（冒险度）
        scores['spot_difficulty'] = self._calc_spot_difficulty(route)

        # 9. 道路挑战（冒险度）
        scores['road_challenge'] = self._calc_road_challenge(route)

        # 加权求和
        total = 0
        for key, weight in weights.items():
            total += scores.get(key, 0) * weight

        return round(min(total, 10), 2)

    def _calc_spot_score(self, route: list[str]) -> float:
        """计算景点评分（0-10）"""
        spot_scores = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                spot_scores.append(node.data.get('scenic_score', 5))

        if not spot_scores:
            return 5.0

        return sum(spot_scores) / len(spot_scores)

    def _calc_spot_diversity(self, route: list[str]) -> float:
        """计算景点多样性评分（0-10）"""
        categories = set()
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                categories.update(node.data.get('category', []))

        # 最多18种category，归一化到0-10
        return min(len(categories) / 18 * 10, 10)

    def _calc_road_score(self, route: list[str]) -> float:
        """计算道路风景评分（0-10）"""
        road_scores = []
        for i in range(len(route) - 1):
            edges = self.data.get_edges_between(route[i], route[i + 1])
            if edges:
                road_scores.append(edges[0].data.get('scenic_score', 5))

        if not road_scores:
            return 5.0

        return sum(road_scores) / len(road_scores)

    def _calc_time_efficiency(
        self,
        route: list[str],
        daily_plans: list[DailyPlan] = None,
        total_hours: float = None
    ) -> float:
        """计算时间效率评分（0-10）

        时间效率 = 游玩时间 / 总时间
        """
        # 计算游玩时间
        visit_hours = 0
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                visit_hours += node.data.get('visit_hours', 2)

        # 获取总时间（优先从 daily_plans，其次从参数）
        if total_hours is None:
            if daily_plans:
                total_hours = sum(plan.hours for plan in daily_plans)
            else:
                return 5.0

        if total_hours == 0:
            return 5.0

        efficiency = visit_hours / total_hours
        return min(efficiency * 10, 10)

    def _calc_accommodation_score(self, daily_plans: list[DailyPlan]) -> float:
        """计算住宿质量评分（0-10）"""
        if not daily_plans:
            return 5.0

        scores = []
        for plan in daily_plans:
            place = self.data.get_node(plan.overnight_place)
            if place:
                score = 5.0
                if place.data.get('has_accommodation'):
                    score += 2
                if place.data.get('has_hospital'):
                    score += 1
                if place.data.get('has_fuel'):
                    score += 1
                scores.append(min(score, 10))

        return sum(scores) / len(scores) if scores else 5.0

    def _calc_road_quality(self, route: list[str]) -> float:
        """计算道路质量评分（0-10）"""
        grade_scores = []
        for i in range(len(route) - 1):
            edges = self.data.get_edges_between(route[i], route[i + 1])
            if edges:
                grade = edges[0].data.get('grade', '国省道')
                grade_scores.append(self.GRADE_SCORES.get(grade, 6))

        if not grade_scores:
            return 6.0

        return sum(grade_scores) / len(grade_scores)

    def _calc_altitude_score(self, route: list[str]) -> float:
        """计算海拔风险评分（0-10，越高越安全）"""
        risk_scores = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node:
                risk = node.data.get('altitude_risk', '低')
                risk_scores.append(self.RISK_SCORES.get(risk, 10))

        if not risk_scores:
            return 10.0

        return min(risk_scores)  # 取最低分（最高风险）

    def _calc_spot_difficulty(self, route: list[str]) -> float:
        """计算景点难度评分（0-10，越高越难）"""
        difficulty_scores = []
        for node_id in route:
            node = self.data.get_node(node_id)
            if node and node.type == 'Spot':
                difficulty = node.data.get('access_difficulty', '一般')
                difficulty_scores.append(self.DIFFICULTY_SCORES.get(difficulty, 5))

        if not difficulty_scores:
            return 5.0

        return sum(difficulty_scores) / len(difficulty_scores)

    def _calc_road_challenge(self, route: list[str]) -> float:
        """计算道路挑战评分（0-10，越高越有挑战）"""
        condition_scores = {
            "良好": 3,
            "一般": 5,
            "较差": 8,
            "越野": 10
        }

        scores = []
        for i in range(len(route) - 1):
            # 检查是否有垭口
            node = self.data.get_node(route[i])
            if node and node.type == 'Waypoint':
                condition = node.data.get('road_condition', '一般')
                scores.append(condition_scores.get(condition, 5))

        if not scores:
            return 3.0

        return sum(scores) / len(scores)
