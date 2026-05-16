#!/usr/bin/env python3
"""
将 goto-west/data/ 中的川西旅游数据转换为 Historical-Atlas 原生 JSON 格式。
生成的文件可直接在 Historical-Atlas 中通过 ?file= 参数加载。
"""

import json
import os

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "Historical-Atlas", "src", "files")


def load_json(filename):
    with open(os.path.join(DATA_DIR, filename), "r", encoding="utf-8") as f:
        return json.load(f)


def build_node_index(places, spots, waypoints):  # noqa: F841
    """构建 id -> (lat, lng, name) 的索引"""
    index = {}
    for p in places:
        index[p["id"]] = (p["lat"], p["lng"], p["name"])
    for s in spots:
        index[s["id"]] = (s["lat"], s["lng"], s["name"])
    for w in waypoints:
        index[w["id"]] = (w["lat"], w["lng"], w["name"])
    return index


def build_markers(places, spots, waypoints):
    """将 places/spots/waypoints 转为 Historical-Atlas markers"""
    markers = []
    number = 0

    # 城镇标记 - 使用 fa-solid fa-city 图标
    for p in places:
        popup = (
            f"<b>{p['name']}</b><br>"
            f"等级: {p['level']}<br>"
            f"海拔: {p['avg_altitude']}m ({p['altitude_risk']})<br>"
            f"{'住宿 ✓' if p.get('has_accommodation') else '住宿 ✗'} "
            f"{'加油 ✓' if p.get('has_fuel') else '加油 ✗'} "
            f"{'医院 ✓' if p.get('has_hospital') else '医院 ✗'}"
        )
        markers.append({
            "label": p["name"],
            "startDate": 0,
            "endDate": 0,
            "popUpContent": popup,
            "position": [p["lat"], p["lng"]],
            "color": "#1a73e8",
            "size": 20,
            "isFontAwsome": True,
            "img": "fa-solid fa-building",
            "imgKey": ""
        })
        number += 1

    # 景点标记 - 使用 fa-solid fa-mountain 图标
    for s in spots:
        cats = "、".join(s.get("category", []))
        price_str = "免费" if s["ticket_price"] == 0 else f"¥{s['ticket_price']}"
        popup = (
            f"<b>{s['name']}</b><br>"
            f"类型: {cats}<br>"
            f"海拔: {s['altitude']}m ({s['altitude_risk']})<br>"
            f"评分: {'★' * s['scenic_score']}<br>"
            f"游览时长: {s['visit_hours']}h<br>"
            f"门票: {price_str}<br>"
            f"最佳季节: {s['best_season']}<br>"
            f"难度: {s['access_difficulty']}"
        )
        markers.append({
            "label": s["name"],
            "startDate": 0,
            "endDate": 0,
            "popUpContent": popup,
            "position": [s["lat"], s["lng"]],
            "color": "#e8501a",
            "size": 16,
            "isFontAwsome": True,
            "img": "fa-solid fa-mountain-sun",
            "imgKey": ""
        })
        number += 1

    # 路点标记 - 使用不同类型图标
    waypoint_icons = {
        "垭口": "fa-solid fa-road",
        "隧道": "fa-solid fa-dungeon",
        "大桥": "fa-solid fa-bridge",
        "观景台": "fa-solid fa-binoculars",
        "岔路口": "fa-solid fa-code-branch",
    }
    for w in waypoints:
        icon = waypoint_icons.get(w.get("type", ""), "fa-solid fa-location-dot")
        restriction = ""
        if w.get("season_restriction"):
            months = [f"{m}月" for m in w["season_restriction"]]
            restriction = f"<br>封闭月份: {', '.join(months)}"
        popup = (
            f"<b>{w['name']}</b><br>"
            f"类型: {w['type']}<br>"
            f"海拔: {w['altitude']}m ({w['altitude_risk']})<br>"
            f"路况: {w['road_condition']}"
            f"{restriction}"
        )
        markers.append({
            "label": w["name"],
            "startDate": 0,
            "endDate": 0,
            "popUpContent": popup,
            "position": [w["lat"], w["lng"]],
            "color": "#6c757d",
            "size": 14,
            "isFontAwsome": True,
            "img": icon,
            "imgKey": ""
        })
        number += 1

    return markers


def build_road_layers(roads, node_index):
    """将 roads 按等级分层，每条路转为 LineString 的 layer zone"""
    # 按等级分组
    grade_colors = {
        "高速": "#e74c3c",
        "国省道": "#f39c12",
        "县乡道": "#27ae60",
        "小路": "#8e44ad",
    }

    grade_groups = {}
    for r in roads:
        grade = r.get("grade", "小路")
        if grade not in grade_groups:
            grade_groups[grade] = []
        grade_groups[grade].append(r)

    layers = []
    for grade, road_list in grade_groups.items():
        color = grade_colors.get(grade, "#3498db")
        zones = []
        for idx, r in enumerate(road_list):
            from_node = node_index.get(r["from_id"])
            to_node = node_index.get(r["to_id"])
            if not from_node or not to_node:
                continue

            from_lat, from_lng, from_name = from_node
            to_lat, to_lng, to_name = to_node

            popup = (
                f"<b>{from_name} → {to_name}</b><br>"
                f"等级: {grade}<br>"
                f"距离: {r['distance_km']}km<br>"
                f"耗时: {r['duration_hr']}h<br>"
                f"风景评分: {'★' * r['scenic_score']}"
            )

            geom = {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [from_lng, from_lat],
                        [to_lng, to_lat]
                    ]
                },
                "properties": {}
            }

            zones.append({
                "geom": geom,
                "startDate": 0,
                "endDate": 0,
                "number": idx,
                "popupContent": popup
            })

        if zones:
            layers.append({
                "label": {
                    "value": f"{grade}道路",
                    "textSize": 0,
                    "customPositions": {}
                },
                "options": {
                    "color": color,
                    "fillColor": color,
                    "fillOpacity": 0.6,
                    "weight": 3 if grade == "高速" else 2
                },
                "number": len(layers),
                "properties": [],
                "zones": zones
            })

    return layers


def build_spot_boundary_layer(spots):
    """为景点创建一个小的圆形多边形 layer，表示景点覆盖范围"""
    zones = []
    for idx, s in enumerate(spots):
        # 创建一个小的圆形近似多边形（半径约 2km）
        lat, lng = s["lat"], s["lng"]
        offset = 0.015  # 约 1.5km
        coords = []
        import math
        for i in range(12):
            angle = 2 * math.pi * i / 12
            dlng = offset * math.cos(angle)
            dlat = offset * math.sin(angle)
            coords.append([lng + dlng, lat + dlat])
        coords.append(coords[0])  # 闭合

        cats = "、".join(s.get("category", []))
        popup = (
            f"<b>{s['name']}</b><br>"
            f"类型: {cats}<br>"
            f"海拔: {s['altitude']}m<br>"
            f"评分: {'★' * s['scenic_score']}"
        )

        geom = {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [coords]
            },
            "properties": {}
        }

        zones.append({
            "geom": geom,
            "startDate": 0,
            "endDate": 0,
            "number": idx,
            "popupContent": popup
        })

    return {
        "label": {
            "value": "景点范围",
            "textSize": 0,
            "customPositions": {}
        },
        "options": {
            "color": "#e8501a",
            "fillColor": "#e8501a",
            "fillOpacity": 0.15,
            "weight": 1
        },
        "number": 0,
        "properties": [],
        "zones": zones
    }


def main():
    # 加载数据
    places = load_json("places.json")
    spots = load_json("spots.json")
    waypoints = load_json("waypoints.json")
    roads = load_json("roads.json")

    print(f"加载数据: {len(places)} 个城镇, {len(spots)} 个景点, "
          f"{len(waypoints)} 个路点, {len(roads)} 条路段")

    node_index = build_node_index(places, spots, waypoints)

    # 构建 markers
    markers = build_markers(places, spots, waypoints)

    # 构建道路 layers
    road_layers = build_road_layers(roads, node_index)

    # 构建景点范围 layer
    spot_layer = build_spot_boundary_layer(spots)

    # 合并所有 layers（景点范围在最底层，道路在上层）
    all_layers = [spot_layer] + road_layers

    # 计算地图中心点（所有点的平均值）
    all_lats = [p["lat"] for p in places] + [s["lat"] for s in spots] + [w["lat"] for w in waypoints]
    all_lngs = [p["lng"] for p in places] + [s["lng"] for s in spots] + [w["lng"] for w in waypoints]
    center_lat = sum(all_lats) / len(all_lats)
    center_lng = sum(all_lngs) / len(all_lngs)

    # 构建完整的 Historical-Atlas JSON
    histoatlas_data = {
        "params": {
            "zoom": 8,
            "minZoom": 5,
            "maxZoom": 18,
            "defaultPosition": [center_lat, center_lng],
            "backgroundDefault": "openTopoMap",
            "backgrounds": ["openstreetmap", "esri_WorldPhysical", "openTopoMap"],
            "timeEnable": False,
            "timeMin": 0,
            "timeMax": 0,
            "typeTime": "years",
            "description": "川西旅游路线图谱 - 基于 goto-west 项目数据",
            "scrollTimeEnable": False,
            "scrollTimeSpeed": 1,
            "timeBarBigSize": False
        },
        "layers": all_layers,
        "markers": markers,
        "fontawsome": [],
        "properties": {}
    }

    # 输出文件
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, "chuanxi_tourism.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(histoatlas_data, f, ensure_ascii=False, indent=2)

    print(f"已生成: {output_path}")
    print(f"  - {len(markers)} 个标记点")
    print(f"  - {len(all_layers)} 个图层（1个景点范围 + {len(road_layers)}个道路图层）")
    print(f"  - 地图中心: [{center_lat:.4f}, {center_lng:.4f}]")
    print(f"\n访问方式: http://localhost:3000/histoAtlas.html?file=chuanxi_tourism")


if __name__ == "__main__":
    main()
