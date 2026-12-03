# webapp/make_fires_json.py
"""一次性生成 webapp/fires.json：年份对常量 + 边界 gpkg bbox + ±30 天窗口 + 数据源路径。"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POINTS = REPO_ROOT / "data/four_fires/usgs_four_fires.gpkg"
DEFAULT_PERIMETERS = REPO_ROOT / "data/four_fires/usgs_four_fires_perimeters.gpkg"
DEFAULT_OUT = Path(__file__).resolve().parent / "fires.json"

# 年份对唯一真源（spec §2 表；相位挂在火×时相上，绝不按年份假设）
FIRES = [
    {"id": "tubbs", "name": "Tubbs (2017)", "ig_date": "2017-10-09",
     "before": "2016-06-11", "after": "2018-07-25"},
    {"id": "thomas", "name": "Thomas (2017)", "ig_date": "2017-12-05",
     "before": "2016-07-19", "after": "2018-07-24"},
    {"id": "camp", "name": "Camp (2018)", "ig_date": "2018-11-08",
     "before": "2018-07-18", "after": "2020-07-09"},
    {"id": "kincade", "name": "Kincade (2019)", "ig_date": "2019-10-23",
     "before": "2018-07-25", "after": "2020-06-02"},
]

DEFAULT_PROJECT = "wildfire-516523"


def phase_window(date_str: str, days: int = 30) -> list[str]:
    d = date.fromisoformat(date_str)
    return [(d - timedelta(days=days)).isoformat(), (d + timedelta(days=days)).isoformat()]


def perimeter_bbox(perimeters_gdf, fire_id: str) -> list[float]:
    sub = perimeters_gdf[perimeters_gdf["Incid_Name"].str.casefold() == fire_id]
    if sub.empty:
        raise ValueError(f"边界 gpkg 无火场 {fire_id}")
    return [round(float(v), 6) for v in sub.to_crs(4326).total_bounds]


def build_doc(fires_spec: list[dict], perimeters_gdf, points_gpkg: str,
              perimeters_gpkg: str, project: str = DEFAULT_PROJECT,
              window_days: int = 30) -> dict:
    fires = []
    for s in fires_spec:
        fires.append({
            "id": s["id"], "name": s["name"], "ig_date": s["ig_date"],
            "bbox": perimeter_bbox(perimeters_gdf, s["id"]),
            "phases": {
                ph: {"year": int(s[ph][:4]), "dates": [s[ph]],
                     "window": phase_window(s[ph], window_days)}
                for ph in ("before", "after")
            },
        })
    return {
        "schema_version": 1,
        "project": project,
        "sources": {"points_gpkg": str(points_gpkg),
                    "perimeters_gpkg": str(perimeters_gpkg)},
        "fires": fires,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="生成 webapp/fires.json")
    p.add_argument("--points", type=Path, default=DEFAULT_POINTS)
    p.add_argument("--perimeters", type=Path, default=DEFAULT_PERIMETERS)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)
    import geopandas as gpd
    gdf = gpd.read_file(args.perimeters, layer="usgs_four_fires_perimeters")
    doc = build_doc(FIRES, gdf, args.points, args.perimeters)
    # 数据源写相对仓库根路径（跨机器部署：运行时由 server 解析）
    for k, v in doc["sources"].items():
        p = Path(v)
        if p.is_absolute():
            doc["sources"][k] = p.resolve().relative_to(REPO_ROOT).as_posix()
    args.out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写出 {args.out}（{len(doc['fires'])} 场火）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
