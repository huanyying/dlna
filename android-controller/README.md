# Android Controller

这是 MiniDLNA Renderer 的 Android 配套控制器。桌面端持有播放列表，Android 端通过同一局域网的 JSON 控制接口操作。

## 构建

1. 安装 Android Studio（包含 Android SDK 35、JDK 17）。
2. 用 Android Studio 打开 `android-controller/`。
3. 等待 Gradle 同步完成。
4. 连接 Android 设备或启动模拟器。
5. 执行 `app > Run`，或运行 `gradle assembleDebug` 生成 APK。

仓库的 GitHub Actions 会在 Ubuntu runner 上安装 Gradle 8.11.1 和 Android SDK 35，并上传 `app-debug.apk` Artifact。

当前开发机没有 Android SDK/Gradle，因此仓库已生成源码工程但尚未在本机产出 APK。

## 使用

1. 启动桌面端 `start.cmd`。
2. 在桌面端“活动”日志找到 `Android 配对码`。
3. Android 与桌面连接同一 Wi-Fi。
4. Android 输入桌面地址，例如 `http://192.168.1.20:8099`，输入六位配对码并点击“配对”。
5. 添加 HTTP/HTTPS 音频 URL，或操作已有播放列表。

## 桌面控制接口

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/pair` | `{ "code": "123456" }` 换取 bearer token |
| GET | `/api/status` | 获取播放状态 |
| GET | `/api/playlist` | 获取播放列表 |
| POST | `/api/playlist` | 添加 `{ "url", "title", "artist" }` |
| POST | `/api/playlist/{id}/select` | 选择并播放 |
| POST | `/api/playlist/{id}/remove` | 移除 |
| POST | `/api/playlist/clear` | 清空 |
| POST | `/api/control` | `play_pause`、`stop`、`next`、`volume`、`mute`、`seek` |

除 `/api/pair` 外都需要 `Authorization: Bearer <token>`。配对码有效期 15 分钟，桌面端不把 token 写入磁盘。

