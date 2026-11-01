# Earth Engine 小范围真实验收

这是可选验证入口，尚不是工作台注册的 GEE 提供者。主应用和核心运行包不新增 Earth Engine 依赖。使用本机已有 OAuth 凭据和已登记的项目；凭据、项目配置及下载临时地址不提交仓库。

## 运行

在独立 Python 环境安装 requirements.txt。本人通过官方 Earth Engine 授权流程授权后执行（替换 YOUR_PROJECT）：

    python verify_ndvi.py --project YOUR_PROJECT --bbox 24.92576 60.19558 24.93274 60.19929 --start 2024-06-01 --end 2024-06-08 --output /path/to/new-result

输出目录必须新建或为空。日期结束值不包含当日。当前仅验收 Sentinel-2 SR Harmonized；不是任意数据集搜索器。最多10项候选、输出最多262144像元，下载最多32MB。网络代理由调用进程配置，不修改系统设置。

## 科学契约

按场景云量排序，再使用实际AOI的SCL分类4/5/6判定有效像元；B4/B8只乘0.0001一次。保留B4原10米UTM网格，输出为向外对齐的包围矩形（并非精确原WGS84多边形裁切）。原20米SCL用最近邻落到目标网格，不增加其观测分辨率。无有效像元明确失败，不擅换时间。

云端计算NDVI及明确网格的统计，下载真实五波段GeoTIFF后用NumPy独立核验掩膜/公式/统计。导出的 gee-inputs.tif 包含已标定红光、NIR、SCL；gee-ndvi.tif 包含云算NDVI。两者补写明确NoData=-9999、scale=1，保留CRS/网格。receipt.json 记录场景、查询、方法、数值误差和文件摘要，不含凭据或签名下载URL。

在工作台导入这两个TIFF；本地复算选择红1/NIR2/质量3、有效类4/5/6，禁止再次乘0.0001。以逐像元与网格对照验收，不能把预览图作为分析输入。

## 验证

    python -m unittest discover -s integrations/earthengine -p 'test_*.py'

真实网络验收需要本人授权，不作为无凭据CI的伪成功测试。失败日志仅显示异常类型，避免供应商异常泄漏签名地址。该入口尚无云任务持久恢复/大范围导出、Agent自主检索或原生云模型节点。

官方依据：[数据与波段](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED)、[认证](https://developers.google.com/earth-engine/guides/auth)、[小范围下载](https://developers.google.com/earth-engine/apidocs/ee-image-getdownloadurl)。
