# webapp/inference_points.py
"""全区域推理点：注册表 + 原始 json → 去重 → 平铺数组载荷（实测 1.6MB，gzip 后 ~304KB）。

spec: docs/superpowers/specs/2026-12-03-inference-points-layer-design.md
重叠瓦片致同一坐标出现多次（最多 4 次，分数/split 不同）——展示层按坐标去重，
保留 score 最高一条（平分取先出现）。
"""
from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SPLIT_CODE = {"train": 0, "val": 1, "test": 2}
REQUIRED_FIELDS = ("lon", "lat", "label", "score", "split")

# 相对路径挂仓库根（绝对路径原样）——与 regions.py 同一模式，跨机器部署
# 注意：载荷按注册表键落盘缓存（inferpts_{key}），重新导出 json 后需 --clear-cache
INFERENCE_POINTS = [
    {"key": "camp_full", "fire": "camp",
     "path": "data/inference/inference_points_camp_full.json"},
]


def resolve_json_path(p: str, root=REPO_ROOT) -> str:
    path = Path(p)
    return (root / path).as_posix() if not path.is_absolute() else path.as_posix()


def get_entry(key: str) -> dict:
    for e in INFERENCE_POINTS:
        if e["key"] == key:
            return e
    raise KeyError(key)


def dedupe(points: list[dict]) -> list[dict]:
    """同 (lon, lat) 保留 score 最高；平分取先出现（dict 插入序即先出现序）。"""
    best: dict[tuple, dict] = {}
    for p in points:
        k = (p["lon"], p["lat"])
        cur = best.get(k)
        if cur is None or p["score"] > cur["score"]:
            best[k] = p
    return list(best.values())


def _validate(points: list[dict]) -> None:
    for i, p in enumerate(points):
        missing = [f for f in REQUIRED_FIELDS if f not in p]
        if missing:
            raise ValueError(f"第 {i} 点缺字段 {missing}")
        if p["split"] not in SPLIT_CODE:
            raise ValueError(f"第 {i} 点 split 非法: {p['split']!r}")
        if p["label"] not in (0, 1):
            raise ValueError(f"第 {i} 点 label 非法: {p['label']!r}")


def compact_payload(doc: dict) -> dict:
    """原始导出 json → 平铺数组载荷：points/ids/tiles 三数组按下标对位。"""
    points = doc.get("points")
    if not isinstance(points, list) or not points:
        raise ValueError("json 无 points 数组或为空")
    _validate(points)
    kept = dedupe(points)
    lons = [p["lon"] for p in kept]
    lats = [p["lat"] for p in kept]
    meta = doc.get("meta", {})
    return {
        "bbox": [min(lons), min(lats), max(lons), max(lats)],
        "meta": {"model": meta.get("model", ""),
                 "threshold": meta.get("threshold"),
                 "n_raw": len(points), "n_dedup": len(kept)},
        "points": [[p["lon"], p["lat"], p["label"], round(p["score"], 4),
                    SPLIT_CODE[p["split"]]] for p in kept],
        "ids": [p.get("id") for p in kept],
        "tiles": [p.get("tile") for p in kept],
    }


def load_payload(entry: dict) -> dict:
    """读文件 → compact_payload；缺文件抛 LookupError（路由 404）。"""
    path = Path(resolve_json_path(entry["path"]))
    if not path.exists():
        raise LookupError(f"推理点文件不存在: {path}")
    return compact_payload(json.loads(path.read_text(encoding="utf-8")))
