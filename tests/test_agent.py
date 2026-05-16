"""Agent层单元测试"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from src.agent.tools import AgentTools
from src.agent.conversation import ConversationState, Phase
from src.l1 import DataLayer
from src.l2 import RouteEngine


@pytest.fixture
def data_dir():
    return os.path.join(os.path.dirname(__file__), '..', 'data')


@pytest.fixture
def data_layer(data_dir):
    return DataLayer(data_dir)


@pytest.fixture
def engine(data_layer):
    return RouteEngine(data_layer)


@pytest.fixture
def tools(data_layer, engine):
    return AgentTools(data_layer, engine)


class TestAgentTools:
    """AgentTools 工具函数测试"""

    def test_search_places_exact(self, tools):
        results = tools.search_places("成都")
        assert len(results) > 0
        assert any(r["name"] == "成都" for r in results)

    def test_search_places_fuzzy(self, tools):
        results = tools.search_places("康")
        assert len(results) > 0

    def test_search_places_not_found(self, tools):
        results = tools.search_places("不存在的地方")
        assert len(results) == 0

    def test_get_place_info(self, tools):
        info = tools.get_place_info("place_kangding")
        assert info["name"] == "康定"
        assert "altitude" in info
        assert "has_accommodation" in info

    def test_get_place_info_not_found(self, tools):
        info = tools.get_place_info("place_nonexistent")
        assert "error" in info

    def test_search_spots_by_category(self, tools):
        results = tools.search_spots(category="雪山")
        assert len(results) > 0
        for r in results:
            assert "雪山" in r["category"]

    def test_search_spots_by_altitude(self, tools):
        results = tools.search_spots(altitude_risk="低")
        assert len(results) > 0
        for r in results:
            assert r["altitude_risk"] == "低"

    def test_plan_route_path(self, tools):
        result = tools.plan_route(start="成都", end="康定")
        assert "routes" in result
        assert len(result["routes"]) > 0
        route = result["routes"][0]
        assert route["total_hours"] > 0
        assert route["total_km"] > 0

    def test_plan_route_loop(self, tools):
        result = tools.plan_route(start="成都", days=3, preference="scenic")
        assert "routes" in result
        assert len(result["routes"]) > 0

    def test_plan_route_with_constraints(self, tools):
        result = tools.plan_route(
            start="成都",
            end="康定",
            altitude_risk=["低", "中"],
        )
        assert "routes" in result

    def test_plan_route_invalid_start(self, tools):
        result = tools.plan_route(start="不存在的地方")
        assert "error" in result

    def test_plan_route_no_results(self, tools):
        result = tools.plan_route(
            start="成都",
            end="康定",
            altitude_risk=["低"],  # 只允许低海拔，可能找不到路径
        )
        # 可能有结果也可能没有，取决于数据
        assert "routes" in result or "error" in result


class TestConversationState:
    """ConversationState 测试"""

    def test_default_state(self):
        state = ConversationState()
        assert state.phase == Phase.COLLECTING
        assert state.start is None
        assert state.preference == "scenic"

    def test_update_from_plan(self):
        state = ConversationState()
        state.update_from_plan({
            "start": "成都",
            "days": 3,
            "preference": "comfort",
            "must_include_categories": ["草原"],
            "altitude_risk": ["低", "中"],
        })
        assert state.start_name == "成都"
        assert state.days == 3
        assert state.preference == "comfort"
        assert state.must_include == {"category": ["草原"]}
        assert state.constraints["altitude_risk"] == ["低", "中"]

    def test_get_summary(self):
        state = ConversationState()
        state.start_name = "成都"
        state.days = 3
        summary = state.get_summary()
        assert summary["start"] == "成都"
        assert summary["days"] == 3
        assert summary["phase"] == "collecting"
