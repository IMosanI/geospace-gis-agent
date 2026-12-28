# GeoSpace Android 客户端 (`com.geospace.android`)

面向外业现场巡检、原生硬件 GPS 采集、自然语言空间分析与移动端成果导出的 GeoSpace Android 原生客户端。

连接前参阅 [Web 端 USB 与局域网设置](../geospace-web/README.md#手机连接)。在「图层与导出」中点「下载原件」可直接保存已托管的 GeoTIFF，不做坐标或格式转换；不再走 32 MiB 的 Base64 转换桥。旧版客户端请使用已配对的手机浏览器。

## 核心能力

- **一键配对与服务切换**：支持直接粘贴服务端 `Mobile / LAN URL（含 ?view=mobile&token=...）`，或使用 `USB 反向代理 127.0.0.1`、`模拟器 10.0.2.2` 预设；连接前执行 `/api/app/pair` 或 `/api/app/access-info` 预检并记忆最近 5 条服务配置。
- **Android 原生 JS 桥 (`window.GeoSpaceAndroid`)**：
  - `requestLocation`：调用 Android `LocationManager` 原生 GPS / Fused 定位，突破局域网明文 HTTP 浏览器禁用 Geolocation API 的限制，返回坐标、测量时间、可用的精度与海拔。只接受最近 60 秒内的有效定位，不将历史位置标记为新观测。
  - `downloadRasterFile`：在原生窗口确认后，从已配对服务流式保存原件或当前图层 TIFF（最多 1 GiB）。传输期间可以取消；中断时清理未完成的文件。Android 10 及以上保存到系统下载目录，旧版保存到应用专属目录并可分享。
  - `saveExportFile`（仅转换结果，最多 32 MiB）：保存 GPKG、GeoJSON、Shapefile、COG/GeoTIFF 等转换结果；保存路径规则与上文相同，可在完成提示中点「分享」。
  - `onShowFileChooser`：原生调起系统文件选择器导入矢量或栅格数据。
- **移动外业与完整桌面双视图**：工具栏一键在 `移动外业视图` 与 `完整桌面工作台` 间切换。

## 本地构建 APK（Windows + Android SDK）

源码位于 `apps/geospace-android`，Windows 下通过镜像脚本使用本地缓存的 Gradle 8.13 与 Android SDK 36 编译打包：

```powershell
powershell -ExecutionPolicy Bypass -File .\apps\geospace-android\scripts\build-apk.ps1
```

默认运行 `testDebugUnitTest assembleDebug` 并产出到：

- `.\releases\geospace-android-debug.apk`

## Linux / macOS 本地调试构建

准备完整 JDK 17 或 21、Gradle 8.13、Android SDK API 36 和 Build Tools 36.1.0（从官方源安装并完成 SDK 工具的许可配置），然后在仓库根目录执行：

```sh
export JAVA_HOME=/path/to/full-jdk
export ANDROID_HOME=/path/to/android-sdk
export GRADLE_BIN=/path/to/gradle-8.13/bin/gradle
bash apps/geospace-android/scripts/build-apk.sh
```

脚本检查工具版本、执行 JVM 单元测试和 debug 构建，打印本地 APK 路径及 SHA-256，不发布文件。使用预配置缓存离线构建可追加 `--offline`。即使构建通过，GPS 授权、USB/LAN、下载目录及取消清理仍需真实设备验收。

## 真机调试连接方式

1. **局域网 Wi-Fi 模式**（服务端监听 `0.0.0.0:18780`）：启动 `geospace-web` 后，复制终端打印的 `Mobile / LAN URL` 粘贴到 App 顶部「快捷配对链接」点击解析并连接。
2. **USB 数据线调试模式**（服务端保持默认安全的 `127.0.0.1:18780`）：连接手机并开启 USB 调试后执行：
   ```powershell
   adb reverse tcp:18780 tcp:18780
   adb install -r .\releases\geospace-android-debug.apk
   ```
   随后在 App 内点击「USB 反向代理 127.0.0.1」即可免令牌直连电脑端服务。


### 不依赖 Android SDK 的栅格传输回归

在仓库根目录用 JDK 17+ 运行（不替代真机的授权、系统下载目录与分享测试）：

```sh
out=$(mktemp -d)
javac -d "$out" apps/geospace-android/app/src/main/java/com/geospace/android/RasterTransfer.java \
  apps/geospace-android/scripts/tests/RasterTransferSmoke.java
java -Xmx32m -cp "$out" com.geospace.android.RasterTransferSmoke
```

测试在本机 HTTP 回环分别传输约 40 MB、100 MiB，逐字节摘要对照，检查取消、截断、非 TIFF 和不得跟随重定向。
