# webapp/server.py
"""野火 NAIP web 服务：瓦片代理 + 三 API + 静态前端。

用法：
  python -m webapp.server                       # 启动（默认 0.0.0.0:8020）
  python -m webapp.server --clear-cache         # 清空瓦片+GeoJSON 缓存
EE 认证失败启动即报错（提示 earthengine authenticate），绝不静默降级。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIRES_JSON = Path(__file__).resolve().parent / "fires.json"
CACHE_ROOT = REPO_ROOT / "data/webapp/tile_cache"
GEO_CACHE = REPO_ROOT / "data/webapp/geo"
PHASES = ("before", "after")
TILE_LAYERS = ("before", "after", "msbuild")  # msbuild = 微软建筑轮廓（矢量 style 渲染）


def load_ndvi_arrays(ndvi_dir: Path, fire_id: str) -> dict:
    """读 {phase: [ndvi 按要素序]}；缺 parquet 的相位不进 dict。"""
    from webapp.compute_ndvi import PHASES, read_ndvi_array
    out = {}
    for phase in PHASES:
        p = Path(ndvi_dir) / f"ndvi_{fire_id}_{phase}.parquet"
        if p.exists():
            out[phase] = read_ndvi_array(p)
    return out


def create_app(fires_doc: dict, tile_service, geo_dir: Path, static_dir: Path,
               ndvi_dir: Path | None = None, regions: list | None = None,
               inference_points: list | None = None,
               password: str | None = None):
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse, Response
    from fastapi.staticfiles import StaticFiles

    from webapp.vector_layers import (cached_geojson, load_perimeters_layer,
                                      load_points_layer, perimeter_geojson,
                                      points_geojson)

    app = FastAPI(title="wildfire naip viewer")
    fires = {f["id"]: f for f in fires_doc["fires"]}
    sources = fires_doc["sources"]

    # 可选 Basic Auth（公网/隧道暴露时启用；用户名固定 viewer，密码来自环境变量）
    if password:
        import base64
        import hmac

        @app.middleware("http")
        async def basic_auth(request, call_next):
            auth = request.headers.get("authorization", "")
            ok = False
            if auth.startswith("Basic "):
                try:
                    cred = base64.b64decode(auth[6:]).decode("utf-8")
                    _user, _sep, pw = cred.partition(":")
                    ok = hmac.compare_digest(pw, password)
                except Exception:
                    ok = False
            if not ok:
                return Response(status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="wildfire"'})
            return await call_next(request)

    @app.get("/tiles/{fire_id}/{phase}/{z}/{x}/{y}.png")
    def tile(fire_id: str, phase: str, z: int, x: int, y: int):
        if fire_id not in fires:
            raise HTTPException(404, f"未知火场 {fire_id}")
        if phase not in TILE_LAYERS:
            raise HTTPException(404, f"未知图层 {phase}（应为 before|after|msbuild）")
        from webapp.tile_service import UpstreamError
        try:
            data = tile_service.get_tile(fire_id, phase, z, x, y)
        except UpstreamError as e:
            raise HTTPException(504, f"上游暂不可用: {e}")
        return Response(content=data, media_type="image/png")

    @app.get("/api/fires")
    def api_fires():
        return [{"id": f["id"], "name": f["name"], "ig_date": f["ig_date"],
                 "bbox": f["bbox"],
                 "phases": {p: {"year": f["phases"][p]["year"],
                                "dates": f["phases"][p]["dates"]} for p in PHASES}}
                for f in fires_doc["fires"]]

    def _geojson_response(name: str, builder, suffix: str = ".geojson"):
        try:
            path = cached_geojson(geo_dir, name, builder, suffix=suffix)
        except LookupError as e:
            raise HTTPException(404, str(e))
        # no-store：GeoJSON 会随数据演进变化（如 NDVI 后到），禁止浏览器启发式缓存旧响应
        return FileResponse(
            path,
            media_type="application/geo+json" if suffix == ".geojson" else "application/json",
            headers={"Cache-Control": "no-store"})

    @app.get("/api/points/{fire_id}.geojson")
    def api_points(fire_id: str):
        if fire_id not in fires:
            raise HTTPException(404, f"未知火场 {fire_id}")
        arrays = load_ndvi_arrays(ndvi_dir, fire_id) if ndvi_dir else {}
        ndvi = {k: arrays[v] for k, v in (("pre", "before"), ("post", "after"))
                if v in arrays} or None
        # 缓存名随 NDVI 可用性变化：parquet 后到会自动换名重建（旧缓存不会带病服务）
        cache_name = f"{fire_id}_points_ndvi" if ndvi else f"{fire_id}_points"
        return _geojson_response(
            cache_name,
            lambda: points_geojson(load_points_layer(sources["points_gpkg"]),
                                   fire_id, ndvi=ndvi))

    @app.get("/api/perimeters/{fire_id}.geojson")
    def api_perimeters(fire_id: str):
        if fire_id not in fires:
            raise HTTPException(404, f"未知火场 {fire_id}")
        return _geojson_response(
            f"{fire_id}_perimeter",
            lambda: perimeter_geojson(load_perimeters_layer(sources["perimeters_gpkg"]),
                                      fire_id))

    # ---- 5km 示例区域：推理轮廓 vs 微软轮廓 ----
    # 注意：必须在 app.mount("/") 之前注册——mount 在 "/" 会吞掉其后注册的所有路由
    if regions is not None:
        from webapp.regions import inference_geojson
        regions_by_id = {r["id"]: r for r in regions}

        @app.get("/api/regions")
        def api_regions():
            return [{"id": r["id"], "title": r["title"], "fire": r.get("fire"),
                     "bbox": r["bbox"]}
                    for r in regions]

        @app.get("/api/inference/{region_id}.geojson")
        def api_inference(region_id: str):
            region = regions_by_id.get(region_id)
            if region is None:
                raise HTTPException(404, f"未知区域 {region_id}")
            return _geojson_response(
                f"infer_{region_id}",
                lambda: inference_geojson(region))

    # ---- 全区域推理点（去重后平铺数组；注册表见 webapp/inference_points.py） ----
    if inference_points:
        from webapp.inference_points import load_payload
        ip_by_key = {e["key"]: e for e in inference_points}

        @app.get("/api/inference-points/{key}.json")
        def api_inference_points(key: str):
            entry = ip_by_key.get(key)
            if entry is None:
                raise HTTPException(404, f"未知推理点集 {key}")
            return _geojson_response(
                f"inferpts_{key}", lambda: load_payload(entry), suffix=".json")

    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
    return app


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="野火 NAIP web 界面")
    p.add_argument("--fires-json", type=Path, default=DEFAULT_FIRES_JSON)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8020)
    p.add_argument("--clear-cache", action="store_true", help="清空瓦片+GeoJSON 缓存后退出")
    p.add_argument("--password", default=None,
                   help="启用 Basic Auth（用户名 viewer）；默认读环境变量 WEBAPP_PASSWORD")
    args = p.parse_args(argv)

    if args.clear_cache:
        from webapp.tile_cache import clear_cache
        clear_cache(CACHE_ROOT)
        shutil.rmtree(GEO_CACHE, ignore_errors=True)
        print(f"已清空 {CACHE_ROOT} 与 {GEO_CACHE}")
        return 0

    import httpx
    from webapp.config import load_fires_config, resolve_sources
    from webapp.ee_layers import (init_ee, make_fetch_map_id,
                                  make_fetch_msbuild_map_id)
    from webapp.tile_service import TileService

    doc = load_fires_config(json.loads(args.fires_json.read_text(encoding="utf-8")))
    resolve_sources(doc, REPO_ROOT)  # fires.json 内相对路径 → 仓库根（跨机器部署）
    init_ee(doc["project"])  # 凭证缺失在此报错，绝不静默
    naip_fetch = make_fetch_map_id(doc["fires"])
    ms_fetch = make_fetch_msbuild_map_id(doc["fires"])

    def fetch(fire: str, phase: str) -> str:
        return ms_fetch(fire, phase) if phase == "msbuild" else naip_fetch(fire, phase)

    tile_service = TileService(CACHE_ROOT, fetch, httpx.Client(timeout=10.0))
    import os
    from webapp.regions import REGIONS
    from webapp.inference_points import INFERENCE_POINTS
    password = args.password or os.environ.get("WEBAPP_PASSWORD")
    app = create_app(doc, tile_service, GEO_CACHE,
                     Path(__file__).resolve().parent / "static",
                     ndvi_dir=REPO_ROOT / "data/webapp/ndvi",
                     regions=REGIONS,
                     inference_points=INFERENCE_POINTS,
                     password=password)

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
