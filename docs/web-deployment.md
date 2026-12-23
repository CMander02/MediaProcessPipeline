# MPP Web/PWA 启动与部署

MPP 使用同一份 React/Vite 前端服务本机 PC、服务器浏览器和手机 PWA。FastAPI 在 `18000` 端口同时提供网页、API 与 SSE。

## Docker Compose 部署

适用于用云端模型或桌面执行节点的小型 Linux 服务器。镜像包含网页、Python 3.11、从 `pyproject.toml` 安装的基础依赖、FFmpeg、Node.js 和 Defuddle，不打包本地配置、Cookie、模型和资料库。解析文章时直接调用镜像内的 Defuddle。浏览器自动化和本地 GPU 推理所需的浏览器、驱动及可选模型不包含在内。

使用已发布的镜像时，从同一稳定版的 Release 下载 `MPP-compose.yaml`，在新目录中将它命名为 `compose.yaml`。从源码构建时，在仓库根目录操作。用非 root 用户初始化，只在新目录执行一次。服务使用 `/state/config.json`，宿主机整个 `mpp-state/` 目录持久化，配置可以原子保存。API 令牌会自动生成，请在本机私下查看并保管。

```bash
umask 077
mkdir -p mpp-state/data
python3 - <<'PY'
import json, secrets
with open("mpp-state/config.json", "x") as f:
    json.dump(dict(api_token=secrets.token_urlsafe(32), data_root="/state/data",
                   max_download_concurrency=1, pipeline_overlap=False, ytdlp_auto_update=False,
                   pipeline_workflow=dict(separate=False, diarize=False)), f, indent=2)
PY
export MPP_UID=$(id -u) MPP_GID=$(id -g)
# 使用稳定版镜像。首次发布前，在源码目录改用 docker compose up -d --build --wait
docker compose pull
docker compose up -d --no-build --wait
curl -fsS http://localhost:18000/health
docker compose stats --no-stream
```

默认只将容器端口映射到宿主机回环地址。外部访问请用下文的 HTTPS 反向代理。UID 和 GID 默认 1000。若有不同，在部署环境持久设置 `MPP_UID` 和 `MPP_GID`。在网页设置中绑定云端转写和语言模型，或配置桌面执行节点并选择离线时等待。默认限制 1.5 核和 896 MiB，可用 `MPP_MEMORY` 修改上限。限制只约束运行容器，构建需要额外资源。建议在 CI 构建镜像，小内存服务器直接拉取已发布的版本。

### 镜像更新和回退

稳定版 Release 工作流通过启动检查后，发布 `ghcr.io/cmander02/mediaprocesspipeline:<版本号>` 和 `latest`（Linux amd64）。手动运行工作流只验证镜像。首次发布前可从源码构建。私有包需要先对 GHCR 登录并有读取权限。只拉镜像时，服务器上只需 `compose.yaml` 和持久目录。

```bash
# 先拉取镜像。等任务完成后停服，备份整个 mpp-state，再升级
docker compose pull
docker compose stop
tar -czf "mpp-state-$(date +%Y%m%d-%H%M%S).tgz" mpp-state
docker compose up -d --no-build --wait
docker compose exec mpp cat /sys/fs/cgroup/memory.peak
docker compose exec mpp cat /sys/fs/cgroup/memory.events
```

回退时将 `MPP_IMAGE` 设为上次运行的完整镜像地址和版本标签，重新拉取并启动。若数据库布局已改变，先停服务并使用对应备份。迁移旧服务器时保留原资料库内的绝对路径，或使用应用的导入功能。不要让两个实例同时写同一个 SQLite 资料库。切换入口前用临时副本检查归档数量、登录、字幕、封面、SSE 和代表性转写任务。记录运行峰值和 OOM 计数。

### YouTube 登录检测

在「设置 → YouTube」检测实际执行设备。已识别登录信息仍出现人机验证时，在能正常播放的电脑上手动完成验证并重新检测。服务器不会继承该电脑的验证状态。可在新建处理时选择已连接的电脑，或直接提交有权使用的字幕和媒体。网络不可达时先检查执行设备的连通性。不要把 Cookie 写进镜像、Compose 文件或构建日志。

## 环境准备

- Python 3.11～3.12
- `uv`
- Node.js 与 npm
- FFmpeg
- 按实际推理方式准备 CUDA、模型与 API 密钥

首次安装：

```bash
uv sync
cd web
npm ci
npm run build
cd ..
```

启动脚本会检查 `web/dist`。源码或构建配置更新后，脚本会自动执行生产构建。

## Windows 本机

双击根目录的 `start.bat`，或在 PowerShell 中运行：

```powershell
.\scripts\start-web.ps1
```

健康检查通过后，浏览器会打开 `http://localhost:18000`。关闭窗口或按 `Ctrl+C` 会停止后端及其子进程。

可用参数：

```powershell
.\scripts\start-web.ps1 -NoBrowser
.\scripts\start-web.ps1 -Host localhost -Port 18000
.\scripts\start-web.ps1 -Server
```

## Linux 本机与服务器

本机启动：

```bash
./scripts/start-web.sh
```

服务器启动：

```bash
./scripts/start-web.sh --server --no-browser
```

`--server` 监听 `0.0.0.0:18000`。服务器模式会检查 API Token；Token 为空时直接退出。可以先通过本机网页的「设置 → 高级 → 访问控制」配置，也可以在服务器上运行：

```bash
cd backend
uv run python -m app.cli config set api_token "替换为足够长的随机值"
```

通用参数：

```text
--server
--no-browser
--host ADDRESS
--port PORT
--health-timeout SECONDS
```

## systemd

仓库提供 [mpp-web.service](../deploy/systemd/mpp-web.service)。模板默认使用用户 `mpp` 和目录 `/opt/MediaProcessPipeline`，安装前按实际路径修改。

```bash
sudo cp deploy/systemd/mpp-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mpp-web
sudo systemctl status mpp-web
journalctl -u mpp-web -f
```

更新版本后在项目目录重新安装依赖并构建，再重启服务：

```bash
uv sync
cd web && npm ci && npm run build && cd ..
sudo systemctl restart mpp-web
```

## 轻量服务器使用云端识别

保持后端端口为 18000。先安装项目依赖、FFmpeg 和 FFprobe，再从项目根目录进入 `backend`。在目标服务器上预览其中一个预设。去掉 `--dry-run` 后应用。

```bash
cd backend
uv run python -m app.cli config preset groq-api --dry-run
uv run python -m app.cli config preset siliconflow-api --dry-run
```

**远程服务器处理 YouTube**。打开「设置 → 来源与账号 → YouTube」，点击「检测 YouTube 访问」。远程检测需要已配置服务器访问令牌。检测只读取服务器端配置的登录来源。浏览器在另一台电脑上时，可以在那台电脑运行 MPP 并同步文字归档，或直接把已有的 SRT、VTT 字幕拖进服务器的「新建处理」。这样无需复制登录信息或上传原视频。多设备执行时，请在实际执行下载的机器上检查登录状态。详见[字幕和模型设置](workflow-configuration.md)。

两个预设都启用标准语音识别。如仅在网页里切换服务商，先确认「音频流程」未选择 MOSS。优先复用可用的平台字幕，命中时仅保存文字。需要识别时按段上传音频。默认只生成字幕和摘要，关闭 UVR、说话人分离、声纹、人物修正、润色、图片分析、导图和详情。预设保留已有的摘要模型选择，需单独确认该模型可用。

1. 在「设置 → 处理流程 → 语音识别」选择服务和模型，填写服务商 API Key。这里的密钥和 MPP 服务器的访问 Token 用途不同。配置云端语音识别前，请确认音频可以送到对应服务商。
2. 在「模型服务商」配置文本模型。对于兼容 OpenAI 的 API，填服务商提供的基础地址和密钥，再获取或手动添加模型。若已使用支持的 OAuth CLI，在执行任务的设备上以运行 daemon 的同一系统账号登录，再点「检测 OAuth」。登录凭据由 CLI 管理。
3. 在「处理流程 → 各步骤的模型」给「全文总结」选择文本模型。如果服务器只做转写，在「默认流程」选择「仅字幕」。使用云端摘要时，字幕和相关文本上下文也会传给选定的文本服务商。停用或删除服务商前，请给使用它的步骤选择其他模型。
4. 从项目根目录执行 `./scripts/start-web.sh --server --no-browser`。按上文配置服务器访问 Token。更新代码后，重启服务并刷新页面。旧版客户端和服务器应一起更新。

| 服务 | 模型和默认分段 | 如何得到时间码 |
| --- | --- | --- |
| Groq | `whisper-large-v3-turbo` 或 `whisper-large-v3`，默认 300 秒 | 使用接口返回的段落时间，加上每段的起点 |
| 硅基流动 | `FunAudioLLM/SenseVoiceSmall` 或 `TeleAI/TeleSpeechASR`，默认 30 秒 | 有时间码时使用接口时间。只返回文字时采用上传片段的起止时间 |
| 自定义 | 在「模型服务商」中添加 ASR 模型，在「各步骤的模型」中绑定它 | 支持兼容 OpenAI 的 multipart 转写接口。默认读 JSON 的 `text`，也可读 `segments` |

Groq 免费层的公开额度为每小时 7,200 秒音频、每天 28,800 秒音频。免费层单次文件上限为 25 MB。账户限额和可用模型以 [Groq 限额页](https://console.groq.com/docs/rate-limits) 和 [语音转写文档](https://console.groq.com/docs/speech-to-text) 为准。

硅基流动的 30 秒是本项目默认分段长度。接口公开的文件限制为 1 小时、50 MB。可用模型和计费请核对 [硅基流动语音转写文档](https://docs.siliconflow.cn/docs/api/audio-transcriptions-post) 和账户控制台。

服务端逐段生成单声道 16 kHz WAV。遇到限流、部分服务端错误或连接失败，最多重试两次。等待时间过长或重试失败时，任务会显示失败段号。恢复同一任务时，如果输入文件、模型、语言、接口和分段没有变化，已完成的片段可以复用。不要选「全部重新处理」，它会从头开始。

## Linux 2c4g 受限预算服务器作为算力节点

2 核 4 GB 级别或与其他服务共享宿主机的 Linux 服务器（例如 `CPUQuota=200%`、`MemoryMax=3G`、`TasksMax=256`、无 Swap），除了承担多端协调与文本归档中心，也可以直接运行受限内存的本地 CPU 推理与云端 LLM 后处理。

当前版本在无 CUDA 的 Linux 服务器上启用本地推理前，需显式将本地阶段的运行设备设为 `cpu`，避免默认 `cuda` 配置报错：

```bash
cd backend
uv run python -m app.cli config set uvr_device cpu
uv run python -m app.cli config set uvr_mdx_segment_size 64
uv run python -m app.cli config set llama_asr_device cpu
uv run python -m app.cli config set llama_asr_concurrency 1
uv run python -m app.cli config set sherpa_device cpu
uv run python -m app.cli config set sherpa_num_threads 2
uv run python -m app.cli config set pyannote_device cpu
uv run python -m app.cli config set local_llm_device cpu
```

在 2 至 3 GiB 可用内存且无 Swap 的环境中运行时的资源控制要点：

- 优先开启平台字幕快路径，命中合规字幕时无需启动 UVR 和 ASR。
- 关闭任务重叠（`pipeline_overlap=false`），单下载 Worker 加单处理 Worker 串行执行。
- 本地 ASR 使用单并发 `llama_cpp` Qwen3-ASR 0.6B Q8（推理线程设为 2，转写结束后立即释放进程）或 `sherpa_onnx` INT8（`sherpa_num_threads=2`）。
- 日常默认关闭 `separate` 与 `diarize`；确需在服务器上运行 CPU UVR 时必须将 `uvr_mdx_segment_size` 设为 `64`（默认窗口 `256` 峰值接近 3 GiB 会触发 OOM）。
- 使用 OAuth CLI（如 Codex CLI）执行后处理时须限制单进程并发，避免子进程线程数触及 systemd `TasksMax` 上限。

## 优先使用桌面电脑处理任务

服务器设置 `remote_execution_enabled=true`，并将 `remote_worker_id`、`remote_worker_name` 设为优先执行电脑的 ID 和名称。桌面电脑设置 `remote_execution_worker_enabled=true`，使用已有的 `remote_server_url`、`remote_api_token` 和相同的 `remote_worker_id`。两端重启服务后生效。电脑主动连接服务器，无需开放电脑的入站端口。

新建的完整处理任务可转交执行，包括 URL 和资料库内的上传文件。电脑每 10 秒连接一次。空闲时领取一个任务，使用本机模型处理，再回传进度和归档。电脑忙碌时仍保持连接，后续任务继续等待。只完成下载的排队任务也可转交，电脑会重新下载 URL。服务器已开始转写或后处理的任务继续在服务器执行，保留已有进度。

电脑离线时，新任务等待 `remote_execution_wait_sec`（默认 120 秒），之后转由服务器本机队列执行（例如由上述 2c4g 级受限预算服务器直接兜底完成）。已领取的任务在断线后仍归原电脑所有，重连后继续，服务器不会重复执行。需要转移这类任务时，先暂停或取消旧任务，再重试。旧执行轮次不能提交结果。暂停、取消和删除操作会在电脑下次连接时生效。

桌面 MPP 服务必须保持运行。电脑关机、退出登录或停止服务后，电脑不能领取任务。现行代码仅支持单台优先电脑，且远程 Worker 回传时固定携带媒体；多算力节点注册、默认纯文本同步及桌面端自动拉取的改造方案见[多设备协同与计算架构](multi-device-architecture.md)。

## HTTPS 反向代理

远程 PWA 安装和会话 Cookie 推荐通过 HTTPS 域名访问。服务继续监听 `0.0.0.0:18000`，Caddy 或 Nginx 负责 TLS 与域名。

Caddy 示例：

```caddyfile
mpp.example.com {
    reverse_proxy localhost:18000
}
```

Nginx 示例：

```nginx
server {
    listen 443 ssl;
    server_name mpp.example.com;

    # Application limit: 10 GiB per file, plus room for multipart headers.
    client_max_body_size 10241m;
    client_body_timeout 300s;

    location / {
        proxy_pass http://localhost:18000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_send_timeout 300s;
        proxy_read_timeout 3600s;
    }
}
```

`proxy_buffering off` 让 SSE 任务进度及时到达浏览器。防火墙只需放行反向代理使用的 HTTP/HTTPS 端口；`18000` 可以限制在服务器或可信网络范围内。

Nginx 默认只接收 1 MiB 请求体。上例允许单文件 10 GiB，并为 multipart 请求头留出 1 MiB；实际文件上限仍由应用检查。`client_body_timeout` 和 `proxy_send_timeout` 限制相邻读写之间的等待时间，不是整个上传的总时长。`proxy_request_buffering off` 让上传直接流向后端，避免反代先将整份媒体暂存到磁盘。后端资料库仍需为上传文件预留空间；若上层代理启用了请求缓存，也需检查其上传上限与临时目录容量。

保存配置后执行 `sudo nginx -t`，通过后重新加载 Nginx。用大于 1 MiB 的文件检查上传；若收到 413，请检查所有代理层的请求体上限，再检查应用的 10 GiB 文件限制。

## 三端入口

- PC：浏览器访问 `http://localhost:18000`。
- 服务器：桌面浏览器通过 HTTPS 域名访问同一实例。
- 手机：通过 HTTPS 域名打开并使用浏览器的“添加到主屏幕”。

三端共享 `web/` 中的 UI、路由、任务状态和视觉规范。服务器目录能力由 `/api/capabilities` 控制，远程默认仅开放浏览器上传、URL 提交和受控归档访问。
