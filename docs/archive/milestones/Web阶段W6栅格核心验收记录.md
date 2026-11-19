# Web-W6 栅格资源与分析核心实施/验收记录

日期：2026-10-04。按用户要求由主代理开发核心；子代理仅核对官方契约、补边界测试及只读复查。

## 交付

建立独立STAC元信息目录与GeoTIFF栅格目录，保持矢量DatasetRef兼容。GeoTIFF最多32MiB/1048576像元/4194304波段单元/16波段；所有TIFF目录、SubIFD/掩膜/overview内部块在原生解码前检查，单块不超过16MiB。

统一注册15项真实工具：原4项；raster.describe/ndvi/threshold/clip/stats/points/reproject；insar.describe/normalize/anomaly；map.compose。新栅格结果为RasterResult，SVG为MapLayout；二进制产物不进入JSON，栅格、资产、任务和结果在SQLite事务中同时可见。任务图按geometry/raster输入类型校验并支持RasterResult节点引用。

NDVI按每波段scale/offset校准一次，取独立掩膜交集、有限非负反射率与非零分母，可指定原始质量类别。GeoTIFF输出NaN NoData，JSON记录标志，避免与合法-9999冲突。PNG预览真正重投影至EPSG:3857，NoData透明。

InSAR须明确数量、原单位、正方向和参考信息；统一至mm或mm/year、正值朝向传感器。LOS不自动解释为垂直沉降/抬升，未进行原始SAR干涉处理。制图输出SVG，含网格、北箭头、图例、中心纬度近似比例尺与来源；文本经XML校验和转义。

STAC查询当前保存Earth Search影像元信息与资产标识/校准值，最多20条/1MiB；不把足迹当像元，不自动下载整景COG，不读取签名或本地资产URI。

## 本阶段验证

后端480项通过（原385基线、94新核心/模型/接口/工作流测试及1项新增停用组合）；测试使用隔离库。独立后端复查Go：压缩tile bomb、非对齐裁剪、越界波段、XML非法字符和畸形TIFF标签均已修复并复验。前端已有65项基线通过，资源和15工具接入构建成功；浏览器实际验收留给下一阶段。

合成三波段：64×64，scale=.0001/offset=-.1；质量掩膜后NDVI有效4000、排除96、最大.6、均值.2716；NDVI≥.4选择1968像元。合成LOS：32×32，1020有效，绝对15阈值136像元/2区域。合成数据仅作数值验算，不作为真实观测或正式论文结果。

后续阶段完成资源与地图实际操作、自然语言模板规划、整体验收清单。已有Jev注册选择扩展至栅格派生元信息，真实模型烟测在集成阶段开展；不发送像元。三端完整部署、PostGIS和正式对照实验未提前标完成。

## 官方依据

- [Rasterio MemoryFile](https://rasterio.readthedocs.io/en/stable/topics/memory-files.html)
- [Rasterio masks](https://rasterio.readthedocs.io/en/stable/topics/masks.html)
- [STAC Item](https://github.com/radiantearth/stac-spec/blob/v1.1.0/item-spec/item-spec.md)
- [Earth Search radiometric calibration](https://github.com/Element84/earth-search#gainoffset-in-items-after-jan-25-2022)
- [ASF InSAR product interpretation](https://hyp3-docs.asf.alaska.edu/guides/insar_product_guide/)

依赖锁定rasterio1.5.2、numpy2.5.3，普通CPython3.14 WSL实际读写通过；源码/依赖保持ext4。实现提交`c2c0a59`已上传；[Project checks / 37175208444](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37175208444) backend/frontend成功。实际Web与自然语言集成见W7验收记录。
