"""L1 注册编排器 — 串联提取、查重、搜索、验证、存储的完整流程"""

import json
import logging
import math
import os
from dataclasses import dataclass, field
from typing import Optional

from .extractor import ExtractedLocation, LocationExtractor
from .enricher import LocationEnricher

# 配置日志格式
logger = logging.getLogger("registrar")
logger.setLevel(logging.DEBUG)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s   %(message)s",
        datefmt="%H:%M:%S",
    ))
    logger.addHandler(handler)


@dataclass
class LocationResult:
    """单个位置的处理结果"""
    name: str
    type: str
    status: str           # "existing" | "new" | "failed"
    id: str = ""          # 节点 ID
    record: dict = field(default_factory=dict)  # 完整记录（仅 new）
    error: str = ""       # 错误信息（仅 failed）


@dataclass
class IngestResult:
    """整体处理结果"""
    locations: list[LocationResult] = field(default_factory=list)
    new_count: int = 0
    existing_count: int = 0
    failed_count: int = 0
    errors: list[str] = field(default_factory=list)


class LocationRegistrar:
    """位置注册编排器：提取 -> 查重 -> 搜索 -> 验证 -> 存储"""

    def __init__(
        self,
        data_dir: str,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.data_dir = data_dir
        self.extractor = LocationExtractor(api_base, api_key, model)
        self.enricher = LocationEnricher(api_base, api_key, model)
        self.ontology = self._load_json("ontology.json")
        self.name_index: dict = self._load_json("name_index.json")

        logger.info("[INIT] LocationRegistrar 初始化完成")
        logger.info("  data_dir: %s", data_dir)
        logger.info("  api_base: %s", self.extractor.api_base)
        logger.info("  model: %s", self.extractor.model)

    def ingest(self, text: str) -> IngestResult:
        """主入口：处理一段文字，提取位置并注册到图谱

        Args:
            text: 用户输入的文字描述

        Returns:
            处理结果
        """
        logger.info("==============================")
        logger.info("[START] 位置提取与注册流程开始")
        logger.info("==============================")
        logger.info("")
        logger.info("[INPUT] 输入文本: %s", text[:150] + ("..." if len(text) > 150 else ""))
        logger.info("")

        result = IngestResult()

        # Step 1: LLM 提取位置
        logger.info("=== Step 1: LLM 提取位置 ===")
        try:
            locations = self.extractor.extract(
                text, self.ontology.get("spot_category", [])
            )
        except Exception as e:
            logger.error("[ERROR] 位置提取失败: %s", e)
            result.errors.append(f"位置提取失败: {str(e)}")
            return result

        if not locations:
            logger.info("[INFO] 未识别到任何位置")
            return result

        logger.info("")
        logger.info("=== Step 2-5: 逐个处理位置 ===")

        # Step 2-5: 逐个处理
        for i, loc in enumerate(locations, 1):
            logger.info("")
            logger.info("  ------------------------------")
            logger.info("  处理 [%d/%d]: %s (%s)", i, len(locations), loc.name, loc.type)
            logger.info("  ------------------------------")

            try:
                loc_result = self._process_location(loc)
                result.locations.append(loc_result)

                if loc_result.status == "existing":
                    result.existing_count += 1
                    logger.info("[OK] 位置「%s」已存在，ID: %s", loc.name, loc_result.id)
                elif loc_result.status == "new":
                    result.new_count += 1
                    logger.info("[OK] 位置「%s」注册成功，ID: %s", loc.name, loc_result.id)
                else:
                    result.failed_count += 1
                    logger.warning("[ERROR] 位置「%s」处理失败: %s", loc.name, loc_result.error)
            except Exception as e:
                logger.error("[ERROR] 处理位置「%s」失败: %s", loc.name, e)
                result.locations.append(LocationResult(
                    name=loc.name,
                    type=loc.type,
                    status="failed",
                    error=str(e),
                ))
                result.failed_count += 1
                result.errors.append(f"{loc.name}: {str(e)}")

        # 输出汇总
        logger.info("")
        logger.info("==============================")
        logger.info("[SUMMARY] 处理完成汇总")
        logger.info("总计: %d 个位置", len(result.locations))
        logger.info("新增: %d 个", result.new_count)
        logger.info("已存在: %d 个", result.existing_count)
        logger.info("失败: %d 个", result.failed_count)
        logger.info("==============================")

        return result

    def preview(self, text: str) -> IngestResult:
        """预览模式：仅提取和查重，不写入数据

        Args:
            text: 用户输入的文字描述

        Returns:
            处理结果（不会实际写入）
        """
        logger.info("==============================")
        logger.info("[PREVIEW] 位置提取预览模式")
        logger.info("==============================")
        logger.info("")
        logger.info("[INPUT] 输入文本: %s", text[:150] + ("..." if len(text) > 150 else ""))

        result = IngestResult()

        # Step 1: LLM 提取位置
        logger.info("")
        logger.info("=== Step 1: LLM 提取位置 ===")
        try:
            locations = self.extractor.extract(
                text, self.ontology.get("spot_category", [])
            )
        except Exception as e:
            logger.error("[ERROR] 位置提取失败: %s", e)
            result.errors.append(f"位置提取失败: {str(e)}")
            return result

        if not locations:
            logger.info("[INFO] 未识别到任何位置")
            return result

        # Step 2: 仅查重
        logger.info("")
        logger.info("=== Step 2: 查重检查 ===")
        for loc in locations:
            existing = self._check_exists(loc.name)
            if existing:
                logger.info("  [OK] %s → 已存在 (id=%s)", loc.name, existing["id"])
                result.locations.append(LocationResult(
                    name=loc.name,
                    type=loc.type,
                    status="existing",
                    id=existing["id"],
                ))
                result.existing_count += 1
            else:
                logger.info("  [NEW] %s → 需要新增", loc.name)
                # 预览模式下，新位置也显示为 new，但不执行搜索
                result.locations.append(LocationResult(
                    name=loc.name,
                    type=loc.type,
                    status="new",
                    record={"_preview": True, "aliases": loc.possible_aliases},
                ))
                result.new_count += 1

        # 输出汇总
        logger.info("")
        logger.info("==============================")
        logger.info("[SUMMARY] 预览结果汇总")
        logger.info("总计: %d 个位置", len(result.locations))
        logger.info("新增: %d 个", result.new_count)
        logger.info("已存在: %d 个", result.existing_count)
        logger.info("==============================")

        return result

    def _process_location(self, loc: ExtractedLocation) -> LocationResult:
        """处理单个位置"""
        # Step 2: 查重
        logger.info("  [FIND] Step 2: 查重检查...")
        existing = self._check_exists(loc.name)
        if existing:
            logger.info("  [OK] 位置「%s」已存在 (id=%s)", loc.name, existing["id"])
            return LocationResult(
                name=loc.name,
                type=loc.type,
                status="existing",
                id=existing["id"],
            )
        logger.info("  [INFO] 位置「%s」未找到，需要补全", loc.name)

        # Step 3: 网络搜索 + 补全
        logger.info("")
        logger.info("  [SEARCH] Step 3: 网络搜索与信息补全...")
        known_places = self._get_known_places()
        record = self.enricher.enrich(
            loc,
            spot_categories=self.ontology.get("spot_category", []),
            known_places=known_places,
        )

        # Step 4: 验证
        logger.info("")
        logger.info("  [CHECK] Step 4: 数据验证...")
        errors = self._validate_record(record, loc.type)
        if errors:
            logger.warning("  [ERROR] 验证失败: %s", errors)
            return LocationResult(
                name=loc.name,
                type=loc.type,
                status="failed",
                error=f"验证失败: {'; '.join(errors)}",
            )
        logger.info("  [OK] 验证通过")

        # Step 5: 生成 ID 并存储
        logger.info("")
        logger.info("  [SAVE] Step 5: 生成 ID 并存储...")
        record_id = record.get("id", "")
        if not record_id:
            record_id = self._generate_id(loc.name, loc.type)
            record["id"] = record_id
        logger.info("  [ID] 生成 ID: %s", record_id)

        self._save_record(record, loc.type)
        self._update_name_index(
            loc.name, record_id, loc.type, loc.possible_aliases
        )

        # Step 6: 生成道路连接
        logger.info("")
        logger.info("  [ROAD] Step 6: 生成道路连接...")
        roads = self._generate_roads(record, loc.type)
        if roads:
            self._save_roads(roads)
        else:
            logger.info("  [ROAD] 无需生成道路")

        logger.info("  [OK] 位置「%s」注册完成", loc.name)
        return LocationResult(
            name=loc.name,
            type=loc.type,
            status="new",
            id=record_id,
            record=record,
        )

    def _check_exists(self, name: str) -> Optional[dict]:
        """在 name_index 中查找位置"""
        # 精确匹配
        if name in self.name_index:
            return self.name_index[name]

        # 模糊匹配（名称包含关系）
        for key, value in self.name_index.items():
            if name in key or key in name:
                return value

        return None

    def _validate_record(self, record: dict, location_type: str) -> list[str]:
        """验证记录的合法性"""
        errors = []

        if location_type == "Spot":
            # 验证 category
            valid_categories = set(self.ontology.get("spot_category", []))
            categories = record.get("category", [])
            for cat in categories:
                if cat not in valid_categories:
                    errors.append(f"无效的景点类别: {cat}")

            # 验证 access_difficulty
            valid_difficulties = set(self.ontology.get("access_difficulty", []))
            difficulty = record.get("access_difficulty", "")
            if difficulty and difficulty not in valid_difficulties:
                errors.append(f"无效的通行难度: {difficulty}")

        elif location_type == "Waypoint":
            # 验证 waypoint_type
            valid_types = set(self.ontology.get("waypoint_type", []))
            wp_type = record.get("type", "")
            if wp_type and wp_type not in valid_types:
                errors.append(f"无效的路点类型: {wp_type}")

            # 验证 road_condition
            valid_conditions = set(self.ontology.get("road_condition", []))
            condition = record.get("road_condition", "")
            if condition and condition not in valid_conditions:
                errors.append(f"无效的路况: {condition}")

        elif location_type == "Place":
            # 验证 level
            valid_levels = set(self.ontology.get("place_level", []))
            level = record.get("level", "")
            if level and level not in valid_levels:
                errors.append(f"无效的城镇级别: {level}")

        # 验证 altitude_risk
        valid_risks = set(self.ontology.get("altitude_risk", []))
        risk = record.get("altitude_risk", "")
        if risk and risk not in valid_risks:
            errors.append(f"无效的海拔风险等级: {risk}")

        return errors

    def _generate_id(self, name: str, location_type: str) -> str:
        """生成唯一 ID"""
        # 简单的拼音转换（实际项目中可使用 pypinyin）
        # 这里使用一个简化的方法：保留中文字符的首字母
        import pypinyin
        pinyin_parts = pypinyin.lazy_pinyin(name, style=pypinyin.Style.NORMAL)
        slug = "_".join(pinyin_parts).replace(" ", "_").lower()

        # 清理非法字符
        slug = "".join(c for c in slug if c.isalnum() or c == "_")
        slug = slug.strip("_")

        # 根据类型添加前缀
        prefix_map = {
            "Place": "place",
            "Spot": "spot",
            "Waypoint": "waypoint",
        }
        prefix = prefix_map.get(location_type, "node")
        candidate = f"{prefix}_{slug}"

        # 检查是否已存在，如果存在则添加后缀
        all_ids = self._get_all_ids()
        if candidate not in all_ids:
            return candidate

        suffix = 2
        while f"{candidate}_{suffix}" in all_ids:
            suffix += 1
        return f"{candidate}_{suffix}"

    def _get_all_ids(self) -> set[str]:
        """获取所有已存在的 ID"""
        ids = set()
        for filename in ["places.json", "spots.json", "waypoints.json"]:
            filepath = os.path.join(self.data_dir, filename)
            if os.path.exists(filepath):
                with open(filepath, "r", encoding="utf-8") as f:
                    records = json.load(f)
                    for r in records:
                        ids.add(r.get("id", ""))
        return ids

    def _get_known_places(self) -> list[str]:
        """获取已知城镇名称列表"""
        places = []
        filepath = os.path.join(self.data_dir, "places.json")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                records = json.load(f)
                for r in records:
                    places.append(r.get("name", ""))
        return places

    def _save_record(self, record: dict, location_type: str):
        """保存记录到对应的 JSON 文件"""
        filename_map = {
            "Place": "places.json",
            "Spot": "spots.json",
            "Waypoint": "waypoints.json",
        }
        filename = filename_map.get(location_type)
        if not filename:
            raise ValueError(f"未知的位置类型: {location_type}")

        filepath = os.path.join(self.data_dir, filename)
        records = []
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                records = json.load(f)

        records.append(record)

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)

        logger.info("已保存到 %s (共 %d 条记录)", filename, len(records))

    def _update_name_index(
        self, name: str, entry_id: str, entry_type: str, aliases: list[str]
    ):
        """更新 name_index.json"""
        # 添加主名称
        self.name_index[name] = {"id": entry_id, "type": entry_type}

        # 添加别名
        for alias in aliases:
            if alias and alias not in self.name_index:
                self.name_index[alias] = {"id": entry_id, "type": entry_type}

        # 写入文件
        filepath = os.path.join(self.data_dir, "name_index.json")
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(self.name_index, f, ensure_ascii=False, indent=2)

        logger.info("已更新 name_index.json (添加 %s 及 %d 个别名)", name, len(aliases))

    def _load_json(self, filename: str) -> dict:
        """加载 JSON 文件（返回 dict）"""
        filepath = os.path.join(self.data_dir, filename)
        if not os.path.exists(filepath):
            return {}
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}

    def _calculate_distance(self, lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """使用 Haversine 公式计算两点之间的直线距离（公里）"""
        R = 6371  # 地球半径（公里）

        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)
        delta_lat = math.radians(lat2 - lat1)
        delta_lng = math.radians(lng2 - lng1)

        a = math.sin(delta_lat / 2) ** 2 + \
            math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lng / 2) ** 2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        return R * c

    def _find_nearby_nodes(self, lat: float, lng: float, max_distance_km: float = 50) -> list[dict]:
        """查找附近的位置节点"""
        nearby = []

        # 加载所有节点
        for filename, node_type in [("places.json", "Place"), ("spots.json", "Spot"), ("waypoints.json", "Waypoint")]:
            filepath = os.path.join(self.data_dir, filename)
            if not os.path.exists(filepath):
                continue
            with open(filepath, "r", encoding="utf-8") as f:
                records = json.load(f)
                for r in records:
                    node_lat = r.get("lat", 0)
                    node_lng = r.get("lng", 0)
                    if node_lat and node_lng:
                        dist = self._calculate_distance(lat, lng, node_lat, node_lng)
                        if dist <= max_distance_km:
                            nearby.append({
                                "id": r["id"],
                                "name": r.get("name", ""),
                                "type": node_type,
                                "lat": node_lat,
                                "lng": node_lng,
                                "distance_km": round(dist, 1)
                            })

        # 按距离排序
        nearby.sort(key=lambda x: x["distance_km"])
        return nearby

    def _generate_roads(self, record: dict, location_type: str, max_connections: int = 3) -> list[dict]:
        """为新位置生成道路连接"""
        lat = record.get("lat", 0)
        lng = record.get("lng", 0)
        node_id = record.get("id", "")
        node_name = record.get("name", "")

        if not lat or not lng or not node_id:
            return []

        # 查找附近节点
        nearby = self._find_nearby_nodes(lat, lng, max_distance_km=30)

        # 过滤掉自身（按ID和名称）
        nearby = [n for n in nearby if n["id"] != node_id and n["name"] != node_name]

        if not nearby:
            logger.warning("  [ROAD] 未找到附近节点，无法生成道路")
            return []

        # 取最近的几个节点
        nearby = nearby[:max_connections]

        roads = []
        for node in nearby:
            # 计算道路距离（直线距离 * 1.3 系数，模拟实际道路）
            straight_dist = node["distance_km"]
            road_dist = round(straight_dist * 1.3, 1)

            # 估算耗时（平均时速 40km/h）
            duration = round(road_dist / 40, 2)

            # 确定道路等级
            if straight_dist <= 15:
                grade = "县乡道"
            elif straight_dist <= 30:
                grade = "国省道"
            else:
                grade = "国省道"

            # 生成风景评分（基于海拔）
            altitude = record.get("altitude") or record.get("avg_altitude", 3000)
            scenic_score = min(10, max(5, int(altitude / 500)))

            # 正向道路
            road_forward = {
                "id": f"road_{node_id}_{node['id']}",
                "from_id": node_id,
                "to_id": node["id"],
                "grade": grade,
                "distance_km": road_dist,
                "duration_hr": duration,
                "scenic_score": scenic_score,
                "is_branch": True,
                "season_open": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
            }

            # 反向道路
            road_backward = {
                "id": f"road_{node['id']}_{node_id}",
                "from_id": node["id"],
                "to_id": node_id,
                "grade": grade,
                "distance_km": road_dist,
                "duration_hr": duration,
                "scenic_score": scenic_score,
                "is_branch": True,
                "season_open": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
            }

            roads.extend([road_forward, road_backward])
            logger.info("  [ROAD] 生成道路: %s <-> %s (%.1fkm, %.1fh)",
                       record.get("name", node_id), node["name"], road_dist, duration)

        return roads

    def _save_roads(self, new_roads: list[dict]):
        """保存道路到 roads.json"""
        filepath = os.path.join(self.data_dir, "roads.json")
        roads = []
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                roads = json.load(f)

        # 添加新道路（避免重复）
        added_count = 0
        for road in new_roads:
            if not any(r["id"] == road["id"] for r in roads):
                roads.append(road)
                added_count += 1

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(roads, f, ensure_ascii=False, indent=2)

        logger.info("  [ROAD] 已保存 %d 条新道路到 roads.json", added_count)
