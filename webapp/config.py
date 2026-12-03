# webapp/config.py
"""fires.json 结构校验。bbox 顺序约定 [minx, miny, maxx, maxy]（EPSG:4326，即经纬度）。"""
from __future__ import annotations

PHASES = ("before", "after")
_PHASE_KEYS = {"year", "dates", "window"}


def resolve_sources(doc: dict, root) -> dict:
    """把 sources 里的相对路径接到 root 下（绝对路径原样），原地改并返回 doc。
    使 fires.json 可跨机器部署（相对路径 + 运行时按仓库根解析）。"""
    from pathlib import Path
    root = Path(root)
    src = doc.setdefault("sources", {})
    for k in ("points_gpkg", "perimeters_gpkg"):
        p = Path(src[k])
        if not p.is_absolute():
            src[k] = (root / p).as_posix()
    return doc


def load_fires_config(doc: dict) -> dict:
    """校验 fires.json 结构，原样返回；任何违规抛 ValueError。"""
    if doc.get("schema_version") != 1:
        raise ValueError(f"schema_version 不支持: {doc.get('schema_version')} != 1")
    if not doc.get("project"):
        raise ValueError("缺少 project")
    for k in ("points_gpkg", "perimeters_gpkg"):
        if k not in (doc.get("sources") or {}):
            raise ValueError(f"sources 缺少 {k}")
    fires = doc.get("fires") or []
    if not fires:
        raise ValueError("fires 为空")
    ids = [f.get("id") for f in fires]
    if len(ids) != len(set(ids)):
        raise ValueError(f"火场 id 重复: {ids}")
    for f in fires:
        for k in ("id", "name", "ig_date", "bbox", "phases"):
            if k not in f:
                raise ValueError(f"火场 {f.get('id')} 缺字段 {k}")
        if len(f["bbox"]) != 4:
            raise ValueError(f"火场 {f['id']} bbox 必须 4 元素")
        for ph in PHASES:
            cfg = f["phases"].get(ph) or {}
            if not _PHASE_KEYS <= set(cfg):
                raise ValueError(f"火场 {f['id']} 相位 {ph} 缺字段: {_PHASE_KEYS - set(cfg)}")
            w = cfg["window"]
            if len(w) != 2 or w[0] >= w[1]:
                raise ValueError(f"火场 {f['id']} {ph} window 非法: {w}")
    return doc
