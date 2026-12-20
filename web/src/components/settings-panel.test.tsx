/** @vitest-environment jsdom */

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { afterEach, describe, expect, it, vi } from "vitest"

import { SettingsPanel } from "./settings-panel"
import { buildProviderModelOptions } from "./settings/models/registry-utils"
import { api, type Settings } from "@/lib/api"
import { navigate } from "@/lib/router"

const access = vi.hoisted(() => ({
  online: true,
  authExpired: false,
  refresh: vi.fn(),
  capabilities: undefined as { compute_capabilities: { torch_checked: boolean } } | undefined,
}))
vi.mock("@/hooks/use-app-access-context", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/hooks/use-app-access-context")>(),
  useAppAccess: () => access,
}))

const { mockSettings } = vi.hoisted((): { mockSettings: Settings } => ({
  mockSettings: {
    llm_provider: "deepseek",
    asr_provider: "sherpa_onnx",
    audio_processing_flow: "asr",
    sherpa_model_id: "qwen3-asr-0.6b-int8",
    sherpa_model_root: "",
    sherpa_device: "auto",
    sherpa_num_threads: 4,
    sherpa_chunk_strategy: "vad",
    sherpa_max_chunk_sec: 30,
    sherpa_vad_model_path: "",
    sherpa_debug: false,
    asr_timestamp_mode: "auto",
    qwen3_aligner_model_path: "",
    llama_cpp_binary_path: "",
    local_llm_model_path: "",
    local_llm_engine: "transformers",
    local_llm_name: "Local LLM",
    local_llm_mmproj_path: "",
    local_llm_thinking: false,
    local_llm_timeout_sec: 300,
    local_llm_keepalive_sec: 600,
    local_llm_concurrency: 1,
    llm_polish_concurrency: 4,
    local_llm_n_gpu_layers: -1,
    local_llm_n_ctx: 16384,
    local_llm_n_batch: 512,
    polish_provider: "local",
    data_root: "D:/Video/MediaProcessPipeline",
    api_token: "",
    ytdlp_auto_update: false,
    max_download_concurrency: 2,
    pipeline_overlap: true,
    generate_video_detail: true,
    custom_llm_profiles: [],
    custom_active_profile_id: "default",
    deepseek_api_base: "https://api.deepseek.com",
    deepseek_api_key: "",
    deepseek_analyze_model: "deepseek-v4-flash",
    deepseek_analyze_thinking: "disabled",
    deepseek_analyze_effort: "",
    deepseek_polish_model: "deepseek-v4-flash",
    deepseek_polish_thinking: "disabled",
    deepseek_polish_effort: "",
    deepseek_summary_model: "deepseek-v4-pro",
    deepseek_summary_thinking: "enabled",
    deepseek_summary_effort: "max",
    deepseek_mindmap_model: "deepseek-v4-flash",
    deepseek_mindmap_thinking: "disabled",
    deepseek_mindmap_effort: "",
    vlm_api_base: "",
    vlm_api_key: "",
    vlm_model: "qwen2.5-vl-7b-instruct",
    vlm_max_tokens: 1024,
    vlm_concurrency: 1,
    vlm_timeout_sec: 180,
    kb_embedding_model: "qwen3-embedding-0.6b",
    jina_reader_enabled: true,
    jina_reader_api_base: "https://r.jina.ai",
    jina_reader_api_key: "",
    jina_reader_bypass_cache: false,
    web_scrape_timeout_sec: 30,
    siliconflow_api_base: "https://api.siliconflow.cn/v1",
    siliconflow_api_key: "",
    siliconflow_asr_model: "FunAudioLLM/SenseVoiceSmall",
    service_models: [
      {
        id: "siliconflow-asr:baai-bge-m3",
        connection_id: "siliconflow-asr",
        model_id: "BAAI/bge-m3",
        display_name: "BAAI/bge-m3",
        model_type: "embedding",
        capabilities: ["embedding"],
        endpoint_path: "/embeddings",
        enabled: true,
      },
      {
        id: "siliconflow-asr:baai-bge-reranker-v2-m3",
        connection_id: "siliconflow-asr",
        model_id: "BAAI/bge-reranker-v2-m3",
        display_name: "BAAI/bge-reranker-v2-m3",
        model_type: "rerank",
        capabilities: ["rerank"],
        endpoint_path: "/rerank",
        enabled: true,
      },
      {
        id: "siliconflow-asr:pro-deepseek-ai-deepseek-v3.2",
        connection_id: "siliconflow-asr",
        model_id: "Pro/deepseek-ai/DeepSeek-V3.2",
        display_name: "Pro/deepseek-ai/DeepSeek-V3.2",
        model_type: "vlm",
        capabilities: ["chat", "vision"],
        endpoint_path: "/chat/completions",
        enabled: true,
      },
    ],
    runtime_model_bindings: {
      embedding: {
        provider_id: "custom-embedding-default",
        model_id: "qwen3-embedding-0.6b",
        capability: "embedding",
      },
    },
    local_llm_device: "cuda",
    local_llm_dtype: "bfloat16",
    local_llm_max_new_tokens: 4096,
    uvr_model_dir: "",
    uvr_model: "UVR-MDX-NET-Inst_HQ_3",
    uvr_mdx_inst_hq3_path: "",
    uvr_hp_uvr_path: "",
    uvr_denoise_lite_path: "",
    uvr_kim_vocal_2_path: "",
    uvr_deecho_dereverb_path: "",
    uvr_htdemucs_path: "",
    uvr_chunk_duration_sec: 300,
    uvr_device: "cuda",
    moss_cpp_binary_path: "",
    moss_cpp_model_path: "",
    moss_cpp_device: "auto",
    moss_cpp_threads: 8,
    moss_cpp_max_new_tokens: 8192,
    moss_cpp_chunk_duration_sec: 1200,
    moss_cpp_chunk_overlap_sec: 60,
    moss_cpp_timeout_sec: 3600,
  },
}))

vi.mock("@/lib/api", () => ({
  getApiClientConfig: () => ({ baseUrl: "" }),
  getApiToken: vi.fn(() => ""),
  persistApiToken: vi.fn(),
  api: {
    health: vi.fn().mockResolvedValue({ status: "ok", version: "0.9.0" }),
    execution: { nodes: vi.fn().mockResolvedValue({ enabled: false, preferred_worker_id: "", offline_policy: "fallback_server", nodes: [] }) },
    sync: { pull: vi.fn().mockResolvedValue({ enabled: true, upserted: 0, deleted: 0, skipped: 0 }) },
    settings: {
      get: vi.fn().mockResolvedValue(mockSettings),
      patch: vi.fn().mockImplementation(async (updates: Record<string, unknown>) => ({
        ...mockSettings,
        ...updates,
      })),
      detectLocalUvr: vi.fn().mockResolvedValue({ found: false, path: "", models: [] }),
      localAsrModels: vi.fn().mockResolvedValue({
        model_root: "C:/Models/sherpa-onnx",
        selected_model_id: "qwen3-asr-0.6b-int8",
        runtime: null,
        models: [
          { id: "qwen3-asr-0.6b-int8", display_name: "Qwen3-ASR 0.6B INT8", family: "qwen3_asr", directory: "C:/Models/sherpa-onnx/qwen3-0.6b", installed: true, verified: true, compatible: true },
          { id: "qwen3-asr-1.7b-onnx", display_name: "Qwen3-ASR 1.7B INT8", family: "qwen3_asr", directory: "C:/Models/sherpa-onnx/qwen3", installed: true, verified: true, compatible: true },
          { id: "sensevoice-small-int8", display_name: "SenseVoice Small INT8", family: "sense_voice", directory: "C:/Models/sherpa-onnx/sensevoice", installed: true, verified: true, compatible: true },
          { id: "paraformer-zh-int8", display_name: "Paraformer Chinese INT8", family: "paraformer", directory: "C:/Models/sherpa-onnx/paraformer", installed: true, verified: true, compatible: true },
          { id: "whisper-small-multi-int8", display_name: "Whisper Small Multilingual INT8", family: "whisper", directory: "C:/Models/sherpa-onnx/whisper", installed: true, verified: true, compatible: true },
        ],
      }),
      fetchSiliconFlowModels: vi.fn().mockResolvedValue({
        models: [
          { id: "Qwen/Qwen3.5-8B", display_name: "Qwen/Qwen3.5-8B", model_type: "llm" },
        ],
      }),
      fetchProviderModels: vi.fn().mockResolvedValue({
        provider_id: "siliconflow",
        source: "remote",
        models: [
          {
            id: "siliconflow:Qwen/Qwen3.5-8B",
            model_id: "Qwen/Qwen3.5-8B",
            display_name: "Qwen/Qwen3.5-8B",
            model_type: "llm",
            capabilities: ["llm", "chat"],
            endpoint_path: "/chat/completions",
            enabled: true,
            default_params: {},
          },
          {
            id: "siliconflow:BAAI/bge-m3",
            model_id: "BAAI/bge-m3",
            display_name: "BAAI/bge-m3",
            model_type: "embedding",
            capabilities: ["embedding"],
            endpoint_path: "/embeddings",
            enabled: true,
            default_params: {},
          },
        ],
        configured_models: [
          {
            id: "siliconflow:BAAI/bge-m3",
            model_id: "BAAI/bge-m3",
            display_name: "BAAI/bge-m3",
            model_type: "embedding",
            capabilities: ["embedding"],
            endpoint_path: "/embeddings",
            enabled: true,
            default_params: {},
          },
        ],
        allowed_models: [
          {
            id: "siliconflow:BAAI/bge-m3",
            model_id: "BAAI/bge-m3",
            display_name: "BAAI/bge-m3",
            model_type: "embedding",
            capabilities: ["embedding"],
            endpoint_path: "/embeddings",
            enabled: true,
            default_params: {},
          },
        ],
        error: null,
      }),
      syncProviderModels: vi.fn().mockResolvedValue({
        provider: {
          id: "siliconflow",
          name: "SiliconFlow",
          provider_type: "siliconflow",
          enabled: true,
          api_base: "https://api.siliconflow.cn/v1",
          api_key: "",
          models: [
            {
              id: "siliconflow:Qwen/Qwen3.5-8B",
              model_id: "Qwen/Qwen3.5-8B",
              display_name: "Qwen/Qwen3.5-8B",
              model_type: "llm",
              capabilities: ["llm", "chat"],
              endpoint_path: "/chat/completions",
              enabled: true,
              default_params: {},
            },
          ],
        },
        models: [
          {
            id: "siliconflow:Qwen/Qwen3.5-8B",
            model_id: "Qwen/Qwen3.5-8B",
            display_name: "Qwen/Qwen3.5-8B",
            model_type: "llm",
            capabilities: ["llm", "chat"],
            endpoint_path: "/chat/completions",
            enabled: true,
            default_params: {},
          },
        ],
      }),
      inferProviderModelMetadata: vi.fn().mockImplementation(async ({ model_id }: { model_id: string }) => ({
        id: `siliconflow:${model_id}`,
        model_id,
        display_name: model_id,
        model_type: "llm",
        capabilities: ["llm", "chat"],
        endpoint_path: "/chat/completions",
        enabled: true,
        default_params: {},
      })),
      queryProviderBalance: vi.fn().mockResolvedValue({ provider_id: "siliconflow", balance: {} }),
      providerOAuthStatus: vi.fn().mockResolvedValue({
        provider_type: "codex_oauth",
        installed: true,
        authenticated: true,
        executable: "C:/Users/test/AppData/Roaming/npm/codex.exe",
        current_model: "gpt-5.6-sol",
        models: ["gpt-5.6-sol"],
        message: "已连接 Codex OAuth 会话。",
      }),
      ytdlpStatus: vi.fn().mockResolvedValue({
        installed: "2026.03.17",
        latest: "2026.07.09",
        age_days: 0,
        is_stale: true,
        auto_update: false,
      }),
      upgradeYtdlp: vi.fn().mockResolvedValue({
        ok: true,
        old: "2026.03.17",
        new: "2026.07.09",
        output: "",
        restart_scheduled: true,
        restart_after_tasks: 2,
      }),
    },
    bilibili: {
      status: vi.fn().mockResolvedValue({ logged_in: false, message: "未登录" }),
    },
    archives: {
      page: vi.fn().mockResolvedValue({ archives: [], total: 652 }),
    },
    filesystem: {
      drives: vi.fn().mockResolvedValue({ success: true, drives: [] }),
      browse: vi.fn().mockResolvedValue({ success: true, path: "", items: [] }),
    },
    xiaohongshu: {
      status: vi.fn().mockResolvedValue({
        configured_cookie: false,
        storage_state_path: "",
        storage_state_exists: false,
        cookie_count: 0,
        login_cookie: false,
      }),
      login: vi.fn().mockResolvedValue({
        configured_cookie: false,
        storage_state_path: "",
        storage_state_exists: false,
        cookie_count: 0,
        login_cookie: false,
      }),
    },
    twitter: {
      status: vi.fn().mockResolvedValue({
        storage_state_path: "",
        storage_state_exists: false,
        cookie_count: 0,
        logged_in: false,
      }),
      login: vi.fn().mockResolvedValue({
        storage_state_path: "",
        storage_state_exists: true,
        cookie_count: 2,
        logged_in: true,
      }),
    },
    platforms: {
      list: vi.fn().mockResolvedValue({
        platforms: [
          {
            id: "bilibili",
            preferred_quality: 64,
            prefer_subtitle: true,
            subtitle_engine: "native_wbi",
            subtitle_languages: "zh,en",
            subtitle_strict_validation: true,
            subtitle_min_coverage: 0.6,
            subtitle_allow_legacy_fallback: false,
          },
          {
            id: "xiaohongshu",
            preferred_quality: null,
            prefer_subtitle: false,
            image_strategy_order: ["raw_url", "cdn_fallback", "browser_request", "browser_interactive"],
            fail_on_missing_images: true,
          },
        ],
      }),
      update: vi.fn().mockResolvedValue({ ok: true }),
    },
  },
}))

vi.stubGlobal("ResizeObserver", class {
  observe() {}
  unobserve() {}
  disconnect() {}
})

afterEach(() => {
  cleanup()
  access.capabilities = undefined
  access.refresh.mockClear()
})

describe("SettingsPanel", () => {
  it("deduplicates OAuth aliases and hides generic defaults when concrete models exist", () => {
    const settings = {
      providers: [
        {
          id: "codex-oauth",
          name: "Codex OAuth",
          provider_type: "codex_oauth",
          models: [
            {
              id: "codex-oauth:default",
              model_id: "default",
              display_name: "GPT-5.6 Luna (Max)",
              model_type: "llm",
              cli_model_name: "gpt-5.6-luna",
            },
            {
              id: "codex-oauth:gpt-5.6-luna",
              model_id: "gpt-5.6-luna",
              display_name: "GPT-5.6 Luna (Max)",
              model_type: "llm",
            },
          ],
        },
        {
          id: "kimi-oauth",
          name: "Kimi Code OAuth",
          provider_type: "kimi_oauth",
          models: [
            {
              id: "kimi-oauth:default",
              model_id: "default",
              display_name: "CLI 当前默认模型",
              model_type: "llm",
            },
            {
              id: "kimi-oauth:kimi-code/k3",
              model_id: "kimi-code/k3",
              display_name: "K3",
              model_type: "llm",
            },
          ],
        },
      ],
    } as unknown as Settings
    const options = buildProviderModelOptions(settings, "llm")
    const visionOptions = buildProviderModelOptions(settings, "vision")

    expect(options.filter((option) => option.label === "GPT-5.6 Luna (Max) · Codex OAuth"))
      .toEqual([{ value: "codex-oauth:default", label: "GPT-5.6 Luna (Max) · Codex OAuth" }])
    expect(options.some((option) => option.label === "CLI 当前默认模型 · Kimi Code OAuth")).toBe(false)
    expect(options.some((option) => option.label === "K3 · Kimi Code OAuth")).toBe(true)
    expect(visionOptions.filter((option) => option.label === "GPT-5.6 Luna (Max) · Codex OAuth"))
      .toEqual([{ value: "codex-oauth:default", label: "GPT-5.6 Luna (Max) · Codex OAuth" }])
    expect(visionOptions.some((option) => option.label === "K3 · Kimi Code OAuth")).toBe(true)
  })

  it("groups settings by the decision being made", async () => {
    render(<SettingsPanel />)

    const nav = await screen.findByRole("navigation", { name: "设置分组" })
    const labels = within(nav).getAllByRole("button").map((button) => button.textContent?.trim())

    expect(labels).toEqual(["常规", "处理流程", "模型服务商", "来源与账号", "存储与网络", "多设备与同步", "高级", "关于与系统"])
    expect(screen.getByRole("heading", { name: "常规" })).toBeInTheDocument()
    expect(screen.getByText("循环播放")).toBeInTheDocument()
  })

  it("refreshes pending device support once on entering the pipeline group", async () => {
    access.capabilities = { compute_capabilities: { torch_checked: false } }
    render(<SettingsPanel />)
    const nav = await screen.findByRole("navigation", { name: "设置分组" })
    expect(access.refresh).not.toHaveBeenCalled()
    fireEvent.click(within(nav).getByRole("button", { name: "处理流程" }))
    await waitFor(() => expect(access.refresh).toHaveBeenCalledTimes(1))
    access.capabilities.compute_capabilities.torch_checked = true
    fireEvent.click(within(nav).getByRole("button", { name: "常规" }))
    fireEvent.click(within(nav).getByRole("button", { name: "处理流程" }))
    expect(access.refresh).toHaveBeenCalledTimes(1)
    navigate("#/settings", { replace: true })
  })

  it("opens multi-device settings from the settings group", async () => {
    render(<SettingsPanel />)
    const nav = await screen.findByRole("navigation", { name: "设置分组" })
    fireEvent.click(within(nav).getByRole("button", { name: "多设备与同步" }))
    expect(await screen.findByRole("textbox", { name: "本机节点 ID" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "立即拉取同步" })).toBeInTheDocument()
    navigate("#/settings", { replace: true })
  })

  it("opens software updates from the system group", async () => {
    render(<SettingsPanel />)
    const nav = await screen.findByRole("navigation", { name: "设置分组" })
    fireEvent.click(within(nav).getByRole("button", { name: "关于与系统" }))
    expect(await screen.findByText("当前后端版本：0.9.0")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "检查更新" })).toBeEnabled()
    navigate("#/settings", { replace: true })
  })

  it("keeps yt-dlp, web scraping and access control under 高级", async () => {
    render(<SettingsPanel />)

    fireEvent.click(await screen.findByRole("button", { name: "高级" }))

    expect(await screen.findByRole("region", { name: "yt-dlp" })).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "更新到最新" }))
    expect(await screen.findByText(/还有任务在处理，后端会在它们结束后自动重启/)).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "网页抓取" })).toBeInTheDocument()
    expect(screen.getByText("启用 Defuddle")).toBeInTheDocument()
    expect(screen.getByText("启用 Playwright")).toBeInTheDocument()
    expect(screen.getByText("启用 Jina Reader")).toBeInTheDocument()
    expect(screen.getByDisplayValue("https://r.jina.ai")).toBeInTheDocument()
    expect(screen.getByDisplayValue("30")).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "访问控制" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "打开日志" })).toBeInTheDocument()
  })

  it("puts every platform under 来源与账号", async () => {
    render(<SettingsPanel />)

    fireEvent.click(await screen.findByRole("button", { name: /来源与账号/ }))

    expect(await screen.findByRole("region", { name: "哔哩哔哩" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "扫码登录" })).toBeInTheDocument()
    expect(screen.getByText(/扫码后自动保存登录凭据/)).toBeInTheDocument()
    for (const source of ["YouTube", "X", "小宇宙", "小红书", "知乎"]) {
      expect(screen.getByRole("region", { name: source })).toBeInTheDocument()
    }
    expect(within(screen.getByRole("region", { name: "YouTube" })).getByRole("combobox", { name: "代理模式" }))
      .toHaveTextContent("跟随全局（系统代理）")

    // The overview on top reads the same statuses the cards below show.
    const overview = screen.getByRole("list", { name: "来源状态" })
    expect(within(overview).getByRole("button", { name: /^哔哩哔哩/ })).toHaveTextContent("未登录")
    expect(await within(overview).findByRole("button", { name: "X未登录 · 长文需要" })).toBeInTheDocument()
    expect(await within(overview).findByRole("button", { name: "小红书未登录 · 可选" })).toBeInTheDocument()
    expect(within(overview).getByRole("button", { name: "知乎无需登录" })).toBeInTheDocument()
  })

  it("finds settings across groups and opens the one picked", async () => {
    render(<SettingsPanel />)

    const search = (await screen.findAllByRole("searchbox", { name: "搜索设置" }))[0]
    fireEvent.change(search, { target: { value: "代理" } })

    const results = screen.getAllByRole("listitem").map((item) => item.textContent)
    expect(results).toEqual(expect.arrayContaining(["网络存储与网络", "YouTube来源与账号"]))
    expect(screen.queryByRole("region", { name: "外观" })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /^网络/ }))

    expect(await screen.findByRole("heading", { name: "存储与网络" })).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "网络" })).toBeInTheDocument()
    expect(search).toHaveValue("")
  })

  it("shows a failed save right under the field", async () => {
    vi.mocked(api.settings.patch).mockRejectedValueOnce(new Error("超时必须是正整数"))
    render(<SettingsPanel />)
    fireEvent.click(await screen.findByRole("button", { name: "存储与网络" }))

    const timeout = await screen.findByRole("textbox", { name: "VLM 超时" })
    fireEvent.change(timeout, { target: { value: "-5" } })
    fireEvent.blur(timeout)

    expect(await screen.findByText("没保存上：超时必须是正整数")).toBeInTheDocument()
    expect(timeout).toHaveValue("-5")
  })

  it("keeps library location, network and queue under 存储与网络", async () => {
    render(<SettingsPanel />)

    fireEvent.click(await screen.findByRole("button", { name: "存储与网络" }))

    expect(await screen.findByRole("region", { name: "资料库位置" })).toBeInTheDocument()
    expect(screen.getByText("D:/Video/MediaProcessPipeline")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "更改…" })).toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "代理模式" })).toHaveTextContent("系统代理")
    expect(screen.getByText(/YouTube 默认也用这里的代理/)).toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "并行下载数" })).toHaveTextContent("2")
  })

  it("saves the caption download policy and ASR override together", async () => {
    render(<SettingsPanel />)
    fireEvent.click(await screen.findByRole("button", { name: "处理流程" }))
    const mode = await screen.findByRole("combobox", { name: "字幕来源" })
    expect(mode).toHaveValue("auto")
    fireEvent.change(mode, { target: { value: "text" } })
    await waitFor(() => expect(mode).toHaveValue("text"))
    expect(api.settings.patch).toHaveBeenCalledWith({ force_asr: false, subtitle_text_only: true })
    fireEvent.change(mode, { target: { value: "asr" } })
    await waitFor(() => expect(mode).toHaveValue("asr"))
    expect(api.settings.patch).toHaveBeenCalledWith({ force_asr: true, subtitle_text_only: false })
  })

  it("shows the pipeline in order with each step's model, and providers as list and detail", async () => {
    render(<SettingsPanel />)

    fireEvent.click(await screen.findByRole("button", { name: "处理流程" }))

    const sectionLinks = await screen.findByRole("navigation", { name: "处理流程的分区" })
    expect(within(sectionLinks).getAllByRole("button").map((button) => button.textContent)).toEqual([
      "默认流程",
      "音频流程",
      "人声分离",
      "语音识别",
      "各步骤的模型",
      "本地大模型",
      "推理模式",
      "知识库索引",
    ])
    expect(screen.getByRole("heading", { name: "各步骤的模型" })).toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "字幕润色" })).toBeInTheDocument()
    expect(screen.queryByRole("combobox", { name: "字幕二次润色" })).not.toBeInTheDocument()
    expect(screen.getByText("ASR")).toBeInTheDocument()
    expect(screen.getAllByRole("combobox").length).toBeGreaterThanOrEqual(8)
    expect(screen.queryByText(/当前：/)).not.toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "知识库向量" }))
      .toHaveTextContent("已选模型不可用，请重新选择")

    expect(screen.getByRole("heading", { name: "音频流程" })).toBeInTheDocument()
    const processing = screen.getByLabelText("默认处理方式")
    expect(processing).toHaveTextContent("标准语音识别")
    Element.prototype.scrollIntoView ??= () => {}
    fireEvent.keyDown(processing, { key: "ArrowDown" })
    expect(screen.getByRole("option", { name: "标准语音识别" })).toBeInTheDocument()
    expect(screen.getByRole("option", { name: "MOSS 一体化识别" })).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole("option", { name: "标准语音识别" }), { key: "Escape" })
    expect(screen.getByRole("switch", { name: "启用说话人分离" })).toBeChecked()
    expect(screen.queryByText("Local LLM Server")).not.toBeInTheDocument()

    expect(screen.getByRole("heading", { name: "人声分离" })).toBeInTheDocument()
    expect(within(screen.getByRole("region", { name: "人声分离" })).getByLabelText("默认模型"))
      .toHaveTextContent("UVR-MDX-NET-Inst_HQ_3")
    expect(screen.getByRole("button", { name: "检查本机 UVR" })).toBeInTheDocument()

    expect(screen.getByRole("heading", { name: "语音识别" })).toBeInTheDocument()
    expect(screen.getByLabelText("ASR 服务")).toHaveTextContent("Sherpa ONNX（本地）")
    expect(await screen.findByText("本地模型 5/5 可用")).toBeInTheDocument()
    expect(screen.getByLabelText("时间戳模式")).toHaveTextContent("自动")

    expect(screen.getByRole("heading", { name: "本地大模型" })).toBeInTheDocument()
    expect(screen.getByLabelText("推理引擎")).toHaveTextContent("Transformers · Hugging Face")
    const knowledge = within(screen.getByRole("region", { name: "知识库索引" }))
    expect(knowledge.getByText("独立嵌入 API 覆盖配置")).toBeInTheDocument()
    fireEvent.click(knowledge.getByText("独立嵌入 API 覆盖配置"))
    expect(knowledge.getByRole("textbox", { name: "API 地址" })).toBeEnabled()
    expect(knowledge.getByRole("textbox", { name: "向量维度" })).toHaveValue("1024")

    fireEvent.click(await screen.findByRole("button", { name: "模型服务商" }))

    const providerSearch = await screen.findByPlaceholderText("筛选服务商…")
    const providerList = providerSearch.closest("aside")
    expect(providerList).not.toBeNull()
    expect(within(providerList as HTMLElement).getByRole("button", { name: /DeepSeek/ })).toHaveTextContent("未填密钥")
    const siliconFlowButton = within(providerList as HTMLElement).getByRole("button", { name: /SiliconFlow/ })
    expect(siliconFlowButton).toBeInTheDocument()
    const codexOAuthButton = within(providerList as HTMLElement).getByRole("button", { name: /Codex OAuth/ })
    expect(codexOAuthButton).toBeInTheDocument()
    expect(within(providerList as HTMLElement).getByRole("button", { name: /Antigravity OAuth/ })).toBeInTheDocument()
    const kimiOAuthButton = within(providerList as HTMLElement).getByRole("button", { name: /Kimi Code OAuth/ })
    expect(kimiOAuthButton).toBeInTheDocument()
    const qoderOAuthButton = within(providerList as HTMLElement).getByRole("button", { name: /QoderCN OAuth/ })
    expect(qoderOAuthButton).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /本地 HF 模型/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Vision Server/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Purpose Binding/ })).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /添加服务商/ })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "批量导入" })).not.toBeInTheDocument()
    expect(screen.queryByRole("combobox", { name: "能力筛选" })).not.toBeInTheDocument()
    expect(screen.queryByRole("combobox", { name: "Provider 筛选" })).not.toBeInTheDocument()
    expect(screen.queryByRole("combobox", { name: "启用状态筛选" })).not.toBeInTheDocument()

    fireEvent.click(siliconFlowButton)
    expect(screen.getByRole("heading", { name: "SiliconFlow" })).toBeInTheDocument()
    expect(screen.getByText("API 地址")).toBeInTheDocument()
    expect(screen.getByText("接口模式")).toBeInTheDocument()
    expect(screen.getByLabelText("API 地址")).toHaveValue("https://api.siliconflow.cn/v1")
    expect(screen.getByLabelText("API Key")).toHaveAttribute("type", "password")
    expect(screen.queryByDisplayValue("chat_completions")).not.toBeInTheDocument()
    expect(screen.getByRole("link", { name: "各步骤的模型" })).toHaveAttribute("href", "#/settings?group=pipeline&section=models")
    expect(screen.getByText("API Key")).toBeInTheDocument()
    expect(screen.getByDisplayValue("https://api.siliconflow.cn/v1")).toBeInTheDocument()

    // One line per model; the full form and the delete button open from ✎.
    const modelList = screen.getByRole("region", { name: "模型" })
    expect(within(modelList).getByText("BAAI/bge-m3")).toBeInTheDocument()
    expect(within(modelList).getAllByText(/^(Embedding|Rerank|VLM)$/).map((tag) => tag.textContent))
      .toEqual(expect.arrayContaining(["Embedding", "Rerank", "VLM"]))
    expect(within(modelList).queryByRole("combobox")).not.toBeInTheDocument()
    expect(within(modelList).queryByRole("button", { name: /删除/ })).not.toBeInTheDocument()
    fireEvent.click(within(modelList).getByRole("button", { name: "编辑 BAAI/bge-m3" }))
    expect(within(modelList).getByRole("button", { name: "编辑 BAAI/bge-m3" })).toHaveAttribute("aria-expanded", "true")
    expect(within(modelList).getByRole("combobox", { name: /模型类型/ })).toHaveTextContent("Embedding")
    expect(within(modelList).getAllByDisplayValue("BAAI/bge-m3").length).toBe(2)
    expect(within(modelList).getByRole("button", { name: "删除这个模型" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /删除 Provider/ })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: "浏览可用模型" }))
    await waitFor(() => expect(api.settings.fetchProviderModels).toHaveBeenCalledWith("siliconflow"))
    expect(await screen.findByText("远端模型目录")).toBeInTheDocument()
    expect(screen.getByText("允许使用")).toBeInTheDocument()
    expect(screen.getByText("加入配置")).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: "全部加入配置" }))
    await waitFor(() => expect(api.settings.syncProviderModels).toHaveBeenCalledTimes(1))

    fireEvent.click(screen.getByRole("button", { name: "添加模型" }))
    expect(screen.getByPlaceholderText("模型 ID，例如 Qwen/Qwen3.5-8B")).toBeInTheDocument()
    expect(screen.getByLabelText("模型类型")).toBeInTheDocument()

    fireEvent.click(codexOAuthButton)
    expect(screen.getByRole("heading", { name: "Codex OAuth" })).toBeInTheDocument()
    expect(screen.getByText("OAuth 登录")).toBeInTheDocument()
    expect(screen.getByLabelText("CLI 路径")).toBeInTheDocument()
    expect(screen.getByLabelText("推理超时（秒）")).toHaveValue(600)
    expect(screen.getByText(/先在执行任务的设备上用同一系统账号登录对应的 CLI/)).toBeInTheDocument()
    expect(screen.getByText(/Codex 调用使用临时会话/)).toBeInTheDocument()
    expect(screen.queryByText("API Key")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "检测 OAuth" }))
    await waitFor(() => expect(api.settings.providerOAuthStatus).toHaveBeenCalledWith("codex-oauth"))
    expect(await screen.findByText("已连接")).toBeInTheDocument()

    fireEvent.click(kimiOAuthButton)
    expect(screen.getByRole("heading", { name: "Kimi Code OAuth" })).toBeInTheDocument()
    expect(screen.getByText(/Kimi Code CLI 会在本机保留会话与日志/)).toBeInTheDocument()

    fireEvent.click(qoderOAuthButton)
    expect(screen.getByRole("heading", { name: "QoderCN OAuth" })).toBeInTheDocument()
    expect(screen.getByText(/支持字幕分块并发/)).toBeInTheDocument()
  })

  it("reports model saves and confirms deletion before patching", async () => {
    render(<SettingsPanel />)
    fireEvent.click(await screen.findByRole("button", { name: "模型服务商" }))
    const list = screen.getByRole("searchbox", { name: "筛选服务商" }).closest("aside")
    if (!list) throw new Error("Missing provider list")
    fireEvent.click(within(list).getByRole("button", { name: /SiliconFlow/ }))
    fireEvent.click(screen.getByRole("button", { name: "编辑 BAAI/bge-m3" }))
    const displayName = within(screen.getByRole("region", { name: "模型" })).getByRole("textbox", { name: "模型显示名" })
    let finishSave: (() => void) | undefined
    vi.mocked(api.settings.patch).mockImplementationOnce(async (updates) => {
      await new Promise<void>((resolve) => { finishSave = resolve })
      return { ...mockSettings, ...updates }
    })
    fireEvent.change(displayName, { target: { value: "Embedding for tests" } })
    fireEvent.blur(displayName)
    expect(await screen.findByText("保存中…")).toHaveAttribute("role", "status")
    await act(async () => { finishSave?.() })
    expect(await screen.findByText("已保存")).toHaveAttribute("role", "status")

    vi.mocked(api.settings.patch).mockClear()
    fireEvent.click(screen.getByRole("button", { name: "删除这个模型" }))
    const dialog = await screen.findByRole("alertdialog", { name: "删除「Embedding for tests」？" })
    expect(api.settings.patch).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "取消" }))
    expect(screen.getByRole("button", { name: "编辑 Embedding for tests" })).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "删除这个模型" }))
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "删除" }))
    await waitFor(() => expect(screen.queryByRole("button", { name: "编辑 Embedding for tests" })).not.toBeInTheDocument())
    expect(api.settings.patch).toHaveBeenCalledOnce()
  })

  it("preserves a second provider edit while the previous write is in flight", async () => {
    vi.mocked(api.settings.patch).mockClear()
    render(<SettingsPanel />)
    fireEvent.click(await screen.findByRole("button", { name: "模型服务商" }))
    const list = screen.getByRole("searchbox", { name: "筛选服务商" }).closest("aside")
    if (!list) throw new Error("Missing provider list")
    fireEvent.click(within(list).getByRole("button", { name: /Codex OAuth/ }))
    let finishSave: (() => void) | undefined
    vi.mocked(api.settings.patch).mockImplementationOnce(async (updates) => {
      await new Promise<void>((resolve) => { finishSave = resolve })
      return { ...mockSettings, ...updates }
    })
    const name = screen.getByRole("textbox", { name: "服务商名称" })
    const cli = screen.getByRole("textbox", { name: "CLI 路径" })
    fireEvent.change(name, { target: { value: "Codex for tests" } })
    fireEvent.blur(name)
    await screen.findByText("保存中…")
    fireEvent.change(cli, { target: { value: "D:/Tools/codex.exe" } })
    fireEvent.blur(cli)
    expect(api.settings.patch).toHaveBeenCalledTimes(1)
    await act(async () => { finishSave?.() })
    await waitFor(() => expect(api.settings.patch).toHaveBeenLastCalledWith({
      providers: expect.arrayContaining([expect.objectContaining({
        id: "codex-oauth", name: "Codex for tests", cli_path: "D:/Tools/codex.exe",
      })]),
    }))
  })

  it("shows the configured embedding provider and opens the matching provider", async () => {
    vi.mocked(api.settings.get).mockResolvedValueOnce({
      ...mockSettings,
      runtime_model_bindings: { embedding: { provider_id: "siliconflow", model_id: "BAAI/bge-m3", capability: "embedding" } },
    })
    navigate("#/settings?group=pipeline", { replace: true })
    render(<SettingsPanel />)
    const knowledge = await screen.findByRole("region", { name: "知识库索引" })
    expect(within(knowledge).getByText(/SiliconFlow · BAAI\/bge-m3/)).toBeInTheDocument()
    expect(within(knowledge).queryByText("独立嵌入 API 覆盖配置")).not.toBeInTheDocument()
    expect(within(knowledge).getByRole("switch", { name: "自动索引" })).toBeEnabled()
    fireEvent.click(within(knowledge).getByRole("button", { name: "打开模型服务商" }))
    expect(await screen.findByRole("heading", { name: "SiliconFlow" })).toBeInTheDocument()
  })

  it("asks before deleting a provider from its ⋯ menu", async () => {
    render(<SettingsPanel />)
    fireEvent.click(await screen.findByRole("button", { name: "模型服务商" }))
    const providerList = (await screen.findByPlaceholderText("筛选服务商…")).closest("aside") as HTMLElement
    fireEvent.click(within(providerList).getByRole("button", { name: /SiliconFlow/ }))

    const menu = screen.getByRole("button", { name: "「SiliconFlow」的更多操作" })
    fireEvent.pointerDown(menu, { button: 0, ctrlKey: false })
    fireEvent.click(await screen.findByRole("menuitem", { name: "删除服务商…" }))

    const confirm = await screen.findByRole("alertdialog")
    expect(within(confirm).getByText("删除「SiliconFlow」？")).toBeInTheDocument()
    fireEvent.click(within(confirm).getByRole("button", { name: "取消" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument())
    expect(api.settings.patch).not.toHaveBeenCalledWith(expect.objectContaining({ deleted_provider_ids: expect.anything() }))

    fireEvent.pointerDown(menu, { button: 0, ctrlKey: false })
    fireEvent.click(await screen.findByRole("menuitem", { name: "删除服务商…" }))
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "删除" }))
    await waitFor(() => expect(api.settings.patch).toHaveBeenCalledWith(expect.objectContaining({
      deleted_provider_ids: expect.arrayContaining(["siliconflow"]),
    })))
  })
})

describe("SettingsPanel on a phone", () => {
  const onPhone = (hash: string, coarse = true) => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(width < 768px)" || (coarse && query.includes("pointer: coarse")),
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }))
    navigate(hash, { replace: true })
  }

  afterEach(() => {
    vi.unstubAllGlobals()
    navigate("#/settings", { replace: true })
  })

  it("opens on the list of every group, and a group on its own page", async () => {
    onPhone("#/settings")
    render(<SettingsPanel />)

    const list = await screen.findByRole("list", { name: "设置分组" })
    const labels = within(list).getAllByRole("button").map((button) => button.textContent ?? "")
    for (const label of ["常规", "处理流程", "模型服务商", "来源与账号", "存储与网络", "多设备与同步", "高级"]) {
      expect(labels.some((text) => text.startsWith(label))).toBe(true)
    }

    fireEvent.click(within(list).getByRole("button", { name: /^来源与账号/ }))
    expect(await screen.findByRole("button", { name: "全部设置" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "来源与账号" })).toBeInTheDocument()
    expect(screen.queryByRole("list", { name: "设置分组" })).not.toBeInTheDocument()
    // Logging in to a platform happens on the computer; the phone shows the state.
    expect(screen.getByText(/这一组在手机上只能查看/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "扫码登录" })).toBeDisabled()
    expect(within(screen.getByRole("list", { name: "来源状态" })).getByRole("button", { name: /^知乎/ })).toBeEnabled()
  })

  it("keeps phone-friendly settings editable and the rest read-only", async () => {
    onPhone("#/settings?group=pipeline")
    render(<SettingsPanel />)

    expect(await screen.findByText(/灰色的部分在手机上只能查看/)).toBeInTheDocument()
    expect(within(screen.getByRole("region", { name: "音频流程" })).getByLabelText("默认处理方式")).toBeDisabled()
    expect(within(screen.getByRole("region", { name: "知识库索引" })).getByRole("switch", { name: "自动索引" })).toBeEnabled()
  })

  it("keeps narrow fine-pointer settings editable and exposes search inside a group", async () => {
    onPhone("#/settings?group=pipeline", false)
    render(<SettingsPanel />)
    expect(await screen.findByLabelText("默认处理方式")).toBeEnabled()
    expect(screen.getAllByLabelText("运行设备").every((control) => !control.hasAttribute("disabled"))).toBe(true)
    const bindings = within(screen.getByRole("region", { name: "各步骤的模型" }))
    for (const select of bindings.getAllByRole("combobox").slice(1)) {
      expect(select).toHaveClass("min-w-0", "max-w-full", "overflow-hidden")
    }

    const search = screen.getAllByRole("searchbox", { name: "搜索设置" })[0]
    fireEvent.change(search, { target: { value: "BAAI/bge-m3" } })
    const match = within(screen.getByRole("list", { name: "设置搜索结果" })).getByRole("button", { name: "模型服务商" })
    expect(match).toBeInTheDocument()
    fireEvent.click(match)
    expect(await screen.findByRole("searchbox", { name: "筛选服务商" })).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "全部设置" }))
    expect(window.location.hash).toBe("#/settings")
    expect(screen.getByRole("list", { name: "设置分组" })).toBeInTheDocument()
  })

  it("cleans an unknown group and keeps its list searchable", async () => {
    onPhone("#/settings?group=unknown")
    render(<SettingsPanel />)
    expect(await screen.findByRole("list", { name: "设置分组" })).toBeInTheDocument()
    expect(window.location.hash).toBe("#/settings")
    const search = screen.getAllByRole("searchbox", { name: "搜索设置" })[0]
    for (const [query, name] of [["QoderCN", /模型服务商/], ["Whisper", /语音识别/], ["密码", /访问控制/]]) {
      fireEvent.change(search, { target: { value: query } })
      expect(within(screen.getByRole("list", { name: "设置搜索结果" })).getByRole("button", { name })).toBeInTheDocument()
    }
  })

  it("allows expanding read-only cookie options while keeping secrets masked", async () => {
    onPhone("#/settings?group=sources")
    render(<SettingsPanel />)
    const summary = await screen.findByText("手动配置 Cookie（可选）")
    fireEvent.click(summary)
    expect(summary.closest("details")).toHaveAttribute("open")
    expect(screen.getByLabelText("SESSDATA")).toHaveAttribute("readonly")
    expect(screen.getByLabelText("SESSDATA")).toHaveAttribute("type", "password")
  })

  it("shows the providers as a summary without the editor", async () => {
    onPhone("#/settings?group=providers")
    render(<SettingsPanel />)

    const summary = await screen.findByRole("list", { name: "模型服务商" })
    expect(within(summary).getByText("SiliconFlow")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /添加服务商/ })).not.toBeInTheDocument()
    expect(screen.queryByPlaceholderText("筛选服务商…")).not.toBeInTheDocument()
  })
})
