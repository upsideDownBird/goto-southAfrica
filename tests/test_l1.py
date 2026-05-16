"""L1数据层单元测试"""

import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from src.l1 import DataLayer, Node, Edge, Path


@pytest.fixture
def data_layer():
    """创建DataLayer实例"""
    data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
    return DataLayer(data_dir)


class TestDataLayer:
    """DataLayer测试类"""

    def test_init(self, data_layer):
        """测试初始化"""
        assert data_layer is not None
        assert len(data_layer.nodes) > 0

    def test_get_node(self, data_layer):
        """测试获取节点"""
        node = data_layer.get_node('place_chengdu')
        assert node is not None
        assert node.id == 'place_chengdu'
        assert node.type == 'Place'
        assert node.name == '成都'

    def test_get_node_not_exist(self, data_layer):
        """测试获取不存在的节点"""
        node = data_layer.get_node('not_exist')
        assert node is None

    def test_get_nodes_by_type(self, data_layer):
        """测试按类型获取节点"""
        places = data_layer.get_nodes_by_type('Place')
        assert len(places) > 0
        assert all(n.type == 'Place' for n in places)

        spots = data_layer.get_nodes_by_type('Spot')
        assert len(spots) > 0
        assert all(n.type == 'Spot' for n in spots)

        waypoints = data_layer.get_nodes_by_type('Waypoint')
        assert len(waypoints) > 0
        assert all(n.type == 'Waypoint' for n in waypoints)

    def test_get_nodes_by_filter(self, data_layer):
        """测试按属性过滤节点"""
        # 过滤雪山景点
        snow_mountains = data_layer.get_nodes_by_filter({
            'type': 'Spot',
            'category': '雪山'
        })
        assert len(snow_mountains) > 0
        assert all('雪山' in n.data.get('category', []) for n in snow_mountains)

        # 过滤有住宿的Place
        with_accommodation = data_layer.get_nodes_by_filter({
            'type': 'Place',
            'has_accommodation': True
        })
        assert len(with_accommodation) > 0
        assert all(n.data.get('has_accommodation') for n in with_accommodation)

        # 过滤低海拔风险
        low_risk = data_layer.get_nodes_by_filter({
            'altitude_risk': ['低', '中']
        })
        assert len(low_risk) > 0

    def test_find_node_by_name(self, data_layer):
        """测试按名称查找节点"""
        node = data_layer.find_node_by_name('成都')
        assert node is not None
        assert node.id == 'place_chengdu'

        node = data_layer.find_node_by_name('海螺沟')
        assert node is not None
        assert node.id == 'spot_hailuogou'

        node = data_layer.find_node_by_name('折多山垭口')
        assert node is not None
        assert node.id == 'waypoint_zheduoshan'

    def test_find_node_by_name_not_exist(self, data_layer):
        """测试按名称查找不存在的节点"""
        node = data_layer.find_node_by_name('不存在的地名')
        assert node is None

    def test_fuzzy_find_node(self, data_layer):
        """测试模糊匹配"""
        results = data_layer.fuzzy_find_node('贡嘎')
        assert len(results) > 0
        assert any(n.id == 'spot_gongga' for n in results)

    def test_get_edges_from(self, data_layer):
        """测试获取从某节点出发的边"""
        edges = data_layer.get_edges_from('place_chengdu')
        assert len(edges) > 0
        assert all(e.from_id == 'place_chengdu' for e in edges)

    def test_get_edges_between(self, data_layer):
        """测试获取两点间的边"""
        edges = data_layer.get_edges_between('place_chengdu', 'place_luding')
        assert len(edges) > 0
        assert edges[0].from_id == 'place_chengdu'
        assert edges[0].to_id == 'place_luding'

    def test_find_paths(self, data_layer):
        """测试路径搜索"""
        paths = data_layer.find_paths('place_chengdu', 'place_kangding')
        assert len(paths) > 0
        assert paths[0].nodes[0].id == 'place_chengdu'
        assert paths[0].nodes[-1].id == 'place_kangding'
        assert paths[0].total_hours > 0

    def test_find_paths_with_constraints(self, data_layer):
        """测试带约束的路径搜索"""
        # 只走高速和国省道
        paths = data_layer.find_paths(
            'place_chengdu',
            'place_kangding',
            constraints={'road_grade': ['高速', '国省道']}
        )
        assert len(paths) > 0

    def test_get_reachable(self, data_layer):
        """测试可达性搜索"""
        paths = data_layer.get_reachable(
            'place_chengdu',
            max_cost=8,
            cost_type='time'
        )
        assert len(paths) > 0

    def test_data_validation(self, data_layer):
        """测试数据校验"""
        # 如果DataLayer初始化成功，说明数据校验通过
        assert data_layer is not None

        # 验证主干路连通性
        import networkx as nx
        main_nodes = {
            nid for nid, data in data_layer.G.nodes(data=True)
            if data.get('type') in ('Place', 'Waypoint')
        }
        main_edges = [
            (u, v) for u, v, data in data_layer.G.edges(data=True)
            if not data.get('is_branch', False)
        ]
        main_graph = nx.DiGraph()
        main_graph.add_nodes_from(main_nodes)
        main_graph.add_edges_from(main_edges)
        assert nx.is_weakly_connected(main_graph)

        # 验证支路闭环
        branch_edges = [
            (u, v) for u, v, data in data_layer.G.edges(data=True)
            if data.get('is_branch', False)
        ]
        for u, v in branch_edges:
            assert data_layer.G.has_edge(v, u), f"支路 {u} → {v} 缺少反向边"


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
