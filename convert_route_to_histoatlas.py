#!/usr/bin/env python3
"""
将路线配置转换为 Historical-Atlas JSON。
- 通过 OSRM 获取真实驾驶路径（沿实际道路走线）
- 只展示路线相关的 layers 和 markers
"""

import json
import os
import sys
import argparse
import time
import urllib.request
import urllib.error

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Historical-Atlas", "src", "files")

OSRM_BASE = "http://router.project-osrm.org/route/v1/driving"


def load_json(filename):
    with open(os.path.join(DATA_DIR, filename), "r", encoding="utf-8") as f:
        return json.load(f)


def build_node_index():
    index = {}
    for p in load_json("places.json"):
        p["type"] = "城镇"
        index[p["id"]] = p
    for s in load_json("spots.json"):
        s["type"] = "景点"
        index[s["id"]] = s
    for w in load_json("waypoints.json"):
        w["type"] = "路点"
        index[w["id"]] = w
    return index


def osrm_route(lng1, lat1, lng2, lat2):
    """
    调用 OSRM 公共 API 获取两点间真实驾驶路径。
    返回坐标列表 [[lng, lat], ...]，失败返回 None。
    """
    url = (
        f"{OSRM_BASE}/{lng1},{lat1};{lng2},{lat2}"
        f"?overview=full&geometries=geojson&steps=false"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "goto-west/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("code") == "Ok" and data.get("routes"):
            coords = data["routes"][0]["geometry"]["coordinates"]
            return coords
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
        print(f"  OSRM 请求失败: {e}")
    return None


def get_route_coords(node_index, from_id, to_id):
    """获取两点之间的路径坐标，优先 OSRM，失败走直线"""
    f = node_index[from_id]
    t = node_index[to_id]
    from_name, to_name = f["name"], t["name"]

    coords = osrm_route(f["lng"], f["lat"], t["lng"], t["lat"])
    if coords and len(coords) >= 2:
        print(f"  ✓ OSRM: {from_name} → {to_name} ({len(coords)} 点)")
        return coords

    # 回退：直线
    print(f"  ✗ 回退直线: {from_name} → {to_name}")
    return [[f["lng"], f["lat"]], [t["lng"], t["lat"]]]


def build_segment_layers(stops, node_index):
    """每段路用 OSRM 获取真实路径，每段路单独一个 layer"""
    layers = []

    for i in range(1, len(stops)):
        from_id = stops[i - 1]["node"]
        to_id = stops[i]["node"]

        road_cfg = stops[i].get("road", {})
        color = road_cfg.get("color", "#3388ff")
        weight = road_cfg.get("weight", 4) // 2

        coords = get_route_coords(node_index, from_id, to_id)

        # 请求间隔，避免被限流
        time.sleep(0.3)

        from_name = node_index[from_id]["name"]
        to_name = node_index[to_id]["name"]
        popup = road_cfg.get("popup", f"<b>{from_name} → {to_name}</b>")

        geom = {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {}
        }

        layers.append({
            "label": {"value": f"{from_name}→{to_name}", "textSize": 0, "customPositions": {}},
            "options": {"color": color, "fillColor": color, "fillOpacity": 0.8, "weight": weight},
            "number": i - 1,
            "properties": [],
            "zones": [{
                "geom": geom,
                "startDate": 0,
                "endDate": 0,
                "number": 0,
                "popupContent": popup
            }]
        })
    return layers


def build_markers(stops, node_index):
    markers = []
    for stop in stops:
        node = node_index.get(stop["node"])
        if not node:
            continue
        markers.append({
            "label": node["name"],
            "startDate": 0,
            "endDate": 0,
            "popUpContent": stop.get("popup", f"<b>{node['name']}</b>"),
            "position": [node["lat"], node["lng"]],
            "color": stop.get("color", "#ff6d00"),
            "size": stop.get("size", 18),
            "isFontAwsome": True,
            "img": stop.get("icon", "fa-solid fa-circle"),
            "imgKey": ""
        })
    return markers


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, help="路线配置 JSON 文件")
    parser.add_argument("--output", default="route_display", help="输出文件名")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as f:
        config = json.load(f)

    stops = config.get("stops", [])
    if len(stops) < 2:
        print("错误: 至少需要 2 个站点")
        sys.exit(1)

    node_index = build_node_index()

    valid_stops = [s for s in stops if s["node"] in node_index]
    if len(valid_stops) < 2:
        print("错误: 至少需要 2 个有效站点")
        sys.exit(1)

    print(f"路线: {' -> '.join(node_index[s['node']]['name'] for s in valid_stops)}")
    print(f"\n正在通过 OSRM 获取真实驾驶路径...")

    seg_layers = build_segment_layers(valid_stops, node_index)
    route_markers = build_markers(valid_stops, node_index)

    lats = [node_index[s["node"]]["lat"] for s in valid_stops]
    lngs = [node_index[s["node"]]["lng"] for s in valid_stops]

    output = {
        "params": {
            "zoom": 8,
            "minZoom": 5,
            "maxZoom": 18,
            "defaultPosition": [sum(lats) / len(lats), sum(lngs) / len(lngs)],
            "backgroundDefault": "openTopoMap",
            "backgrounds": ["openstreetmap", "esri_WorldPhysical", "openTopoMap"],
            "timeEnable": False,
            "timeMin": 0, "timeMax": 0, "typeTime": "years",
            "description": config.get("description", ""),
            "scrollTimeEnable": False, "scrollTimeSpeed": 1, "timeBarBigSize": False
        },
        "layers": seg_layers,
        "markers": route_markers,
        "fontawsome": [],
        "properties": {}
    }

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, f"{args.output}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    total_pts = sum(
        len(z["geom"]["geometry"]["coordinates"])
        for l in seg_layers for z in l["zones"]
    )
    print(f"\n已生成: {output_path}")
    print(f"  {len(seg_layers)} 个路段, {len(route_markers)} 个标记, {total_pts} 个路径点")
    print(f"  访问: http://localhost:3000/histoAtlas.html?file={args.output}")


if __name__ == "__main__":
    main()
