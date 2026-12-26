// --- Groups ---

export type GroupId = "general" | "pipeline" | "providers" | "sources" | "storage" | "devices" | "advanced" | "system"

export interface SectionDef {
  id: string
  title: string
  /** What is inside, for the settings search */
  keywords?: string
  /** Editable on phones and in the Android app; there the rest is shown read-only */
  mobile?: boolean
}

interface GroupDef {
  id: GroupId
  label: string
  description: string
  sections: SectionDef[]
}

// Grouped by the decision being made; 处理流程 follows the order a task goes through.
export const GROUPS: GroupDef[] = [
  {
    id: "general",
    label: "常规",
    description: "外观、启动和日常使用偏好。",
    sections: [
      { id: "appearance", title: "外观", mobile: true, keywords: "主题 深色 浅色 跟随系统 暗色 外观" },
      { id: "startup", title: "启动页面", mobile: true, keywords: "启动页面 文件列表 上次打开的归档" },
      { id: "playback", title: "播放", mobile: true, keywords: "循环播放 视频 音频" },
      { id: "intake", title: "新建处理", mobile: true, keywords: "剪贴板 链接 粘贴 拖入 Ctrl+N 完成或失败时通知 系统通知 提醒" },
    ],
  },
  {
    id: "pipeline",
    label: "处理流程",
    description: "选择新任务默认执行的步骤，并配置各步骤的模型。提交任务时可以临时调整。",
    sections: [
      { id: "workflow", title: "默认流程", mobile: true, keywords: "默认流程 字幕来源 平台字幕 优先 只保存文字 强制语音识别 步骤 勾选 跳过 人声分离 ASR 润色 摘要 导图 仅字幕 视觉模型 看画面 估计人数 区分说话人 抽帧 主旨 术语 简介 网页 参考链接" },
      { id: "audio-flow", title: "音频流程", keywords: "默认处理方式 标准语音识别 MOSS 一体化识别 说话人分离 SPEAKER" },
      { id: "uvr", title: "人声分离", keywords: "人声分离 UVR 背景音乐 默认模型 模型目录 运行设备 分段 检查本机 UVR" },
      { id: "asr", title: "语音识别", keywords: "语音识别 ASR 服务 API Key 密钥 Groq Whisper TeleAI TeleSpeechASR llama.cpp Qwen3-ASR sherpa-onnx SiliconFlow 时间戳 VAD 强制对齐 ForcedAligner pyannote 说话人模型 分段并发 GGUF mmproj Whisper SenseVoice Paraformer CUDA GPU CPU MPS Metal 硅基流动" },
      { id: "models", title: "各步骤的模型", keywords: "模型用途 Claude GPT Gemini Antigravity 字幕润色 断句 字幕分析 全文总结 思维导图 图文理解 知识库向量 润色并发数 绑定" },
      { id: "local-llm", title: "本地大模型", keywords: "本地大模型 LLM 推理引擎 GGUF Transformers Hugging Face 运行设备 CPU GPU CUDA MPS Metal 上下文 数据类型 显存" },
      { id: "inference", title: "推理模式", keywords: "推理模式 半重叠推理 显存 detail.md 视频详情" },
      { id: "knowledge", title: "知识库索引", mobile: true, keywords: "知识库 Embedding 向量 自动索引 API 地址 API Base API Key 模型 向量维度" },
    ],
  },
  {
    id: "providers",
    label: "模型服务商",
    description: "API 和 OAuth 服务商，以及它们提供的模型。",
    sections: [{ id: "providers", title: "模型服务商", keywords: "模型服务商 服务商 Provider API Key API 地址 API Base 接口模式 DeepSeek Groq SiliconFlow OpenAI Anthropic Claude GPT Gemini OAuth Codex Kimi Qoder QoderCN Antigravity 硅基流动 密钥 获取模型 同步模型 更新模型列表 推理强度 Low Sol Luna Terra 添加模型" }],
  },
  {
    id: "sources",
    label: "来源与账号",
    description: "各平台的登录状态、下载和字幕设置。",
    sections: [
      { id: "bilibili", title: "哔哩哔哩", keywords: "哔哩哔哩 B站 扫码登录 Cookie 首选清晰度 平台字幕 字幕引擎 WBI 语言优先级 防串字幕 覆盖率 旧接口" },
      { id: "youtube", title: "YouTube", keywords: "YouTube 字幕 中文 翻译 自动翻译 cookies.txt 浏览器 cookies 代理" },
      { id: "twitter", title: "X", keywords: "X Twitter 推特 登录 长文" },
      { id: "xiaoyuzhou", title: "小宇宙", keywords: "小宇宙 播客 单集 m4a" },
      { id: "lexfridman", title: "Lex Fridman", keywords: "lexfridman.com podcast transcript 播客 单集 逐字稿" },
      { id: "xiaohongshu", title: "小红书", keywords: "小红书 图文笔记 图片获取顺序 登录 浏览器采集" },
      { id: "zhihu", title: "知乎", keywords: "知乎 想法 回答 浏览器兜底 后台最小化" },
    ],
  },
  {
    id: "storage",
    label: "存储与网络",
    description: "资料库放在哪里、媒体保留多少、走什么网络，以及同时下载几个。",
    sections: [
      { id: "library", title: "资料库位置", keywords: "资料库位置 数据根目录 路径 媒体保留 清理" },
      { id: "network", title: "网络", keywords: "网络 代理 proxy 系统代理 无代理 自定义 SOCKS" },
      { id: "queue", title: "队列", keywords: "队列 并行下载数 VLM 并发 VLM 超时" },
    ],
  },
  {
    id: "devices",
    label: "多设备与同步",
    description: "连接远程服务器、同步文本归档并选择任务执行节点。",
    sections: [{ id: "multi-device", title: "多设备与同步", mobile: true, keywords: "远程服务器 Token 密钥 节点 ID 名称 同步 上传 下载 算力 在线 离线 默认优先 执行设备 拉取 推送 虚拟文件夹 分类 归属 固定封面 合集关联" }],
  },
  {
    id: "advanced",
    label: "高级",
    description: "yt-dlp、网页抓取、远程访问和日志。",
    sections: [
      { id: "ytdlp", title: "yt-dlp", keywords: "yt-dlp 自动更新 重启后端 版本" },
      { id: "scraping", title: "网页抓取", keywords: "网页抓取 Defuddle Playwright Jina Reader 超时 绕过缓存 API Key" },
      { id: "access", title: "访问控制", keywords: "访问控制 API Token 令牌 密码 密钥 远程文件系统" },
      { id: "logs", title: "日志", mobile: true, keywords: "日志 错误 后端" },
    ],
  },
  {
    id: "system",
    label: "关于与系统",
    description: "查看软件版本、检查更新并下载更新包。",
    sections: [{ id: "software-updates", title: "软件更新", mobile: true, keywords: "软件版本 版本 更新 检查更新 下载 校验 GitHub Release 更新日志" }],
  },
]

export function isGroupId(value: string | undefined): value is GroupId {
  return GROUPS.some((group) => group.id === value)
}
