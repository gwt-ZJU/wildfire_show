# webapp/vector_layers.py
"""gpkg → GeoJSON（字段裁剪控体积）+ 首次转换落盘缓存。gpd 惰性导入（DLL 引导兼容）。"""
from __future__ import annotations

import json
from pathlib import Path

POINT_FIELDS = ["Fire_ID", "fire_name", "ig_date", "bldg_cond", "expos_type"]
PERIMETER_FIELDS = ["Fire_ID", "Incid_Name", "Ig_Date", "Year"]


def _plain(gdf, fields: list[str]):
    """日期列（pandas.Timestamp/datetime.date）→ 'YYYY-MM-DD'，其余原样。"""
    gdf = gdf.copy()
    for col in fields:
        gdf[col] = gdf[col].map(
            lambda v: v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else v)
    return gdf


def points_subset(gdf, fire_id: str):
    """按 fire_name(casefold) 过滤；布尔掩码保序——compute_ndvi 与本模块共用（join 不变量）。"""
    return gdf[gdf["fire_name"].str.casefold() == fire_id]


def _num_or_none(v):
    if v is None or v != v:  # None 或 NaN
        return None
    return round(float(v), 3)


def points_geojson(gdf, fire_id: str, ndvi: dict | None = None) -> dict:
    sub = points_subset(gdf, fire_id)
    if sub.empty:
        raise LookupError(f"点 gpkg 无火场 {fire_id}")
    # 先 to_crs 再选列：列选择不含几何列会把 GeoDataFrame 降级成 DataFrame
    gj = json.loads(_plain(sub.to_crs(4326), POINT_FIELDS)
                    [POINT_FIELDS + ["geometry"]].to_json())
    if ndvi:
        pre, post = ndvi.get("pre"), ndvi.get("post")
        for i, feat in enumerate(gj["features"]):
            props = feat["properties"]
            if pre is not None and i < len(pre):
                props["ndvi_pre"] = _num_or_none(pre[i])
            if post is not None and i < len(post):
                props["ndvi_post"] = _num_or_none(post[i])
    return gj


def perimeter_geojson(gdf, fire_id: str) -> dict:
    sub = gdf[gdf["Incid_Name"].str.casefold() == fire_id]
    if sub.empty:
        raise LookupError(f"边界 gpkg 无火场 {fire_id}")
    return json.loads(_plain(sub.to_crs(4326), PERIMETER_FIELDS)
                      [PERIMETER_FIELDS + ["geometry"]].to_json())


def cached_geojson(cache_dir: Path, name: str, builder, suffix: str = ".geojson") -> Path:
    """not exists → builder() → 原子写；返回缓存文件路径。"""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{name}{suffix}"
    if not path.exists():
        payload = builder()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    return path


def load_points_layer(gpkg_path: str):
    import geopandas as gpd
    return gpd.read_file(gpkg_path, layer="usgs_four_fires")


def load_perimeters_layer(gpkg_path: str):
    import geopandas as gpd
    return gpd.read_file(gpkg_path, layer="usgs_four_fires_perimeters")
