"""FastAPI后端API"""

import json
import logging
import os
import sys
import time
import urllib.request
import urllib.error
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# 加载 .env 文件
load_dotenv()

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.l1 import DataLayer
from src.l1.registrar import LocationRegistrar
from src.l2 import RouteEngine, QueryRequest, Preference
from src.l2.engine import RouteEnhancer
from src.agent import TravelAgent
from src.agent.tools import format_route_text, _route_response_to_dict

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-8s │ %(message)s",
    datefmt="%H:%M:%S",
)

# 获取数据子目录配置（默认为空，使用 data/ 根目录）
DATA_SUBDIR = os.getenv('DATA_SUBDIR', '')

app = FastAPI(title="旅游图谱API", version="1.0.0")

# CORS配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 数据目录
DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data', DATA_SUBDIR)

# Historical-Atlas 静态文件
ATLAS_DIR = os.path.join(os.path.dirname(__file__), '..', 'Historical-Atlas', 'src')
if os.path.isdir(ATLAS_DIR):
    app.mount("/atlas", StaticFiles(directory=ATLAS_DIR, html=True), name="atlas")

# 前端静态文件
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), '..', 'frontend')
if os.path.isdir(FRONTEND_DIR):
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

# 全局实例
data_layer = None
south_africa_data_layer = None
engine = None
agent = None
registrar = None


def get_data_layer():
    global data_layer
    if data_layer is None:
        data_layer = DataLayer(DATA_DIR)
    return data_layer


def get_south_africa_data_layer():
    global south_africa_data_layer
    if south_africa_data_layer is None:
        sa_dir = os.path.join(os.path.dirname(__file__), '..', 'data', 'south-africa')
        south_africa_data_layer = DataLayer(sa_dir)
    return south_africa_data_layer


def get_engine():
    global engine
    if engine is None:
        engine = RouteEngine(get_data_layer())
    return engine


def get_agent():
    global agent
    if agent is None:
        agent = TravelAgent(DATA_DIR)
    return agent


def get_registrar():
    global registrar
    if registrar is None:
        registrar = LocationRegistrar(DATA_DIR)
    return registrar


def reload_data():
    global data_layer, engine, agent
    data_layer = DataLayer(DATA_DIR)
    engine = RouteEngine(data_layer)
    agent = None  # 重置 agent 以使用新的数据


# ============ Pydantic模型 ============

class PlaceCreate(BaseModel):
    id: str
    name: str
    level: str
    avg_altitude: int
    altitude_risk: str
    has_accommodation: bool
    has_fuel: bool
    has_hospital: bool
    lat: float
    lng: float


class SpotCreate(BaseModel):
    id: str
    name: str
    category: list[str]
    altitude: int
    altitude_risk: str
    scenic_score: int
    visit_hours: float
    ticket_price: int
    best_season: str
    access_difficulty: str
    near_place: str
    lat: float
    lng: float


class WaypointCreate(BaseModel):
    id: str
    name: str
    type: str
    altitude: int
    altitude_risk: str
    road_condition: str
    season_restriction: list[int]
    lat: float
    lng: float


class RoadCreate(BaseModel):
    id: str
    from_id: str
    to_id: str
    grade: str
    distance_km: float
    duration_hr: float
    scenic_score: int
    is_branch: bool
    season_open: list[int]


class QueryBody(BaseModel):
    start: str
    end: Optional[str] = None
    days: Optional[int] = None
    preference: str = "scenic"
    must_include: dict = {}
    constraints: dict = {}


class ChatMessage(BaseModel):
    message: str
    travel_context: Optional[str] = None


class RouteGenerateRequest(BaseModel):
    nodes: list[str]
    route_name: str = "AI推荐路线"
    target_file: str = None  # 目标文件名（不含扩展名），如 "south_africa_roadtrip" 或 "tmp"
    dataset: str = ''  # 数据集，如 "south-africa"


class RouteGenerateFromNamesRequest(BaseModel):
    place_names: list[str]  # 地名列表，如 ["约翰内斯堡", "克鲁格国家公园", "开普敦"]
    route_name: str = "行程路线"
    target_file: str = None


class IngestRequest(BaseModel):
    text: str


# ============ 数据查询接口 ============

@app.get("/api/places")
def get_places():
    """获取所有城镇"""
    dl = get_data_layer()
    places = dl.get_nodes_by_type('Place')
    return [p.data for p in places]


@app.get("/api/spots")
def get_spots():
    """获取所有景点"""
    dl = get_data_layer()
    spots = dl.get_nodes_by_type('Spot')
    return [s.data for s in spots]


@app.get("/api/waypoints")
def get_waypoints():
    """获取所有垭口/路标"""
    dl = get_data_layer()
    waypoints = dl.get_nodes_by_type('Waypoint')
    return [w.data for w in waypoints]


@app.get("/api/roads")
def get_roads():
    """获取所有道路"""
    dl = get_data_layer()
    roads = []
    for u, v, data in dl.G.edges(data=True):
        road = dict(data)
        road['from_id'] = u
        road['to_id'] = v
        roads.append(road)
    return roads


@app.get("/api/nodes/{node_id}")
def get_node(node_id: str):
    """获取单个节点"""
    dl = get_data_layer()
    node = dl.get_node(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="节点不存在")
    return node.data


@app.get("/api/search")
def search_nodes(q: str, dataset: str = ''):
    """搜索节点"""
    if dataset == 'south-africa':
        dl = get_south_africa_data_layer()
    else:
        dl = get_data_layer()
    nodes = dl.fuzzy_find_node(q)
    return [{"id": n.id, "name": n.name, "type": n.type} for n in nodes]


# ============ 城镇CRUD ============

@app.post("/api/places")
def create_place(place: PlaceCreate):
    """创建城镇"""
    places = _load_json('places.json')
    if any(p['id'] == place.id for p in places):
        raise HTTPException(status_code=400, detail="ID已存在")
    places.append(place.model_dump())
    _save_json('places.json', places)
    reload_data()
    return {"message": "创建成功", "id": place.id}


@app.put("/api/places/{place_id}")
def update_place(place_id: str, place: PlaceCreate):
    """更新城镇"""
    places = _load_json('places.json')
    for i, p in enumerate(places):
        if p['id'] == place_id:
            places[i] = place.model_dump()
            _save_json('places.json', places)
            reload_data()
            return {"message": "更新成功"}
    raise HTTPException(status_code=404, detail="城镇不存在")


@app.delete("/api/places/{place_id}")
def delete_place(place_id: str):
    """删除城镇"""
    places = _load_json('places.json')
    places = [p for p in places if p['id'] != place_id]
    _save_json('places.json', places)
    reload_data()
    return {"message": "删除成功"}


# ============ 景点CRUD ============

@app.post("/api/spots")
def create_spot(spot: SpotCreate):
    """创建景点"""
    spots = _load_json('spots.json')
    if any(s['id'] == spot.id for s in spots):
        raise HTTPException(status_code=400, detail="ID已存在")
    spots.append(spot.model_dump())
    _save_json('spots.json', spots)
    reload_data()
    return {"message": "创建成功", "id": spot.id}


@app.put("/api/spots/{spot_id}")
def update_spot(spot_id: str, spot: SpotCreate):
    """更新景点"""
    spots = _load_json('spots.json')
    for i, s in enumerate(spots):
        if s['id'] == spot_id:
            spots[i] = spot.model_dump()
            _save_json('spots.json', spots)
            reload_data()
            return {"message": "更新成功"}
    raise HTTPException(status_code=404, detail="景点不存在")


@app.delete("/api/spots/{spot_id}")
def delete_spot(spot_id: str):
    """删除景点"""
    spots = _load_json('spots.json')
    spots = [s for s in spots if s['id'] != spot_id]
    _save_json('spots.json', spots)
    reload_data()
    return {"message": "删除成功"}


# ============ 垭口CRUD ============

@app.post("/api/waypoints")
def create_waypoint(waypoint: WaypointCreate):
    """创建垭口"""
    waypoints = _load_json('waypoints.json')
    if any(w['id'] == waypoint.id for w in waypoints):
        raise HTTPException(status_code=400, detail="ID已存在")
    waypoints.append(waypoint.model_dump())
    _save_json('waypoints.json', waypoints)
    reload_data()
    return {"message": "创建成功", "id": waypoint.id}


@app.put("/api/waypoints/{waypoint_id}")
def update_waypoint(waypoint_id: str, waypoint: WaypointCreate):
    """更新垭口"""
    waypoints = _load_json('waypoints.json')
    for i, w in enumerate(waypoints):
        if w['id'] == waypoint_id:
            waypoints[i] = waypoint.model_dump()
            _save_json('waypoints.json', waypoints)
            reload_data()
            return {"message": "更新成功"}
    raise HTTPException(status_code=404, detail="垭口不存在")


@app.delete("/api/waypoints/{waypoint_id}")
def delete_waypoint(waypoint_id: str):
    """删除垭口"""
    waypoints = _load_json('waypoints.json')
    waypoints = [w for w in waypoints if w['id'] != waypoint_id]
    _save_json('waypoints.json', waypoints)
    reload_data()
    return {"message": "删除成功"}


# ============ 道路CRUD ============

@app.post("/api/roads")
def create_road(road: RoadCreate):
    """创建道路"""
    roads = _load_json('roads.json')
    if any(r['id'] == road.id for r in roads):
        raise HTTPException(status_code=400, detail="ID已存在")
    roads.append(road.model_dump())
    _save_json('roads.json', roads)
    reload_data()
    return {"message": "创建成功", "id": road.id}


@app.put("/api/roads/{road_id}")
def update_road(road_id: str, road: RoadCreate):
    """更新道路"""
    roads = _load_json('roads.json')
    for i, r in enumerate(roads):
        if r['id'] == road_id:
            roads[i] = road.model_dump()
            _save_json('roads.json', roads)
            reload_data()
            return {"message": "更新成功"}
    raise HTTPException(status_code=404, detail="道路不存在")


@app.delete("/api/roads/{road_id}")
def delete_road(road_id: str):
    """删除道路"""
    roads = _load_json('roads.json')
    roads = [r for r in roads if r['id'] != road_id]
    _save_json('roads.json', roads)
    reload_data()
    return {"message": "删除成功"}


# ============ 路线规划接口 ============

@app.post("/api/query/path")
def query_path(body: QueryBody):
    """路径查询"""
    engine = get_engine()
    enhancer = RouteEnhancer(get_data_layer())
    request = QueryRequest(
        start=body.start,
        end=body.end,
        preference=Preference(body.preference),
        must_include=body.must_include,
        constraints=body.constraints
    )
    results = engine.query(request)
    enhanced = [enhancer.enhance(r) for r in results]
    return [_route_response_to_dict(r) for r in enhanced]


@app.post("/api/query/loop")
def query_loop(body: QueryBody):
    """环线查询"""
    engine = get_engine()
    enhancer = RouteEnhancer(get_data_layer())
    request = QueryRequest(
        start=body.start,
        days=body.days,
        preference=Preference(body.preference),
        must_include=body.must_include,
        constraints=body.constraints
    )
    results = engine.query(request)
    enhanced = [enhancer.enhance(r) for r in results]
    return [_route_response_to_dict(r) for r in enhanced]


@app.post("/api/query/nearby")
def query_nearby(body: QueryBody):
    """附近搜索"""
    engine = get_engine()
    enhancer = RouteEnhancer(get_data_layer())
    request = QueryRequest(
        start=body.start,
        preference=Preference(body.preference),
        must_include=body.must_include,
        constraints=body.constraints
    )
    results = engine.query(request)
    enhanced = [enhancer.enhance(r) for r in results]
    return [_route_response_to_dict(r) for r in enhanced]


# ============ OSRM 路线生成接口 ============

OSRM_BASE = "http://router.project-osrm.org/route/v1/driving"


def osrm_route(lng1, lat1, lng2, lat2):
    """调用 OSRM 获取两点间真实驾驶路径"""
    url = (
        f"{OSRM_BASE}/{lng1},{lat1};{lng2},{lat2}"
        f"?overview=full&geometries=geojson&steps=false"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "goto-west/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("code") == "Ok" and data.get("routes"):
            return data["routes"][0]["geometry"]["coordinates"]
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
        logging.getLogger("api").warning("OSRM 请求失败: %s", e)
    return None


@app.post("/api/route/generate-historical")
def generate_historical_route(body: RouteGenerateRequest):
    """生成 Historical-Atlas 格式的路线（使用 OSRM 真实道路）"""
    if body.dataset == 'south-africa':
        dl = get_south_africa_data_layer()
    else:
        dl = get_data_layer()

    # 获取节点信息
    nodes_info = []
    for node_id in body.nodes:
        node = dl.get_node(node_id)
        if not node:
            raise HTTPException(status_code=400, detail=f"节点不存在: {node_id}")
        nodes_info.append({
            "id": node_id,
            "name": node.name,
            "lat": node.data.get("lat"),
            "lng": node.data.get("lng"),
            "type": node.type,
        })

    if len(nodes_info) < 2:
        raise HTTPException(status_code=400, detail="至少需要2个节点")

    # 调用 OSRM 获取真实路径
    logging.getLogger("api").info("生成 OSRM 路线: %s", " → ".join(n["name"] for n in nodes_info))

    colors = ["#d32f2f", "#1976d2", "#388e3c", "#f57c00", "#7b1fa2", "#00796b"]
    layers = []

    for i in range(1, len(nodes_info)):
        from_node = nodes_info[i - 1]
        to_node = nodes_info[i]

        # 调用 OSRM
        coords = osrm_route(from_node["lng"], from_node["lat"], to_node["lng"], to_node["lat"])

        if not coords or len(coords) < 2:
            # 回退到直线
            coords = [[from_node["lng"], from_node["lat"]], [to_node["lng"], to_node["lat"]]]

        color = colors[(i - 1) % len(colors)]

        layers.append({
            "label": {"value": f"Day{i}: {from_node['name']} → {to_node['name']}", "textSize": 0, "customPositions": {}},
            "options": {"color": color, "fillColor": color, "fillOpacity": 0.8, "weight": 4},
            "number": i - 1,
            "properties": [],
            "zones": [{
                "geom": {
                    "type": "Feature",
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "properties": {}
                },
                "startDate": 0,
                "endDate": 0,
                "number": 0,
                "popupContent": f"<b>{from_node['name']} → {to_node['name']}</b>"
            }]
        })

        # 请求间隔
        time.sleep(0.3)

    # 生成 markers
    markers = []
    icon_colors = {"Place": "#409eff", "Spot": "#67c23a", "Waypoint": "#e6a23c"}
    for node in nodes_info:
        markers.append({
            "label": node["name"],
            "startDate": 0,
            "endDate": 0,
            "popUpContent": f"<b>{node['name']}</b><br>{node['type']}",
            "position": [node["lat"], node["lng"]],
            "color": icon_colors.get(node["type"], "#ff6d00"),
            "size": 18,
            "isFontAwsome": True,
            "img": "fa-solid fa-circle",
            "imgKey": ""
        })

    # 计算中心点
    lats = [n["lat"] for n in nodes_info]
    lngs = [n["lng"] for n in nodes_info]

    # 构建 Historical-Atlas 格式
    output = {
        "params": {
            "zoom": 8,
            "minZoom": 5,
            "maxZoom": 18,
            "defaultPosition": [sum(lats) / len(lats), sum(lngs) / len(lngs)],
            "backgroundDefault": "openstreetmap",
            "backgrounds": ["openstreetmap", "esri_WorldPhysical", "arcgis"],
            "timeEnable": False,
            "timeMin": 0,
            "timeMax": 0,
            "typeTime": "days",
            "description": f"{body.route_name}\n\n" + " → ".join(n["name"] for n in nodes_info),
            "scrollTimeEnable": False,
            "scrollTimeSpeed": 1,
            "timeBarBigSize": False
        },
        "layers": layers,
        "markers": markers,
        "fontawsome": [],
        "properties": {}
    }

    # 保存文件
    atlas_dir = os.path.join(os.path.dirname(__file__), '..', 'Historical-Atlas', 'src', 'files')
    os.makedirs(atlas_dir, exist_ok=True)

    # 根据 target_file 参数决定文件名
    if body.target_file:
        filename = body.target_file
    else:
        filename = f"ai_route_{int(time.time())}"

    output_path = os.path.join(atlas_dir, f"{filename}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logging.getLogger("api").info("路线已生成: %s.json", filename)

    return {
        "filename": filename,
        "url": f"/atlas/histoAtlas.html?file={filename}",
        "segments": len(layers),
        "markers": len(markers)
    }


def _resolve_names_to_nodes(dl, place_names: list[str]) -> list[dict]:
    """将地名列表解析为节点信息列表"""
    nodes_info = []
    for name in place_names:
        node = dl.find_node_by_name(name)
        if not node:
            # 模糊匹配
            candidates = dl.fuzzy_find_node(name)
            if candidates:
                node = candidates[0]
                logging.getLogger("api").info("模糊匹配: '%s' → '%s'", name, node.name)
            else:
                logging.getLogger("api").warning("无法匹配地名: '%s'，跳过", name)
                continue
        nodes_info.append({
            "id": node.id,
            "name": node.name,
            "lat": node.data.get("lat"),
            "lng": node.data.get("lng"),
            "type": node.type,
        })
    return nodes_info


def _generate_atlas_from_nodes(nodes_info: list[dict], route_name: str, target_file: str = None) -> dict:
    """从节点信息列表生成 Historical-Atlas 格式路线文件"""
    if len(nodes_info) < 2:
        raise HTTPException(status_code=400, detail="至少需要2个有效节点才能生成路线")

    logging.getLogger("api").info("生成 OSRM 路线: %s", " → ".join(n["name"] for n in nodes_info))

    colors = ["#d32f2f", "#1976d2", "#388e3c", "#f57c00", "#7b1fa2", "#00796b"]
    layers = []

    for i in range(1, len(nodes_info)):
        from_node = nodes_info[i - 1]
        to_node = nodes_info[i]
        coords = osrm_route(from_node["lng"], from_node["lat"], to_node["lng"], to_node["lat"])
        if not coords or len(coords) < 2:
            coords = [[from_node["lng"], from_node["lat"]], [to_node["lng"], to_node["lat"]]]
        color = colors[(i - 1) % len(colors)]
        layers.append({
            "label": {"value": f"Day{i}: {from_node['name']} → {to_node['name']}", "textSize": 0, "customPositions": {}},
            "options": {"color": color, "fillColor": color, "fillOpacity": 0.8, "weight": 4},
            "number": i - 1,
            "properties": [],
            "zones": [{
                "geom": {
                    "type": "Feature",
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "properties": {}
                },
                "startDate": 0, "endDate": 0, "number": 0,
                "popupContent": f"<b>{from_node['name']} → {to_node['name']}</b>"
            }]
        })
        time.sleep(0.3)

    markers = []
    icon_colors = {"Place": "#409eff", "Spot": "#67c23a", "Waypoint": "#e6a23c"}
    for node in nodes_info:
        markers.append({
            "label": node["name"],
            "startDate": 0, "endDate": 0,
            "popUpContent": f"<b>{node['name']}</b><br>{node['type']}",
            "position": [node["lat"], node["lng"]],
            "color": icon_colors.get(node["type"], "#ff6d00"),
            "size": 18, "isFontAwsome": True,
            "img": "fa-solid fa-circle", "imgKey": ""
        })

    lats = [n["lat"] for n in nodes_info]
    lngs = [n["lng"] for n in nodes_info]

    output = {
        "params": {
            "zoom": 8, "minZoom": 5, "maxZoom": 18,
            "defaultPosition": [sum(lats) / len(lats), sum(lngs) / len(lngs)],
            "backgroundDefault": "openstreetmap",
            "backgrounds": ["openstreetmap", "esri_WorldPhysical", "arcgis"],
            "timeEnable": False, "timeMin": 0, "timeMax": 0, "typeTime": "days",
            "description": f"{route_name}\n\n" + " → ".join(n["name"] for n in nodes_info),
            "scrollTimeEnable": False, "scrollTimeSpeed": 1, "timeBarBigSize": False
        },
        "layers": layers, "markers": markers, "fontawsome": [], "properties": {}
    }

    atlas_dir = os.path.join(os.path.dirname(__file__), '..', 'Historical-Atlas', 'src', 'files')
    os.makedirs(atlas_dir, exist_ok=True)
    filename = target_file or f"ai_route_{int(time.time())}"
    output_path = os.path.join(atlas_dir, f"{filename}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logging.getLogger("api").info("路线已生成: %s.json", filename)
    return {
        "filename": filename,
        "url": f"/atlas/histoAtlas.html?file={filename}",
        "segments": len(layers),
        "markers": len(markers)
    }


@app.post("/api/route/generate-from-names")
def generate_route_from_names(body: RouteGenerateFromNamesRequest):
    """从地名列表生成路线（自动解析地名到节点ID）"""
    dl = get_data_layer()
    nodes_info = _resolve_names_to_nodes(dl, body.place_names)

    if len(nodes_info) < 2:
        resolved_names = [n["name"] for n in nodes_info]
        failed = [name for name in body.place_names if name not in resolved_names]
        raise HTTPException(
            status_code=400,
            detail=f"有效节点不足2个。已匹配: {resolved_names}，无法匹配: {failed}"
        )

    return _generate_atlas_from_nodes(nodes_info, body.route_name, body.target_file)


# ============ 行程记忆接口 ============

TRAVEL_JSON_PATH = os.path.join(os.path.dirname(__file__), '..', 'travel.json')


@app.get("/api/travel/load")
def load_travel():
    """加载 travel.json 行程数据"""
    try:
        if os.path.exists(TRAVEL_JSON_PATH):
            with open(TRAVEL_JSON_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return {"content": data, "exists": True}
        else:
            return {"content": None, "exists": False}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取行程文件失败: {str(e)}")


class TravelSaveRequest(BaseModel):
    content: dict


@app.post("/api/travel/save")
def save_travel(body: TravelSaveRequest):
    """保存行程数据到 travel.json"""
    try:
        with open(TRAVEL_JSON_PATH, 'w', encoding='utf-8') as f:
            json.dump(body.content, f, ensure_ascii=False, indent=2)
        logging.getLogger("api").info("行程数据已保存到 travel.json")
        return {"message": "保存成功", "path": TRAVEL_JSON_PATH}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存行程文件失败: {str(e)}")


# ============ Agent 对话接口 ============

@app.post("/api/chat")
def chat(body: ChatMessage):
    """与 Agent 对话"""
    ag = get_agent()
    try:
        t0 = time.time()
        reply = ag.chat(body.message, body.travel_context)
        elapsed = time.time() - t0
        logging.getLogger("api").info(
            "💬 对话完成 (%.1fs) | 输入: %s", elapsed, body.message[:50]
        )
        route_data = ag.get_last_route()
        return {
            "reply": reply,
            "state": ag.get_state(),
            "route_data": route_data if route_data else None,
        }
    except Exception as e:
        logging.getLogger("api").error("❌ Agent 错误: %s", e)
        raise HTTPException(status_code=500, detail=f"Agent 错误: {str(e)}")


@app.post("/api/chat/reset")
def reset_chat():
    """重置对话"""
    ag = get_agent()
    ag.reset()
    return {"message": "对话已重置"}


@app.post("/api/reload")
def reload_api():
    """重新加载数据（修改JSON后调用）"""
    try:
        reload_data()
        dl = get_data_layer()
        return {
            "message": "数据已重新加载",
            "stats": {
                "places": len(dl.get_nodes_by_type('Place')),
                "spots": len(dl.get_nodes_by_type('Spot')),
                "waypoints": len(dl.get_nodes_by_type('Waypoint')),
                "roads": len(dl.G.edges)
            }
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"重新加载失败: {str(e)}")


# ============ 位置提取接口 ============

@app.post("/api/ingest")
def ingest_locations(body: IngestRequest):
    """从文字描述中提取位置信息并注册到图谱中

    流程：
    1. LLM 提取文本中的位置名称和类型
    2. 检查是否已存在于 name_index
    3. 对未知位置执行网络搜索填充详细信息
    4. 验证数据合法性
    5. 存储到对应的 JSON 文件并更新 name_index
    """
    try:
        reg = get_registrar()
        result = reg.ingest(body.text)

        # 如果有新数据写入，重新加载
        if result.new_count > 0:
            reload_data()

        return {
            "summary": {
                "total": len(result.locations),
                "new": result.new_count,
                "existing": result.existing_count,
                "failed": result.failed_count,
            },
            "locations": [
                {
                    "name": loc.name,
                    "type": loc.type,
                    "status": loc.status,
                    "id": loc.id,
                    "record": loc.record if loc.status == "new" else None,
                    "error": loc.error if loc.status == "failed" else None,
                }
                for loc in result.locations
            ],
            "errors": result.errors,
        }
    except Exception as e:
        logging.getLogger("api").error("❌ 位置提取错误: %s", e)
        raise HTTPException(status_code=500, detail=f"位置提取失败: {str(e)}")


@app.post("/api/ingest/preview")
def preview_ingest(body: IngestRequest):
    """预览提取结果，不实际写入数据

    用于用户确认后再提交
    """
    try:
        reg = get_registrar()
        result = reg.preview(body.text)

        return {
            "summary": {
                "total": len(result.locations),
                "new": result.new_count,
                "existing": result.existing_count,
                "failed": result.failed_count,
            },
            "locations": [
                {
                    "name": loc.name,
                    "type": loc.type,
                    "status": loc.status,
                    "id": loc.id,
                    "record": loc.record if loc.status == "new" else None,
                    "error": loc.error if loc.status == "failed" else None,
                }
                for loc in result.locations
            ],
            "errors": result.errors,
        }
    except Exception as e:
        logging.getLogger("api").error("❌ 预览错误: %s", e)
        raise HTTPException(status_code=500, detail=f"预览失败: {str(e)}")


# ============ 工具函数 ============

def _load_json(filename: str):
    filepath = os.path.join(DATA_DIR, filename)
    with open(filepath, 'r', encoding='utf-8') as f:
        return json.load(f)


def _save_json(filename: str, data):
    filepath = os.path.join(DATA_DIR, filename)
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
