# MiniDLNA Renderer

Windows 桌面版 DLNA 音频接收端（MediaRenderer）。手机把音乐通过 DLNA/UPnP 投送到这台电脑后，界面显示当前歌曲、播放状态与进度，并可直接播放/暂停、停止、拖动进度、调节音量与静音。

基于 **Python + PySide6 (Qt 6) + QtMultimedia**，界面为原生 Windows 窗口，无边框以外的系统交互（最小化/最大化/贴边/任务栏/托盘）全部保留。

![播放界面](docs/screenshot-playing.png)

## 功能

- **手机投送**：完整实现 SSDP 发现 + UPnP 设备/服务描述 + AVTransport / RenderingControl / ConnectionManager 的 SOAP 控制
- **真实播放**：QtMultimedia(FFmpeg) 拉取手机提供的 HTTP 音频流，支持 mp3 / flac / wav / m4a / aac / ogg / opus 等
- **真实控制**：真正的暂停 / 继续、停止、跳转进度、音量 0-100、静音；音量与手机端双向同步
- **歌曲信息**：解析 DIDL-Lite 的标题/歌手/专辑/封面，并回传当前位置、时长给手机
- **自动连播**：手机通过 `SetNextAVTransportURI` 设置下一首后，曲终自动切换
- **GENA 事件**：手机端可订阅状态变化，服务端会主动推送
- **设备发现与网络**：自动检测网卡并按局域网可达性排序推荐；设置里可改设备名、网卡、端口
- **Windows 集成**：系统托盘常驻（可选）、关闭到托盘、单实例、深色标题栏、任务栏独立图标

## 目录

| 路径 | 说明 |
|---|---|
| `main.py` | 程序入口 |
| `app/upnp/` | 协议层：`ssdp.py` 发现、`server.py` HTTP、`dispatcher.py` SOAP/GENA、`engine.py` 状态机、`didl.py` 元数据 |
| `app/ui/` | 界面：主窗口、播放器卡片、设备卡片、活动面板、设置对话框、矢量图标 |
| `app/player.py` | QtMultimedia 播放后端（跨线程队列调用） |
| `app/runtime.py` | 运行时编排：设置、播放引擎、服务生命周期及 UI 快照 seam |
| `app/netutil.py` | 网卡枚举与推荐排序 |
| `app/settings.py` | 配置读写（AppData，不可写时回退到项目 `.config/`） |
| `tools/discover.py` | 测试用 SSDP 发现脚本 |
| `tests/` | 协议与运行时单元测试（pytest） |

## 模块结构

`MainWindow` 负责界面装配、读模型投影和用户输入转发。`RuntimeController` 持有设置、播放引擎/后端、RendererService 生命周期和网卡扫描，并通过 Qt signals 发布快照、活动记录与服务状态。窗口不再构造 RendererEngine / QtPlaybackBackend / RendererService，也不访问可变的 renderer state。

停止网络监听与关闭播放后端是两个不同的生命周期：运行时控制器在最终关闭时释放后端，因此重启 DLNA 接收端不会复用已关闭的 Qt 播放后端。

## 运行

双击 `start.cmd` 即可。首次使用前需要准备虚拟环境和依赖：

```powershell
# 在项目目录中
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

或者直接安装 PySide6：

```powershell
.\.venv\Scripts\python.exe -m pip install PySide6
```

说明：

- 需要 **Windows 10 1809+ 64 位** 和 **Python 3.10+**。`venv` 由标准库自带；<code>tkinter</code> 不是必需。
- 运行还要 **VC++ 2015-2022 运行库**（Qt 6 需要；多数 Windows 已安装）。
- `start.cmd` 使用可见的 `python.exe` 运行，启动失败时会保留错误窗口；`start-debug.cmd` 会在任何退出后暂停。
- 命令行参数：`--ip <网卡IP>` `--port <端口>` `--name <设备名>` `--no-autostart` `--verbose`。

## 使用

1. 启动后接收端自动开始监听，顶部卡片会显示 `http://<本机IP>:<端口>/description.xml`。
2. 手机与本机连接同一个 Wi-Fi，在手机音乐 App（如椒盐音乐、网易云音乐、QQ音乐）里选择「DLNA / 投送 / 投放设备」，应能看到设备名（默认 `MiniDLNA Renderer`）。
3. 选择设备后开始播放，电脑端界面同步显示歌曲信息与状态。
4. 在界面中可暂停/继续、停止、拖动进度、调节音量。
5. 手机搜不到设备时：
   - 确认顶部显示的 IP 是当前 Wi-Fi 网卡的 IP（不是 VMware / Tailscale / 蓝牙）；
   - 到「设置」切换“网络接口”后保存；
   - 确认防火墙放行程序（首次启动 Windows 可能弹出提示，选择“允许”）；
   - 部分手机需要先连上同一路由器，且路由器未开启“AP 隔离”。

## 端口与防火墙

- SSDP：UDP 1900（组播 239.255.255.250）
- HTTP 控制与媒体：默认 TCP 8099（可在设置中修改）
- 首次运行如弹出 Windows 防火墙询问，请允许「专用网络」。

## 配置与日志

- 配置文件：`%LOCALAPPDATA%\MiniDLNA Renderer\settings.json`（不可写时自动回退到项目 `.config\settings.json`）
- 日志：`%LOCALAPPDATA%\MiniDLNA Renderer\renderer.log`（同样可能回退到项目 `.config\`）
- 设备 UUID 首次生成后保存在配置中，跨次启动保持不变，手机端会记住设备

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

测试覆盖：DIDL 解析、SOAP 响应与错误、状态机/自动连播、HTTP 设备描述与控制接口、GENA 订阅、SSDP 报文，以及 RuntimeController 的启动/失败重试/停止/重启/设置持久化与读模型。

## Android 控制器

项目新增 `android-controller/` Kotlin + Jetpack Compose 工程。桌面端启动后会在活动日志显示六位 Android 配对码；控制接口和工程说明见 `android-controller/README.md`。Android 与桌面在同一局域网时，输入桌面地址和配对码即可控制队列。首版支持 HTTP/HTTPS 音频 URL、播放列表增删、选择播放、播放/暂停、停止、下一首和状态刷新。

Android 工程需要 Android Studio 或 Gradle/Android SDK 构建，桌面端本身不依赖 Android 工具链。

## 后续计划（精简版）

只保留两个高价值方向，避免同时拆分过多模块：

1. **生命周期稳定化**：HTTP/SSDP partial-start、重复 stop 和线程/socket 释放契约已收紧，并有真实 loopback smoke test 锁定行为。
2. **GENA 可靠性**：订阅通知已改为有界 FIFO worker，保证初始事件与增量事件的 SEQ 顺序，过期 SID 不可复活，关闭时清理订阅并停止入队。

下一步只在实际设备联调发现协议兼容问题时再改 SOAP 解析；不再预先拆分更多模块。

暂不启动 RendererSession、视频、多房间或大规模 UI 拆分。这些方向只有在现有协议稳定性确实需要时再进入计划。
