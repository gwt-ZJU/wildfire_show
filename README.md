# 野火 NAIP 对比界面 · 内网部署包

四场火（Tubbs/Thomas/Camp/Kincade）灾前/灾后 NAIP 对比 + USGS 损毁点 + NDVI 树冠遮挡分析 + 5km 区域推理对比。
影像经 Google Earth Engine 在线代理（瓦片按需拉取并本地缓存），数据文件全部内置。

## 另一台电脑部署（5 步）

```bash
# 1. 拉取
git clone https://github.com/gwt-ZJU/wildfire_show.git
cd wildfire_show

# 2. 建虚拟环境并装依赖（Python 3.10+）
python -m venv .venv
.venv\Scripts\activate          # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

# 3. 登录 Google Earth Engine（一次性，会弹浏览器授权；需要你有 EE 账号）
earthengine authenticate

# 4. 启动
python -m webapp.server
```

5. 浏览器打开 http://127.0.0.1:8020（本机）；给同局域网其他电脑访问用
   `python -m webapp.server --host 0.0.0.0`，对方访问 `http://<本机内网IP>:8020`。

## 说明

- **数据已内置**：USGS 点/边界、NDVI（树冠下案例依赖）、两区域推理轮廓——克隆即完整，无需额外拷贝
- **影像不内置**：NAIP/微软轮廓瓦片首次浏览时从 GEE 实时拉取并缓存到 `data/webapp/tile_cache/`（越看越快，永久缓存）
- 清缓存：`python -m webapp.server --clear-cache`
- 若改动火场配置：`python -m webapp.make_fires_json` 重新生成 `webapp/fires.json`
- 所有数据路径均相对仓库根，跨机器免改配置
