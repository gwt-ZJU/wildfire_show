# webapp/compute_ndvi.py
"""USGS 点位 NDVI 离线管线（树冠遮挡分析）。

每 fire×phase：灾前/灾后 NAIP mosaic 的 normalizedDifference(['N','R'])，
点位 buffer 1.5m 窗口均值，分批 reduceRegions，落 parquet（idx=要素序号，
与 vector_layers.points_subset 过滤序一致——join 不变量）。
用法：python -m webapp.compute_ndvi [--fires kincade] [--overwrite]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from webapp.config import load_fires_config
from webapp.ee_layers import NAIP_COLLECTION, init_ee

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIRES_JSON = Path(__file__).resolve().parent / "fires.json"
DEFAULT_NDVI_DIR = REPO_ROOT / "data/webapp/ndvi"
PHASES = ("before", "after")


def batched(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def retry_call(fn, retries: int = 1, on_attempt=None):
    """执行 fn()；失败重试 retries 次；全部失败抛最后一个异常。on_attempt(i, e) 每次失败回调。"""
    last = None
    for attempt in range(1, retries + 2):
        try:
            return fn()
        except Exception as e:
            last = e
            if on_attempt:
                on_attempt(attempt, e)
    raise last


def set_ee_deadline(ms: int) -> None:
    """给后续 EE 调用设 hard deadline（防单批请求无限挂起）；API 不存在则跳过。"""
    import ee
    setter = getattr(ee.data, "setDeadline", None)
    if setter:
        setter(ms)


def write_ndvi_parquet(path: Path, values: list) -> None:
    import pandas as pd
    df = pd.DataFrame({
        "idx": range(len(values)),
        "ndvi": [float("nan") if v is None else float(v) for v in values],
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path)


def read_ndvi_array(path: Path) -> list:
    import pandas as pd
    df = pd.read_parquet(path).sort_values("idx")
    return df["ndvi"].tolist()


# ---- EE 网络薄层（无单元测试，Task 5 集成放行） ----
def ndvi_image(bbox: list, window: list):
    import ee
    col = (ee.ImageCollection(NAIP_COLLECTION)
           .filterBounds(ee.Geometry.Rectangle(bbox, proj="EPSG:4326", geodesic=False))
           .filterDate(window[0], window[1]))
    return col.mosaic().normalizedDifference(["N", "R"])


def sample_ndvi_batch(coords: list, bbox: list, window: list,
                      buffer_m: float = 1.5, scale: float = 1.0) -> dict:
    """coords: [(lon,lat)]；返回 {批内序号: ndvi均值或None}。"""
    import ee
    img = ndvi_image(bbox, window)
    fc = ee.FeatureCollection([
        ee.Feature(ee.Geometry.Point(lon, lat).buffer(buffer_m), {"idx": i})
        for i, (lon, lat) in enumerate(coords)
    ])
    feats = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(),
                              scale=scale).getInfo()["features"]
    # reduceRegions 输出属性名随 reducer 命名（mean），不是波段名 nd
    return {f["properties"]["idx"]: f["properties"].get("mean") for f in feats}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="计算 USGS 点位 NDVI（树冠遮挡）")
    p.add_argument("--fires-json", type=Path, default=DEFAULT_FIRES_JSON)
    p.add_argument("--ndvi-dir", type=Path, default=DEFAULT_NDVI_DIR)
    p.add_argument("--fires", default=None, help="逗号分隔 id 子集，默认全部")
    p.add_argument("--batch", type=int, default=5000)
    p.add_argument("--buffer-m", type=float, default=1.5)
    p.add_argument("--deadline-ms", type=int, default=300000,
                   help="每批 EE 调用的硬期限（防挂起），默认 5 分钟")
    p.add_argument("--overwrite", action="store_true")
    args = p.parse_args(argv)

    doc = load_fires_config(json.loads(args.fires_json.read_text(encoding="utf-8")))
    wanted = set(args.fires.split(",")) if args.fires else None
    init_ee(doc["project"])

    from webapp.vector_layers import load_points_layer, points_subset
    gdf = None
    for f in doc["fires"]:
        if wanted and f["id"] not in wanted:
            continue
        for phase in PHASES:
            out = args.ndvi_dir / f"ndvi_{f['id']}_{phase}.parquet"
            if out.exists() and not args.overwrite:
                print(f"[SKIP] {out.name} 已存在")
                continue
            if gdf is None:
                gdf = load_points_layer(doc["sources"]["points_gpkg"])
            sub = points_subset(gdf, f["id"]).to_crs(4326)
            coords = list(zip(sub.geometry.x, sub.geometry.y))
            vals: list = []
            w = f["phases"][phase]["window"]
            for chunk in batched(coords, args.batch):
                try:
                    set_ee_deadline(args.deadline_ms)
                    res = retry_call(
                        lambda: sample_ndvi_batch(chunk, f["bbox"], w,
                                                  buffer_m=args.buffer_m),
                        retries=1,
                        on_attempt=lambda i, e: print(
                            f"  [WARN] {f['id']}/{phase} 批次尝试 {i} 失败: "
                            f"{e.__class__.__name__}", flush=True))
                    vals.extend(res.get(j) for j in range(len(chunk)))
                except Exception as e:
                    # 单批彻底失败：该批置空继续，绝不让整场中断（保留证据于日志）
                    print(f"  [WARN] {f['id']}/{phase} 批次最终失败 "
                          f"({e.__class__.__name__}) → 该批 {len(chunk)} 点置空", flush=True)
                    vals.extend([None] * len(chunk))
                print(f"  {f['id']}/{phase}: {len(vals)}/{len(coords)}", flush=True)
            write_ndvi_parquet(out, vals)
            ok = sum(1 for v in vals if v is not None)
            print(f"[OK] {out.name} 有效 {ok}/{len(vals)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
