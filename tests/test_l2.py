"""L2计算引擎层单元测试"""

import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from src.l1 import DataLayer
from src.l2 import (
    RouteEngine,
    QueryRequest,
    Preference,
    ConstraintChecker,
    ConstrainedPathFinder,
    LoopRoutePlanner,
    RouteScorer
)


@pytest.fixture
def data_layer():
    """创建DataLayer实例"""
    data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
    return DataLayer(data_dir)


@pytest.fixture
def engine(data_layer):
    """创建RouteEngine实例"""
    return RouteEngine(data_layer)


class TestConstraintChecker:
    """ConstraintChecker测试类"""

    def test_check_node_no_constraints(self, data_layer):
        """测试无约束时的节点检查"""
        node = data_layer.get_node('place_chengdu')
        assert ConstraintChecker.check_node(node, {}) is True

    def test_check_node_altitude_risk(self, data_layer):
        """测试海拔风险约束"""
        node = data_layer.get_node('place_chengdu')  # 低风险
        assert ConstraintChecker.check_node(node, {'altitude_risk': ['低']}) is True
        assert ConstraintChecker.check_node(node, {'altitude_risk': ['高']}) is False

    def test_check_node_accommodation(self, data_layer):
        """测试住宿约束"""
        node = data_layer.get_node('place_chengdu')  # 有住宿
        assert ConstraintChecker.check_node(node, {'accommodation': True}) is True

    def test_check_edge_no_constraints(self, data_layer):
        """测试无约束时的边检查"""
        edges = data_layer.get_edges_from('place_chengdu')
        assert len(edges) > 0
        assert ConstraintChecker.check_edge(edges[0].data, {}) is True

    def test_check_edge_road_grade(self, data_layer):
        """测试道路等级约束"""
        edges = data_layer.get_edges_from('place_chengdu')
        for edge in edges:
            if edge.data.get('grade') == '高速':
                assert ConstraintChecker.check_edge(edge.data, {'road_grade': ['高速']}) is True
                assert ConstraintChecker.check_edge(edge.data, {'road_grade': ['县乡道']}) is False

    def test_check_edge_season(self, data_layer):
        """测试季节约束"""
        edges = data_layer.get_edges_from('place_chengdu')
        for edge in edges:
            season_open = edge.data.get('season_open', [])
            if 7 in season_open:
                assert ConstraintChecker.check_edge(edge.data, {'season': 7}) is True
            if 1 not in season_open:
                assert ConstraintChecker.check_edge(edge.data, {'season': 1}) is False

    def test_check_path_must_include(self, data_layer):
        """测试路径must_include约束"""
        # 创建一个包含雪山景点的路径
        from src.l1 import Path, Node
        path = Path(
            nodes=[
                Node(id='place_chengdu', type='Place', name='成都', data={}),
                Node(id='spot_bipenggou', type='Spot', name='毕棚沟',
                     data={'category': ['雪山', '森林', '湖泊']})
            ],
            edges=[],
            total_hours=5,
            total_km=200
        )

        assert ConstraintChecker.check_path(path, {'category': ['雪山']}) is True
        assert ConstraintChecker.check_path(path, {'category': ['草原']}) is False
        assert ConstraintChecker.check_path(path, {'category': ['雪山', '森林']}) is True

    def test_get_max_risk(self, data_layer):
        """测试获取最高风险等级"""
        from src.l1 import Node
        nodes = [
            Node(id='1', type='Place', name='A', data={'altitude_risk': '低'}),
            Node(id='2', type='Place', name='B', data={'altitude_risk': '中'}),
            Node(id='3', type='Place', name='C', data={'altitude_risk': '高'})
        ]
        assert ConstraintChecker.get_max_risk(nodes) == '高'


class TestConstrainedPathFinder:
    """ConstrainedPathFinder测试类"""

    def test_find_paths_basic(self, data_layer):
        """测试基本路径搜索"""
        finder = ConstrainedPathFinder(data_layer)
        paths = finder.find_paths('place_chengdu', 'place_kangding')
        assert len(paths) > 0

    def test_find_paths_with_constraints(self, data_layer):
        """测试带约束的路径搜索"""
        finder = ConstrainedPathFinder(data_layer)
        paths = finder.find_paths(
            'place_chengdu',
            'place_kangding',
            constraints={'altitude_risk': ['低', '中']}
        )
        assert len(paths) > 0

    def test_find_paths_with_must_include(self, data_layer):
        """测试带must_include的路径搜索"""
        finder = ConstrainedPathFinder(data_layer)
        paths = finder.find_paths(
            'place_chengdu',
            'place_kangding',
            must_include={'category': ['草原']}
        )
        # 可能有也可能没有，取决于数据
        assert isinstance(paths, list)


class TestLoopRoutePlanner:
    """LoopRoutePlanner测试类"""

    def test_plan_loop_basic(self, data_layer):
        """测试基本环线规划"""
        planner = LoopRoutePlanner(data_layer)
        routes = planner.plan_loop(
            start_id='place_chengdu',
            days=3,
            preference='scenic'
        )
        assert len(routes) > 0

    def test_plan_loop_with_must_include(self, data_layer):
        """测试带must_include的环线规划"""
        planner = LoopRoutePlanner(data_layer)
        routes = planner.plan_loop(
            start_id='place_chengdu',
            days=3,
            preference='scenic',
            must_include={'category': ['草原']}
        )
        assert len(routes) > 0

    def test_plan_loop_comfort(self, data_layer):
        """测试舒适偏好环线规划"""
        planner = LoopRoutePlanner(data_layer)
        routes = planner.plan_loop(
            start_id='place_chengdu',
            days=3,
            preference='comfort'
        )
        assert len(routes) > 0


class TestRouteScorer:
    """RouteScorer测试类"""

    def test_calculate_score_scenic(self, data_layer):
        """测试风景偏好评分"""
        scorer = RouteScorer(data_layer)
        route = ['place_chengdu', 'place_luding', 'place_kangding']
        score = scorer.calculate_score(route, 'scenic')
        assert 0 <= score <= 10

    def test_calculate_score_comfort(self, data_layer):
        """测试舒适偏好评分"""
        scorer = RouteScorer(data_layer)
        route = ['place_chengdu', 'place_luding', 'place_kangding']
        score = scorer.calculate_score(route, 'comfort')
        assert 0 <= score <= 10

    def test_calculate_score_adventure(self, data_layer):
        """测试冒险偏好评分"""
        scorer = RouteScorer(data_layer)
        route = ['place_chengdu', 'place_luding', 'place_kangding']
        score = scorer.calculate_score(route, 'adventure')
        assert 0 <= score <= 10


class TestRouteEngine:
    """RouteEngine测试类"""

    def test_query_path(self, engine):
        """测试路径查询"""
        request = QueryRequest(
            start='place_chengdu',
            end='place_kangding',
            preference=Preference.SCENIC
        )
        results = engine.query(request)
        assert len(results) > 0
        assert results[0].total_hours > 0
        assert results[0].total_km > 0

    def test_query_path_with_constraints(self, engine):
        """测试带约束的路径查询"""
        request = QueryRequest(
            start='place_chengdu',
            end='place_kangding',
            preference=Preference.SCENIC,
            constraints={'altitude_risk': ['低', '中']}
        )
        results = engine.query(request)
        assert len(results) > 0

    def test_query_loop(self, engine):
        """测试环线查询"""
        request = QueryRequest(
            start='place_chengdu',
            days=3,
            preference=Preference.SCENIC
        )
        results = engine.query(request)
        assert len(results) > 0
        assert len(results[0].daily_plans) > 0

    def test_query_loop_with_must_include(self, engine):
        """测试带must_include的环线查询"""
        request = QueryRequest(
            start='place_chengdu',
            days=3,
            preference=Preference.SCENIC,
            must_include={'category': ['草原']}
        )
        results = engine.query(request)
        assert len(results) > 0

    def test_query_nearby(self, engine):
        """测试附近搜索查询"""
        request = QueryRequest(
            start='place_chengdu',
            preference=Preference.SCENIC,
            constraints={'max_hours': 8}
        )
        results = engine.query(request)
        assert len(results) > 0


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
