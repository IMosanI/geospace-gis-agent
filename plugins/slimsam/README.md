# GeoSpace 可选插件 · SlimSAM 影像分割

用正点、负点和矩形在已有 GeoTIFF 上标记目标，确认预览后生成面图层或 GeoTIFF 掩膜。模型在本机 GIS 服务中使用 CPU 运行，处理过程中无需向外部推理服务发送影像。该插件没有随主程序启用，普通启动不会自动下载权重或安装 ONNX Runtime。

## 在本地 Web 工作台试用

下面的命令从本仓库根目录运行，适用于已配置好 `.venv`、Node.js 24 和 Web 构建依赖的 Linux 开发环境。首次使用时显式准备插件资源并构建前端。

```bash
./plugins/slimsam/start.sh --prepare --web-port 19847 --gis-port 19848 --data-dir .state/slimsam-demo
```

打开 [本机工作台](http://127.0.0.1:19847/)。这个命令使用独立的数据目录，原有工程不会自动出现在这里。可在「工程与设置 → 工程管理 → 打开工程包」导入示例，或直接在「遥感影像」页导入一幅 GeoTIFF。按 Ctrl+C 结束。再次使用可省略 `--prepare`，启动前只做本地校验。

1. 进入「遥感影像」，在「处理工具」下选择「SlimSAM · 提取面图层」或「SlimSAM · 生成掩膜」，确认输入影像。
2. 左键点在目标内部。按右键或切换到「负点」标记背景。选择「框选」后按住左键拖动，也可以在框内补点。撤销可逐步删除标记。
3. 检查绿色叠加区。默认保留含正点的四连通区域，并按矩形裁剪。自动推荐优先考虑提示是否满足，再比较模型评分。可切换三个候选并调整最小像素数。在伯克利示例的 512 × 512 航片上，屋顶西侧可放正点，若要选中庭则在中庭放正点、屋顶放负点。
4. 填写图层名，选择「保存到工程」。预览本身不创建图层。实际保存通过 GeoSpace 任务系统运行，成功后可在地图和「任务与成果」里查看。

## 加入已有 GeoSpace 环境

插件依赖本次新增的通用影像面板接口。若要在其他源码工作台启用，需同步相应的 GeoSpace 主程序更新并重建 Web 前端。本目录可放到仓库外，启动脚本支持用 `GEOSPACE_SOURCE_ROOT` 指定宿主仓库。

```bash
# 以下操作仅为当前插件准备资源。Python 环境需有 pip，或将 uv 加入 PATH。
.venv/bin/python plugins/slimsam/setup_slimsam.py
.venv/bin/python plugins/slimsam/setup_slimsam.py --check
npm --prefix apps/geospace-web run build
# 在同一终端用原有的命令重启 GIS 服务，保持原有数据目录。
export GEOSPACE_PLUGIN_DIRS="$PWD/plugins/slimsam${GEOSPACE_PLUGIN_DIRS:+:$GEOSPACE_PLUGIN_DIRS}"
```

默认将运行时和权重放在插件目录下的 `.deps/`，可在准备资源和启动服务前设置相同的绝对路径 `GEOSPACE_SLIMSAM_HOME`。资源目录需可写，预览进程和任务进程通过此目录下的文件锁错开大内存编码。依赖安装使用独立目标目录，宿主已有的 NumPy、SciPy、Pillow、Rasterio 等保持原样。外部 Python 插件在宿主进程中执行，只添加可信目录。

- 模型来自 [Xenova/slimsam-77-uniform 的固定版本](https://huggingface.co/Xenova/slimsam-77-uniform/tree/5850ab45f587c112167512ffef949107115e26a0/onnx)。两个 ONNX 文件合计约 38 MiB，大小和 SHA-256 记录在 [setup_slimsam.py](setup_slimsam.py)。本目录不包含权重。
- 离线安装可用 `.venv/bin/python plugins/slimsam/setup_slimsam.py --models /path/to/models --wheels /path/to/wheels`。模型目录内放 `vision_encoder.onnx` 和 `prompt_encoder_mask_decoder.onnx`。wheel 目录按目标系统的 CPU 和 Python 版本准备 `onnxruntime==1.32.0`、`flatbuffers==26.12.11`、`protobuf==7.37.1`。
- 临时停用可把 `ai.slimsam` 加到 `GEOSPACE_DISABLED_MODULES` 的逗号分隔列表并重启。彻底移除时同时移除对应的扫描路径和停用项，再重启。仅运行过上面的试用命令时，关闭该进程即可。标准面图层与栅格掩膜仍可打开，重新推理需要插件。

## 数据范围与结果含义

- 当前支持工程内的本地栅格和栅格成果。一次读取一个原始像元窗口，每边最多 1024 像素。大图默认读中央窗口，可在「影像窗口与 RGB 波段」设置起始列、行、宽度、高度和波段。行列从 0 开始，波段从 1 开始。编辑这些参数会暂停保存，选择「撤销窗口修改」可以恢复原来的标记并重新预览，应用新窗口后需要重新标记。
- 默认采用显示样式中的 RGB 或前三个波段，波段不足时复制第一波段。普通 8 位影像保留原值，其他数据按有效像素做 2% 到 98% 拉伸。三个波段任一无效的像素都排除。掩膜保留原始窗口的坐标系、仿射变换和 NoData，前景为 1，有效背景为 0。面图层仅矢量化前景，使用经纬度坐标。
- 结果为无类别的候选区域。模型评分用于比较候选，覆盖率按有效像素计算。屋顶、阴影和庭院的边界需人工复核。第一版不含文字搜建筑、全图自动分块、类别识别或地图主画布直接标记。
- 点坐标以当前窗口左上角为原点，按列、行记录。预览和任务共用推理逻辑。保存时比对输入、源影像版本、模型版本、有效区域及掩膜的摘要，并记录提示、模型文件摘要与窗口。内存只缓存最近一幅 RGB 裁片的编码结果。首次编码在本机测试中单进程峰值约 1.9 GiB，建议预留足够内存。

## 验证

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q plugins/slimsam/tests
# 已准备好模型时，用一幅单边不超过 1024 像素的真实 GeoTIFF 和一个有效的目标内点复验
PYTHONPATH=backend .venv/bin/python plugins/slimsam/tests/verify_local.py /path/to/berkeley-512.tif 171 250
```

第一条命令只用合成数据。第二条命令在临时工程中运行真实推理与两项保存任务，逐像素比较预览、掩膜、面图层回填结果，并在停用插件及不加载插件的进程中重新读取成果。只验证数据一致性，未用人工真值评定测绘精度。
