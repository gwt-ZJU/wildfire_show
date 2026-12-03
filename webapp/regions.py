# webapp/regions.py
"""5km 示例区域注册表 + 推理轮廓（mixed gpkg damage_outlines）→ GeoJSON。

REGIONS 是唯一真源：两个相接的 Camp 5km 方块，bbox 取自各自 download_summary.json
的 roi_bounds_4326；gpkg 为各区域 end_to_end_damage 产物（机器绝对路径，仅本机有效）。
"""
from __future__ import annotations

import json
from pathlib import Path

INFERENCE_FIELDS = ["predicted_class", "probability_destroyed", "evaluation", "origin"]

# 仓库根（本仓库=code/；发布包=包根）——相对路径统一挂这里
REPO_ROOT = Path(__file__).resolve().parents[1]

REGIONS = [
    {
        "id": "camp_north_5km",
        "title": "Camp 北区 5km",
        "fire": "camp",
        "bbox": [-121.62290631694201, 39.78673903156059,
                 -121.57799055273601, 39.82124506860992],
        "gpkg": "data/regions/camp_north_5km_damage_mixed.gpkg",
        "layer": "damage_outlines",
    },
    {
        "id": "camp_south_5km",
        "title": "Camp 南区 5km",
        "fire": "camp",
        "bbox": [-121.62290631694201, 39.75221567985474,
                 -121.57799055273601, 39.78673903156059],
        "gpkg": "data/regions/camp_south_5km_damage_mixed.gpkg",
        "layer": "damage_outlines",
    },
]


def resolve_gpkg_path(p: str, root=REPO_ROOT) -> str:
    """相对路径挂到仓库根（绝对路径原样）——跨机器部署的关键。"""
    path = Path(p)
    return (root / path).as_posix() if not path.is_absolute() else path.as_posix()


def get_region(region_id: str) -> dict:
    for r in REGIONS:
        if r["id"] == region_id:
            return r
    raise KeyError(region_id)


def inference_geojson(region: dict) -> dict:
    """读 mixed gpkg 的 damage_outlines 层 → 4326 → 字段裁剪 → GeoJSON dict。"""
    import geopandas as gpd
    gdf = gpd.read_file(resolve_gpkg_path(region["gpkg"]), layer=region["layer"])
    # 先 to_crs 再选列（列选择不含几何列会把 GeoDataFrame 降级成 DataFrame）
    return json.loads(gdf.to_crs(4326)[INFERENCE_FIELDS + ["geometry"]].to_json())
