# Capacitor Android 构建与调试

MPP 使用 `web/src/` 作为 PC、服务器和 Android 的唯一 UI 源码。`web/android/` 承载 Android 启动、Keystore、安全分享、文本下载、离线资料库、系统返回键和构建配置。

## 环境

- Node.js 22 或更高版本
- Java 21（Android Studio 内置 JBR 21，或 macOS Homebrew 安装的 `openjdk@21`）
- Android SDK Platform 36、Build Tools 35+
- 已连接的 Android 设备或模拟器（仅真机联调时需要）

macOS 不安装完整 Android Studio 时，可直接通过 Homebrew 准备命令行构建环境（`web/scripts/android-gradle.mjs` 会自动定位以下默认路径）：

```bash
brew install openjdk@21
brew install --cask android-commandlinetools
JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home yes | sdkmanager --licenses
JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home sdkmanager "platform-tools" "platforms;android-36" "build-tools;35.0.0"
```

## 常用命令

在 `web/` 目录运行：

```powershell
npm run android:add    # 仅在 Android 工程尚未生成时使用
npm run android:sync   # 构建 web/dist 并同步原生工程
npm run android:run    # 同步、安装并启动 Debug App
npm run android:debug  # 生成可侧载 Debug APK
npm run android:apk    # 生成 Release APK
npm run android:aab    # 生成应用商店 Release AAB
npm run android:check  # 前端与 Android 完整检查
npm run android:open   # 使用 Android Studio 打开工程
```

Debug APK 位于 `web/android/app/build/outputs/apk/debug/app-debug.apk`，Release APK/AAB 位于 `web/android/app/build/outputs/apk/release/` 和 `web/android/app/build/outputs/bundle/release/`。`versionName` 直接读取仓库根目录 `pyproject.toml`。

## 在 Android Studio 开发

1. 在 `web/` 下运行 `npm ci` 和 `npm run android:sync`，再运行 `npm run android:open`。用 Android Studio 打开 `web/android`，Gradle JDK 选内置 JBR 21。
2. 在 Device Manager 创建 API 36 模拟器，或连接允许 USB 调试的手机。在应用的 Run 配置下选 Debug。IDE 启动调试构建时，Gradle 的 `refreshWebAssets` 任务会在网页源码改变后重建并复制资源。更新 Capacitor 插件后需重新执行 `npm run android:sync`。
3. 在 Android Studio 的 Gradle 面板运行 `:app:testDebugUnitTest`、`:app:lintDebug`。可单独运行 `OfflineWorkspaceTest`。其中的慢封面测试会阻塞图片请求，检查正文能否提前阅读，并确认完整同步前游标保持不变。
4. 用下节的端口转发连接本机服务。首次同步时打开列表第一条记录，检查能否在同步完成前阅读。再切飞行模式，重开最近正文，最后联网检查封面。使用 Logcat 查看原生异常，使用 Chrome 的 `chrome://inspect/#devices` 查看 WebView 的 Network 和 Performance。

## 在小内存 Linux 服务器构建

准备 JDK 21、Android SDK、Node.js 和项目依赖。设置 `JAVA_HOME`、`ANDROID_HOME` 和单独的 `GRADLE_USER_HOME`。可以在该 Gradle 目录的 `gradle.properties` 中限制单次构建资源。

```properties
org.gradle.jvmargs=-Xmx768m -XX:MaxMetaspaceSize=384m -XX:ActiveProcessorCount=2 -Dfile.encoding=UTF-8
org.gradle.workers.max=1
org.gradle.parallel=false
org.gradle.daemon=false
```

在仓库根目录用 `python scripts/verify.py --staged --serial` 依次检查已暂存的模块。该模式将 Vitest、pytest 和 Gradle 的并发数设为 1。Vitest 每个用例默认限时 20 秒，整轮检查上限为 60 分钟。默认并行检查仍为 5 分钟。运行 `npm --prefix web run android:debug` 生成 Debug APK。用手机或工作站上的 Android Studio 做触摸、网络和 WebView 联调。不同机器的调试签名可能不同，使用独立测试设备或配置文件，避免覆盖已有数据。

## 连接本机服务

FastAPI 固定使用 18000 端口。本机服务启动后，为 USB 设备或模拟器建立反向端口：

```powershell
adb reverse tcp:18000 tcp:18000
```

App 的服务器地址填写 `http://localhost:18000`。局域网设备可填写 `http://192.168.x.x:18000`；长期远程访问使用 HTTPS 域名。

Debug 构建允许 localhost 与局域网 HTTP，Release 构建要求 HTTPS。服务器需要在防火墙和反向代理中开放对应入口。

构建时可通过 `VITE_MPP_DEFAULT_SERVER_URL` 预填首次启动的服务器地址。用户保存过的地址优先；API Token 继续由用户输入并写入 Android Keystore。

## Android 行为

- 服务器地址保存在 Capacitor Preferences。
- API Token 使用 Android Keystore AES-GCM 加密，密文只保存在 App 私有目录。
- API 请求携带 Bearer Token；受保护的媒体请求使用连接验证时建立的 HttpOnly 会话。
- Android 分享面板的文本和 URL 会进入“处理”页。
- 摘要、字幕和导图文本下载到系统 `Downloads/MPP` 目录。
- 原生 SQLite 保存归档索引、revision、文件清单和同步 cursor；正文和图片保存到 App 私有目录。
- 联网时文件页直接读取服务器目录，包括新建文件夹、排队中、处理失败和已完成的内容；服务器不可达时回退到下载过的离线归档。
- 前台通过共享 SSE 接收任务和文件夹变更通知，合并 300ms 内的事件后刷新。每 15 秒补查一次；回到前台、网络恢复和 SSE 重连时也刷新。进入后台后暂停定时同步。
- 列表模式每页加载 16 项，网格模式按屏幕大小分页。联网时直接从服务器打开所选内容，离线时使用本机副本。封面按需加载。
- 原生同步请求 `compact=true`，每个归档只取最新变更，保留删除记录。首批另取最近 16 项的索引，先保存本机缺少的正文，再按原顺序补齐图片和其他文件。只有完整归档写入后才推进同步游标。旧服务器不返回 `recent` 时沿用原同步顺序。
- 离线状态可继续使用文件列表、搜索、筛选、摘要、字幕、导图、封面和图文图片；音视频保持在线播放。
- 设置页提供立即同步、重建本地索引和清空离线资料。
- 主题支持跟随系统、浅色和深色；状态栏、导航栏与 Web UI 同步。
- Android 端保留 URL 提交、任务控制、归档阅读和媒体播放，联网时可用已有字幕补生成摘要、思维导图和详情。界面隐藏本地路径、目录浏览、上传和清空后重跑等操作。

## 离线资料库隔离

服务器地址和服务端 `workspace_id` 共同确定离线资料库。不同组合使用独立 SQLite 数据库、文件目录和同步 cursor。切换服务器或资料库会停止旧同步。切回已连接的组合会恢复该组合的离线资料。

同步先读取 `/api/sync/status`。索引、清单和文件请求携带 `X-MPP-Workspace-ID`（URI 编码）。服务器切库后会拒绝旧标识。旧服务器缺少该接口时，不会继续向未知资料库同步。离线启动只读取该服务器最近确认的资料库。

新布局位于 App 私有目录：`databases/offline_archives_<UUID>.db` 和 `files/offline_workspaces/<UUID>/`。`shared_prefs/offline_workspaces.xml` 保存服务器、资料库与 UUID 的对应关系。清空离线资料只清空当前组合。

升级前的 `databases/offline_archives.db`、`files/offline_archives/` 和 `files/offline_tmp/` 原样保留。旧缓存没有来源标识，不能安全地自动归入当前资料库，因此新版本不会显示它。连接原服务器后重新同步即可恢复阅读。若原服务器已不可用，恢复时需保留这三个旧路径并先核对来源；不要卸载 App 或清除 App 数据。

`node scripts/android-gradle.mjs testDebugUnitTest` 使用 Robolectric 运行真实 SQLite、文件目录和本机 HTTP 同步回归，覆盖切服、同服切库、切回恢复、迟到响应和旧缓存保留。它不代替真机网络与生命周期检查。

## Release 签名

Release 构建链从环境变量读取签名配置：

```powershell
$env:MPP_ANDROID_KEYSTORE = "C:\secure\mpp-release.jks"
$env:MPP_ANDROID_STORE_PASSWORD = "..."
$env:MPP_ANDROID_KEY_ALIAS = "mpp"
$env:MPP_ANDROID_KEY_PASSWORD = "..."
npm run android:apk
npm run android:aab
```

Keystore、密码和 APK/AAB 均保持在仓库外。Release 编译检查可独立运行；正式分发产物使用固定的长期签名密钥和上述环境变量构建。

## GitHub 分发与手机更新

建议使用 GitHub Releases 发布 APK，再用 [Obtainium](https://github.com/ImranR98/Obtainium) 在手机检查更新和接收新版本提醒。GitHub 保存安装包；Obtainium 从 Release 下载并调用 Android 安装流程。安装是否需要点确认取决于 Android 版本和安装权限。

`.github/workflows/release.yml` 为 Windows、macOS、服务端和 Android 构建发布产物。

- 在 Actions 的 Release packages 页面选择 Run workflow。各平台安装包、服务端包和 `SHA256SUMS.txt` 可从对应运行下载。
- 发布 `vX.Y.Z` Release 后，工作流构建该标签对应的代码，并将产物及校验清单上传至 Release。有 Android 签名密钥时，工作流验证 APK 签名并上传 `MPP-android.apk` 和 `MPP-android-X.Y.Z.apk`。

缺少 `MPP_ANDROID_KEYSTORE_BASE64` 时，工作流记录警告并跳过签名 APK。Windows、macOS 和服务端产物仍可上传。Android 单元测试由 `.github/workflows/ci.yml` 运行，无需正式签名密钥。

在仓库 Settings → Secrets and variables → Actions 配置以下 Secrets 后可生成签名 APK。

| Secret | 内容 |
| --- | --- |
| `MPP_ANDROID_KEYSTORE_BASE64` | 长期签名 keystore 文件的 Base64 |
| `MPP_ANDROID_STORE_PASSWORD` | keystore 密码 |
| `MPP_ANDROID_KEY_ALIAS` | 签名别名 |
| `MPP_ANDROID_KEY_PASSWORD` | 签名密钥密码 |

密钥应单独备份。不要将密钥或密码提交到仓库。不要在每次构建时生成新密钥。

正式发版时，在仓库根目录运行 `python3 scripts/bump_version.py X.Y.Z`。提交版本改动后创建 `vX.Y.Z` 标签并发布 Release。当前 Android `versionCode` 按 `major * 10000 + minor * 100 + patch` 生成，minor 和 patch 应小于 100，新的 versionCode 必须递增。包名保持 `com.mpp.remote`。覆盖安装需要相同签名。首次切换前核对已安装 APK 的签名，并备份需要保留的离线资料。

部署服务端包时，在解压后的目录运行 `uv sync`。配置 API Token 后运行 `./scripts/start-web.sh --server --no-browser`。服务端包包含 `web/dist`，启动服务无需安装 Node.js。

### 每日检查 APK 更新

1. 在 Obtainium 添加 `https://github.com/CMander02/MediaProcessPipeline`，将 APK 筛选设为 `^MPP-android\.apk$`。保持排除预发布版本。
2. 打开 **Settings → Updates**，将 **Background update interval** 设为 **24 小时**（**1440 分钟**）。允许 Obtainium 后台运行并发送更新通知。若只需要每日后台检查，关闭 **Check on start**。
3. 若允许自动下载并安装，将适用的网络和充电条件设为 **Check and update**，然后启用 **Enable background silent installs**。Android 在覆盖安装时验证 APK 签名。如果安装来源、Android 版本或权限需要用户确认，Obtainium 会通知用户处理更新。
4. 若需要下载后核对 Release 的 `SHA256SUMS.txt`，关闭静默安装。在更新通知中打开 Release，下载 APK 和 `SHA256SUMS.txt`，再核对 `MPP-android.apk` 的 SHA-256。Obtainium 的后台更新使用 Android 安装签名校验。

[Obtainium 后台更新说明](https://wiki.obtainium.imranr.dev/app_tracking/) · [Windows、macOS 与 Linux 每日下载配置](cli.md#每日下载更新)

云端内容同步不依赖 APK 更新。发布 APK 也不会更新云端服务：同步修复需将后端与 `web/dist` 一并部署到云端，安卓则安装包含新前端的 APK。
