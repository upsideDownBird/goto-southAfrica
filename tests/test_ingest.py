"""位置提取与注册功能的单元测试"""

import json
import os
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from src.l1.extractor import ExtractedLocation, LocationExtractor
from src.l1.enricher import LocationEnricher, SearchResult
from src.l1.registrar import IngestResult, LocationRegistrar, LocationResult


@pytest.fixture
def sample_ontology():
    """示例本体定义"""
    return {
        "place_level": ["省会", "地级市", "县城", "乡镇", "村落"],
        "altitude_risk": ["低", "中", "高", "极高"],
        "spot_category": [
            "雪山", "草原", "湖泊", "峡谷", "森林", "温泉", "花海",
            "冰川", "河流", "古镇", "寺庙", "碉楼", "牧场", "观景台",
            "湿地", "石林", "野生动物", "星空营地"
        ],
        "access_difficulty": ["轻松", "一般", "较难", "极限"],
        "waypoint_type": ["垭口", "隧道", "大桥", "观景台", "岔路口"],
        "road_condition": ["良好", "一般", "较差", "越野"],
    }


@pytest.fixture
def sample_name_index():
    """示例名称索引"""
    return {
        "成都": {"id": "place_chengdu", "type": "Place"},
        "康定": {"id": "place_kangding", "type": "Place"},
        "海螺沟": {"id": "spot_hailuogou", "type": "Spot"},
        "折多山": {"id": "waypoint_zheduoshan", "type": "Waypoint"},
    }


@pytest.fixture
def temp_data_dir(sample_ontology, sample_name_index):
    """创建临时数据目录"""
    with tempfile.TemporaryDirectory() as tmpdir:
        # 创建 ontology.json
        with open(os.path.join(tmpdir, "ontology.json"), "w", encoding="utf-8") as f:
            json.dump(sample_ontology, f, ensure_ascii=False)

        # 创建 name_index.json
        with open(os.path.join(tmpdir, "name_index.json"), "w", encoding="utf-8") as f:
            json.dump(sample_name_index, f, ensure_ascii=False)

        # 创建空的 places.json, spots.json, waypoints.json
        for filename in ["places.json", "spots.json", "waypoints.json"]:
            with open(os.path.join(tmpdir, filename), "w", encoding="utf-8") as f:
                json.dump([], f)

        yield tmpdir


class TestExtractedLocation:
    """测试 ExtractedLocation 数据类"""

    def test_create_location(self):
        """测试创建位置对象"""
        loc = ExtractedLocation(
            name="塔公草原",
            type="Spot",
            raw_mention="塔公草原",
            confidence=0.95,
            context="美丽的草原",
            possible_aliases=["塔公"],
            possible_category=["草原", "寺庙"],
        )
        assert loc.name == "塔公草原"
        assert loc.type == "Spot"
        assert loc.confidence == 0.95
        assert "塔公" in loc.possible_aliases
        assert "草原" in loc.possible_category

    def test_default_values(self):
        """测试默认值"""
        loc = ExtractedLocation(
            name="测试",
            type="Place",
            raw_mention="测试",
            confidence=0.5,
            context="",
        )
        assert loc.possible_aliases == []
        assert loc.possible_category == []


class TestLocationExtractor:
    """测试 LocationExtractor"""

    @patch("src.l1.extractor.LocationExtractor._call_llm")
    def test_extract_basic(self, mock_call_llm):
        """测试基本提取功能"""
        mock_call_llm.return_value = json.dumps([
            {
                "name": "塔公草原",
                "type": "Spot",
                "raw_mention": "塔公草原",
                "confidence": 0.95,
                "context": "美丽的草原",
                "possible_category": ["草原"],
                "possible_aliases": ["塔公"],
            }
        ])

        extractor = LocationExtractor.__new__(LocationExtractor)
        extractor.api_base = "http://test"
        extractor.api_key = ""
        extractor.model = "test"

        locations = extractor.extract("我去了塔公草原")
        assert len(locations) == 1
        assert locations[0].name == "塔公草原"
        assert locations[0].type == "Spot"

    @patch("src.l1.extractor.LocationExtractor._call_llm")
    def test_extract_empty_text(self, mock_call_llm):
        """测试空文本"""
        extractor = LocationExtractor.__new__(LocationExtractor)
        extractor.api_base = "http://test"
        extractor.api_key = ""
        extractor.model = "test"

        locations = extractor.extract("")
        assert len(locations) == 0
        mock_call_llm.assert_not_called()

    @patch("src.l1.extractor.LocationExtractor._call_llm")
    def test_extract_multiple_locations(self, mock_call_llm):
        """测试提取多个位置"""
        mock_call_llm.return_value = json.dumps([
            {
                "name": "康定",
                "type": "Place",
                "raw_mention": "康定",
                "confidence": 0.99,
                "context": "出发地",
                "possible_category": [],
                "possible_aliases": [],
            },
            {
                "name": "折多山",
                "type": "Waypoint",
                "raw_mention": "折多山垭口",
                "confidence": 0.9,
                "context": "翻越折多山",
                "possible_category": [],
                "possible_aliases": ["折多山垭口"],
            },
        ])

        extractor = LocationExtractor.__new__(LocationExtractor)
        extractor.api_base = "http://test"
        extractor.api_key = ""
        extractor.model = "test"

        locations = extractor.extract("从康定出发，翻越折多山垭口")
        assert len(locations) == 2
        assert locations[0].type == "Place"
        assert locations[1].type == "Waypoint"


class TestLocationEnricher:
    """测试 LocationEnricher"""

    def test_compute_altitude_risk_low(self):
        """测试海拔风险计算 - 低"""
        enricher = LocationEnricher.__new__(LocationEnricher)
        record = {"altitude": 2500}
        assert enricher._compute_altitude_risk(record) == "低"

    def test_compute_altitude_risk_medium(self):
        """测试海拔风险计算 - 中"""
        enricher = LocationEnricher.__new__(LocationEnricher)
        record = {"altitude": 3500}
        assert enricher._compute_altitude_risk(record) == "中"

    def test_compute_altitude_risk_high(self):
        """测试海拔风险计算 - 高"""
        enricher = LocationEnricher.__new__(LocationEnricher)
        record = {"altitude": 4500}
        assert enricher._compute_altitude_risk(record) == "高"

    def test_compute_altitude_risk_extreme(self):
        """测试海拔风险计算 - 极高"""
        enricher = LocationEnricher.__new__(LocationEnricher)
        record = {"altitude": 5500}
        assert enricher._compute_altitude_risk(record) == "极高"

    def test_compute_altitude_risk_avg_altitude(self):
        """测试使用 avg_altitude 字段"""
        enricher = LocationEnricher.__new__(LocationEnricher)
        record = {"avg_altitude": 3800}
        assert enricher._compute_altitude_risk(record) == "中"


class TestLocationRegistrar:
    """测试 LocationRegistrar"""

    def test_check_exists_found(self, temp_data_dir):
        """测试查重 - 已存在"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.name_index = {
            "康定": {"id": "place_kangding", "type": "Place"}
        }

        result = registrar._check_exists("康定")
        assert result is not None
        assert result["id"] == "place_kangding"

    def test_check_exists_not_found(self, temp_data_dir):
        """测试查重 - 不存在"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.name_index = {
            "康定": {"id": "place_kangding", "type": "Place"}
        }

        result = registrar._check_exists("冷嘎措")
        assert result is None

    def test_check_exists_fuzzy_match(self, temp_data_dir):
        """测试查重 - 模糊匹配"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.name_index = {
            "塔公草原": {"id": "spot_tagong", "type": "Spot"}
        }

        result = registrar._check_exists("塔公")
        assert result is not None
        assert result["id"] == "spot_tagong"

    def test_validate_record_valid_spot(self, temp_data_dir, sample_ontology):
        """测试验证 - 有效的景点记录"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.ontology = sample_ontology

        record = {
            "category": ["草原", "寺庙"],
            "access_difficulty": "一般",
            "altitude_risk": "中",
        }
        errors = registrar._validate_record(record, "Spot")
        assert len(errors) == 0

    def test_validate_record_invalid_category(self, temp_data_dir, sample_ontology):
        """测试验证 - 无效的景点类别"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.ontology = sample_ontology

        record = {
            "category": ["无效类别"],
            "access_difficulty": "一般",
            "altitude_risk": "中",
        }
        errors = registrar._validate_record(record, "Spot")
        assert len(errors) > 0
        assert "无效的景点类别" in errors[0]

    def test_validate_record_valid_waypoint(self, temp_data_dir, sample_ontology):
        """测试验证 - 有效的路点记录"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.ontology = sample_ontology

        record = {
            "type": "垭口",
            "road_condition": "一般",
            "altitude_risk": "高",
        }
        errors = registrar._validate_record(record, "Waypoint")
        assert len(errors) == 0

    def test_validate_record_invalid_waypoint_type(self, temp_data_dir, sample_ontology):
        """测试验证 - 无效的路点类型"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.ontology = sample_ontology

        record = {
            "type": "无效类型",
            "road_condition": "一般",
            "altitude_risk": "高",
        }
        errors = registrar._validate_record(record, "Waypoint")
        assert len(errors) > 0
        assert "无效的路点类型" in errors[0]

    def test_save_record(self, temp_data_dir):
        """测试保存记录"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir

        record = {
            "id": "spot_test",
            "name": "测试景点",
            "category": ["草原"],
        }
        registrar._save_record(record, "Spot")

        # 验证文件已更新
        with open(os.path.join(temp_data_dir, "spots.json"), "r", encoding="utf-8") as f:
            spots = json.load(f)
        assert len(spots) == 1
        assert spots[0]["id"] == "spot_test"

    def test_update_name_index(self, temp_data_dir):
        """测试更新名称索引"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir
        registrar.name_index = {
            "成都": {"id": "place_chengdu", "type": "Place"}
        }

        registrar._update_name_index(
            "塔公草原", "spot_tagong", "Spot", ["塔公"]
        )

        # 验证索引已更新
        with open(os.path.join(temp_data_dir, "name_index.json"), "r", encoding="utf-8") as f:
            index = json.load(f)
        assert "塔公草原" in index
        assert "塔公" in index
        assert index["塔公草原"]["id"] == "spot_tagong"

    def test_generate_id(self, temp_data_dir):
        """测试 ID 生成"""
        registrar = LocationRegistrar.__new__(LocationRegistrar)
        registrar.data_dir = temp_data_dir

        # 测试生成不重复的 ID
        id1 = registrar._generate_id("塔公草原", "Spot")
        assert id1.startswith("spot_")

        # 测试 ID 冲突时添加后缀
        # 先创建一个同名 ID 的文件
        with open(os.path.join(temp_data_dir, "spots.json"), "w", encoding="utf-8") as f:
            json.dump([{"id": id1}], f)

        id2 = registrar._generate_id("塔公草原", "Spot")
        assert id2 != id1
        assert id2.startswith("spot_")


class TestIngestResult:
    """测试 IngestResult 数据类"""

    def test_create_result(self):
        """测试创建结果对象"""
        result = IngestResult(
            locations=[
                LocationResult(name="测试", type="Spot", status="new", id="spot_test"),
            ],
            new_count=1,
            existing_count=0,
            failed_count=0,
        )
        assert result.new_count == 1
        assert len(result.locations) == 1
        assert result.locations[0].status == "new"

    def test_default_values(self):
        """测试默认值"""
        result = IngestResult()
        assert result.locations == []
        assert result.new_count == 0
        assert result.existing_count == 0
        assert result.failed_count == 0
        assert result.errors == []
