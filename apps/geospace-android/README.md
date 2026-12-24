# GeoSpace Android 客户端 (`com.geospace.android`)

面向外业现场巡检、原生硬件 GPS 采集、自然语言空间分析与移动端成果导出的 GeoSpace Android 原生客户端。

连接前参阅 [Web 端 USB 与局域网设置](../geospace-web/README.md#手机连接)。当前原生保存桥限制为 32 MiB，更大原件请使用浏览器下载。

## 核心能力

- **一键配对与服务切换**：支持直接粘贴服务端 `Mobile / LAN URL（含 ?view=mobile&token=...）`，或使用 `USB 反向代理 127.0.0.1`、`模拟器 10.0.2.2` 预设；连接前执行 `/api/app/pair` 或 `/api/app/access-info` 预检并记忆最近 5 条服务配置。
- **Android 原生 JS 桥 (`window.GeoSpaceAndroid`)**：
  - `requestLocation`：调用 Android `LocationManager` 原生 GPS / Fused 定位，突破局域网明文 HTTP 浏览器禁用 Geolocation API 的限制，返回精确经纬度、精度与海拔。
  - `saveExportFile`：通过系统 `MediaStore.Downloads` 将 GPKG、GeoJSON、Shapefile、COG/GeoTIFF 等成果直接写入系统 `Download/GeoSpace/` 目录并调起系统分享弹窗。
  - `onShowFileChooser`：原生调起系统文件选择器导入矢量或栅格数据。
- **移动外业与完整桌面双视图**：工具栏一键在 `移动外业视图` 与 `完整桌面工作台` 间切换。

## 本地构建 APK（Windows + Android SDK）

源码位于 `apps/geospace-android`，Windows 下通过镜像脚本使用本地缓存的 Gradle 8.13 与 Android SDK 36 编译打包：

```powershell
powershell -ExecutionPolicy Bypass -File .\apps\geospace-android\scripts\build-apk.ps1
```

默认运行 `testDebugUnitTest assembleDebug` 并产出到：

- `.\releases\geospace-android-debug.apk`

## 真机调试连接方式

1. **局域网 Wi-Fi 模式**（服务端监听 `0.0.0.0:18780`）：启动 `geospace-web` 后，复制终端打印的 `Mobile / LAN URL` 粘贴到 App 顶部「快捷配对链接」点击解析并连接。
2. **USB 数据线调试模式**（服务端保持默认安全的 `127.0.0.1:18780`）：连接手机并开启 USB 调试后执行：
   ```powershell
   adb reverse tcp:18780 tcp:18780
   adb install -r .\releases\geospace-android-debug.apk
   ```
   随后在 App 内点击「USB 反向代理 127.0.0.1」即可免令牌直连电脑端服务。
