/**
 * API client for MediaProcessPipeline daemon.
 * Talks to FastAPI backend at /api/* (proxied by Vite dev server).
 */

import { createSettingsPatch, type SettingsPatchInput } from "./settings-patch"
import { parseUpdateCheck, parseUpdateDownload } from "./software-update"
import type { DeviceValue, ProviderConfig, ProviderModelRecord, RemoteOfflinePolicy, RuntimeSettings } from "./settings-schema"
import type { ArchivePage, ArchiveQuery, ArchiveIndexStatus } from "@/repositories/archive-types"
import type { LibraryDirectory, LibraryFolder, BatchAction, BatchScope, BatchPreview, BatchTarget, ImportDestination } from "./library-types"

export interface ExecutionNode {
  node_id: string
  display_name: string
  platform: string
  compute_devices: string[]
  capabilities: Record<string, unknown>
  busy: boolean
  last_heartbeat_at: number
  updated_at: number
  online: boolean
}

export interface ExecutionNodesResponse {
  enabled: boolean
  preferred_worker_id: string
  offline_policy: RemoteOfflinePolicy
  nodes: ExecutionNode[]
}

export type RerunStage = "summary" | "mindmap" | "detail" | "analyze" | "polish" | "speaker_review"
export interface CheckpointOptions {
  from_step: RerunStage
  summary_focus?: string
  workflow?: Partial<Record<"summary" | "mindmap" | "polish" | "speaker_review" | "analyze", boolean>>
}

export interface SpeakerReviewPreview {
  run_id?: string
  mode?: string
  index_scope: string
  report?: { speaker_count?: number; unassigned?: number }
  candidates: Array<{
    index: number
    timestamp: string
    old_speaker: string | null
    proposed_speaker: string | null
    text: string
  }>
}

export interface SpeakerReviewSelection {
  apply_preview: true
  preview_indices: number[]
  expected_run_id?: string
  assignments: { index: number; speaker: string }[]
}

export interface Task {
  id: string
  task_type: string
  status: "pending" | "queued" | "processing" | "paused" | "completed" | "failed" | "cancelled"
  source: string
  options: Record<string, unknown>
  progress: number
  message: string | null
  result: Record<string, unknown> | null
  error: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  current_step: string | null
  steps: string[]
  completed_steps: string[]
  flow?: TaskFlowSnapshot | null
  content_subtype?: string | null
  platform?: string | null
}

export interface TaskFlowStep {
  id: string
  label: string
}

export interface TaskFlowSnapshot {
  id: string
  label: string
  platform: string
  branch?: string
  content_subtype?: string
  current_step: string | null
  current_step_index: number
  current_step_label?: string
  total_steps: number
  progress: number
  status: string
  steps: TaskFlowStep[]
  completed_steps?: string[]
}

export interface TaskTimelineEvent {
  id: number
  task_id: string
  event_type: string
  stage?: string | null
  step_id?: string | null
  level: "debug" | "info" | "warning" | "error" | string
  message?: string | null
  data: Record<string, unknown>
  timestamp: string
}

export interface TaskStats {
  total: number
  completed?: number
  processing?: number
  queued?: number
  failed?: number
  cancelled?: number
  paused?: number
}

export interface HealthInfo {
  status: string
  service?: string
  version?: string
}

export interface BackendLogEntry {
  id: string
  timestamp: string
  level: "DEBUG" | "INFO" | "WARN" | "ERROR" | "CRIT" | "RAW" | string
  module: string
  task_id: string
  worker: string
  source: string
  event: string
  message: string
  raw: string
}

export interface BackendLogFile {
  name: string
  size: number
  modified_at: string
  active: boolean
}

export interface BackendLogFilesResponse {
  active_file: string | null
  files: BackendLogFile[]
}

export interface TranscriptHit {
  start_ms: number
  speaker: string | null
  text: string
}

/** GET /api/search/transcripts: lines that contain the query, grouped by archive. */
export interface TranscriptSearchResult {
  query: string
  groups: Array<{ path: string; title: string; count: number; hits: TranscriptHit[] }>
  speakers: Array<{ path: string; title: string; speaker: string }>
  /** The index is catching up with the library; [done, total] of the transcripts to add */
  indexing: boolean
  progress: [number, number] | null
}

export interface SystemGpuDevice {
  index: number
  name: string
  memory_total_mb: number | null
  memory_used_mb: number | null
  utilization: number | null
  temperature: number | null
}

export interface SystemError {
  time: string
  module: string
  event: string
  message: string
  task_id: string
  /** Times the same error was logged */
  count: number
}

/** GET /api/system: what the machine and the daemon are doing now. */
export interface SystemStatus {
  version: string
  pid: number
  started_at: string | null
  gpu: {
    available: boolean
    devices: SystemGpuDevice[]
    error: string | null
    /** CUDA memory this daemon holds through PyTorch, when it uses the GPU */
    mpp_reserved_mb: number | null
  }
  models: Array<{ kind: string; name: string; pid?: number }>
  workers: {
    gpu: { busy: boolean; task_id: string | null; title: string | null; step: string | null }
    downloads: { active: number; slots: number }
    waiting: number
    paused: number
  }
  disk: { path: string; total: number | null; used: number | null; free: number | null; error: string | null }
  errors: { since: string; count: number; recent: SystemError[] }
  failed_tasks_24h: number
}

export interface BackendLogResponse {
  file: string
  active: boolean
  size: number
  cursor: number
  reset: boolean
  truncated: boolean
  entries: BackendLogEntry[]
}

/** An archive already made from a submitted link. */
export interface LibraryMatch {
  path: string
  title: string
  task_id?: string | null
  created_at?: string | null
  status: string | null
  processing: boolean
}

export interface ImportItemResult {
  folder_id?: string | null
  folder_outcome?: "moved" | "unchanged" | "unclassified" | "kept_other" | "ambiguous"
  folder_error?: string | null
  source: string
  content_key: string | null
  outcome: "created" | "reused" | "skipped" | "failed"
  task?: Task | null
  match?: LibraryMatch | null
  reason?: string | null
  error?: string | null
}

export interface ImportSummary {
  created: number
  reused: number
  active: number
  needsAction: number
  failed: number
  folderWarnings?: number
}

export interface ProbeResult {
  title?: string
  description?: string
  tags?: string[]
  uploader?: string
  duration?: number
  /** Languages with uploaded platform subtitles */
  subtitles?: string[]
  auto_captions?: boolean
  caption_choices?: { lang: string; type: "cc" | "ai"; translated: boolean; source_language?: string | null }[]
}

export interface BilibiliCollectionItem {
  id: string
  bvid: string
  page: number
  title: string
  duration: number | null
  cover: string | null
  section?: string | null
  url: string
  content_key?: string
  position?: number
  published_at?: number | null
}

export interface BilibiliCollectionResult {
  is_bilibili: boolean
  is_collection: boolean
  collection_type?: "multipart" | "ugc_season"
  title?: string
  current_item_id?: string
  items: BilibiliCollectionItem[]
  entry_kind?: "video"
  collection_key?: string | null
  total?: number
  complete?: boolean
}

export interface XiaohongshuAuthStatus {
  configured_cookie: boolean
  storage_state_path: string
  storage_state_exists: boolean
  cookie_count: number
  login_cookie: boolean
  updated_at?: string
  auth_status?: string
  error?: string
}

export interface Settings extends RuntimeSettings {
  llm_provider: string
  asr_provider: string
  audio_processing_flow: string
  sherpa_model_id: string
  sherpa_model_root: string
  sherpa_device: string
  sherpa_num_threads: number
  sherpa_chunk_strategy: string
  sherpa_max_chunk_sec: number
  sherpa_vad_model_path: string
  sherpa_debug: boolean
  asr_timestamp_mode: string
  qwen3_aligner_model_path: string
  llama_cpp_binary_path: string
  uvr_model: string
  uvr_device: DeviceValue
  uvr_model_dir: string
  uvr_mdx_inst_hq3_path: string
  uvr_hp_uvr_path: string
  uvr_denoise_lite_path: string
  uvr_kim_vocal_2_path: string
  uvr_deecho_dereverb_path: string
  uvr_htdemucs_path: string
  uvr_chunk_duration_sec: number
  moss_cpp_binary_path: string
  moss_cpp_model_path: string
  moss_cpp_device: string
  moss_cpp_threads: number
  moss_cpp_max_new_tokens: number
  moss_cpp_chunk_duration_sec: number
  moss_cpp_chunk_overlap_sec: number
  moss_cpp_timeout_sec: number
  local_llm_model_path: string
  local_llm_engine: string
  local_llm_name: string
  local_llm_mmproj_path: string
  local_llm_device: string
  local_llm_dtype: string
  local_llm_max_new_tokens: number
  local_llm_thinking: boolean
  local_llm_n_gpu_layers: number
  local_llm_n_ctx: number
  local_llm_n_batch: number
  local_llm_timeout_sec: number
  local_llm_keepalive_sec: number
  local_llm_concurrency: number
  llm_polish_concurrency: number
  polish_provider: string
  [key: string]: unknown
}

export interface ProviderModelListItem {
  id: string
  display_name?: string
  model_type?: string
}

export interface ProviderModelSyncResult {
  catalog_source?: "codex_cli" | "codex_cache" | null
  added?: number
  retained?: string[]
  provider: ProviderConfig
  models: ProviderModelRecord[]
}

export interface ProviderModelCatalogResult {
  provider_id: string
  source: "remote" | "configured"
  models: ProviderModelRecord[]
  configured_models: ProviderModelRecord[]
  allowed_models: ProviderModelRecord[]
  error?: string | null
}

export interface ProviderOAuthStatus {
  provider_type: string
  installed: boolean
  authenticated: boolean
  executable: string
  current_model: string
  models: string[]
  message: string
}

export interface SherpaModelStatus {
  id: string
  display_name: string
  family: string
  directory: string
  installed: boolean
  verified: boolean
  compatible: boolean
  size_bytes?: number
  license?: string
  error?: string
}

export interface LocalAsrModelsStatus {
  model_root: string
  selected_model_id: string
  models: SherpaModelStatus[]
  runtime: {
    model_id: string
    family: string
    provider: string
    version: string
  } | null
}

export interface BilibiliAuthStatus {
  logged_in: boolean
  uid?: string
  expires?: string | null
  days_left?: number | null
  message?: string
}

export interface TwitterAuthStatus {
  storage_state_path: string
  storage_state_exists: boolean
  cookie_count: number
  logged_in: boolean
  updated_at?: string
  error?: string
}

export interface YoutubeAccessCheck {
  version: string
  login: "anonymous" | "recognized" | "missing" | "unreadable" | "file_missing"
  video: "ok" | "not_checked" | "rate_limited" | "unreachable" | "verification" | "forbidden" | "failed"
  captions: YoutubeAccessCheck["video"] | "empty"
  remote: boolean
  language?: string
  translated?: boolean
}

export interface YtdlpStatus {
  installed: string | null
  latest: string | null
  age_days: number | null
  is_stale: boolean
  auto_update: boolean
  source?: string | null
  check_error?: string | null
}

export interface YtdlpUpgradeResult {
  ok: boolean
  old: string | null
  new: string | null
  output: string
  command?: string[]
  restart_recommended?: boolean
  restart_scheduled?: boolean
  /** Tasks the restart waits for; 0 means the backend restarts right away */
  restart_after_tasks?: number
}

export interface PipelineStep {
  id: string
  name: string
  name_en?: string
}

export interface AuthStatus {
  required: boolean
  authenticated: boolean
  mode: "local" | "remote"
}

export interface Capabilities {
  compute_capabilities?: ComputeCapabilities
  required?: boolean
  mode: "local" | "remote"
  authenticated: boolean
  url_submission: boolean
  workflow_version?: number
  single_output_rerun?: boolean
  task_media_retention?: boolean
  browser_file_upload: boolean
  browser_folder_upload: boolean
  task_control: boolean
  settings: boolean
  filesystem_browse: boolean
  local_path_submission: boolean
  open_local_folder: boolean
  archive_mutation: boolean
}

export interface ComputeCapabilities {
  cuda_available: boolean
  mps_available: boolean
  metal_available: boolean
  torch_checked?: boolean
  recommended_gpu_backend: "cuda" | "mps" | "metal" | null
  component_gpu_backends?: Partial<Record<"uvr" | "sherpa_onnx" | "llama_cpp" | "moss_cpp" | "torch" | "transformers", "cuda" | "mps" | "metal" | null>>
}

export interface SyncChange {
  revision: number
  archive_id: string
  operation: "upsert" | "delete"
  changed_at: string
  archive?: Record<string, unknown>
}

export interface SyncManifestFile {
  relative_path: string
  size: number
  mime: string
  sha256: string
}

// ---- Fetch helpers ----

export class ApiRequestError extends Error {
  status: number
  path: string

  constructor(message: string, status: number, path: string) {
    super(message)
    this.name = "ApiRequestError"
    this.status = status
    this.path = path
  }
}

export interface ApiClientConfig {
  baseUrl: string
  credentials: RequestCredentials
  credentialProvider: () => HeadersInit
  requestedWith: string
}

const apiClientConfig: ApiClientConfig = {
  baseUrl: String(import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, ""),
  credentials: "include",
  credentialProvider: () => ({}),
  requestedWith: "fetch",
}

export function configureApiClient(config: Partial<ApiClientConfig>) {
  if (typeof config.baseUrl === "string") apiClientConfig.baseUrl = config.baseUrl.replace(/\/$/, "")
  if (config.credentials) apiClientConfig.credentials = config.credentials
  if (config.credentialProvider) apiClientConfig.credentialProvider = config.credentialProvider
  if (config.requestedWith) apiClientConfig.requestedWith = config.requestedWith
}

export function getApiClientConfig(): ApiClientConfig {
  return { ...apiClientConfig }
}

export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  return `${apiClientConfig.baseUrl}${path}`
}

function headers(json = false): HeadersInit {
  const h: Record<string, string> = {}
  if (json) h["Content-Type"] = "application/json"
  return { ...h, ...apiClientConfig.credentialProvider() }
}

function requestedJsonHeaders(): HeadersInit {
  return { ...headers(true), "X-Requested-With": apiClientConfig.requestedWith }
}

function requestedHeaders(): HeadersInit {
  return { ...headers(false), "X-Requested-With": apiClientConfig.requestedWith }
}

async function parseError(res: Response, path: string): Promise<ApiRequestError> {
  try {
    const data = await readJson<Record<string, unknown>>(res)
    const detail =
      typeof data.detail === "string"
        ? data.detail
        : typeof data.error === "string"
          ? data.error
          : `${res.status} ${res.statusText}`
    return new ApiRequestError(detail, res.status, path)
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error)
    return new ApiRequestError(`${res.status} ${res.statusText}: ${detail}`, res.status, path)
  }
}

async function readJson<T>(res: Response): Promise<T> {
  const text = await res.text()
  if (!text.trim()) return undefined as T
  try {
    return JSON.parse(text) as T
  } catch (error) {
    const snippet = text.trim().slice(0, 80).replace(/\s+/g, " ")
    if (snippet.toLowerCase().startsWith("<!doctype") || snippet.toLowerCase().startsWith("<html")) {
      throw new Error("接口返回了前端页面，请重启后端并确认 API 路由已加载。")
    }
    throw new Error(`接口返回内容不是 JSON：${snippet || String(error)}`)
  }
}

function dispatchApiEvent(name: "mpp:api-error" | "mpp:offline" | "mpp:capabilities-change" | "mpp:workspace-change" | "mpp:settings-change", detail: Record<string, unknown>) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(name, { detail }))
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { baseUrl, credentialProvider } = apiClientConfig
  const current = () => !init.signal?.aborted && baseUrl === apiClientConfig.baseUrl && credentialProvider === apiClientConfig.credentialProvider
  let res: Response
  try {
    res = await fetch(resolveApiUrl(path), {
      ...init,
      credentials: init.credentials ?? apiClientConfig.credentials,
    })
  } catch (error) {
    if (current()) dispatchApiEvent("mpp:offline", { path })
    throw new ApiRequestError(error instanceof Error ? error.message : "网络连接失败", 0, path)
  }

  if (!res.ok) {
    const error = await parseError(res, path)
    if (current() && (res.status === 401 || res.status === 403)) {
      dispatchApiEvent("mpp:api-error", { status: res.status, path, message: error.message })
    }
    throw error
  }
  return readJson<T>(res)
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request<T>(path, { headers: headers(), signal })
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: requestedJsonHeaders(),
    body: body ? JSON.stringify(body) : undefined,
  })
}

async function patch<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "PATCH",
    headers: requestedJsonHeaders(),
    body: JSON.stringify(body),
  })
}

async function put<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "PUT",
    headers: requestedJsonHeaders(),
    body: JSON.stringify(body),
  })
}

async function httpDelete<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "DELETE",
    headers: requestedJsonHeaders(),
    body: body ? JSON.stringify(body) : undefined,
  })
}

// ---- Tasks ----

export const api = {
  health: () => get<HealthInfo>("/health"),

  system: () => get<SystemStatus>("/api/system"),

  updates: {
    check: async (force = false) => parseUpdateCheck(await get<unknown>(`/api/system/update/check?force=${force}`)),
    download: async (assetName?: string) => parseUpdateDownload(await post<unknown>("/api/system/update/download", { asset_name: assetName })),
  },

  searchTranscripts: (query: string, limit = 20) =>
    get<TranscriptSearchResult>(`/api/search/transcripts?${new URLSearchParams({ q: query, limit: String(limit) })}`),

  logs: {
    files: () => get<BackendLogFilesResponse>("/api/logs/files"),
    read: (options: { file?: string; cursor?: number; maxBytes?: number } = {}) => {
      const params = new URLSearchParams()
      if (options.file) params.set("file", options.file)
      if (options.cursor !== undefined) params.set("cursor", String(options.cursor))
      if (options.maxBytes !== undefined) params.set("max_bytes", String(options.maxBytes))
      const suffix = params.toString() ? `?${params}` : ""
      return get<BackendLogResponse>(`/api/logs${suffix}`)
    },
  },

  auth: {
    status: (signal?: AbortSignal) => get<AuthStatus>("/api/auth/status", signal),
    unlock: (token: string) => post<AuthStatus>("/api/auth/unlock", { token }),
    unlockForNative: (token: string) => request<AuthStatus>("/api/auth/unlock", {
      method: "POST",
      credentials: "include",
      headers: requestedJsonHeaders(),
      body: JSON.stringify({ token, client: "android" }),
    }),
    logout: () => post<AuthStatus>("/api/auth/logout"),
  },

  capabilities: async (signal?: AbortSignal, includeCompute = true) => {
    const remote = await get<Capabilities>(includeCompute ? "/api/capabilities" : "/api/capabilities?include_compute=false", signal)
    return { workflow_version: 1, ...remote }
  },

  execution: {
    nodes: () => get<ExecutionNodesResponse>("/api/execution/nodes"),
  },

  tasks: {
    create: (source: string, options: Record<string, unknown> = {}, targetWorkerId?: string) =>
      post<Task>("/api/tasks", { task_type: "pipeline", source, options, target_worker_id: targetWorkerId }),
    createBatch: (sources: string[], options: Record<string, unknown> = {}, targetWorkerId?: string) =>
      post<Task[]>("/api/tasks/batch", { task_type: "pipeline", sources, options, target_worker_id: targetWorkerId }),
    importSources: (sources: string[], options: Record<string, unknown> = {}, destination: ImportDestination = {}, targetWorkerId?: string) =>
      post<{ items: ImportItemResult[] }>("/api/tasks/import", { sources, options, ...destination, target_worker_id: targetWorkerId }),
    list: (status?: string, limit = 50) => {
      const params = new URLSearchParams({ limit: String(limit) })
      if (status) params.set("status", status)
      return get<Task[]>(`/api/tasks?${params}`)
    },
    get: (id: string) => get<Task>(`/api/tasks/${id}`),
    timeline: (id: string, limit = 1000) =>
      get<{ task_id: string; events: TaskTimelineEvent[] }>(`/api/tasks/${id}/timeline?limit=${limit}`),
    cancel: (id: string) => post<{ message: string }>(`/api/tasks/${id}/cancel`),
    pause: (id: string) => post<{ message: string }>(`/api/tasks/${id}/pause`),
    resume: (id: string) => post<{ message: string }>(`/api/tasks/${id}/resume`),
    fullRerun: (id: string) => post<{ message: string }>(`/api/tasks/${id}/full-rerun`),
    checkpointRerun: (id: string, options?: CheckpointOptions) => post<{ message: string }>(`/api/tasks/${id}/checkpoint-rerun`, options),
    delete: (id: string) => httpDelete<{ message: string; deleted_paths?: string[]; errors?: Array<Record<string, string>> }>(`/api/tasks/${id}`),
    stats: () => get<TaskStats>("/api/tasks/stats"),
  },

  settings: {
    get: () => get<Settings>("/api/settings"),
    patch: async (updates: SettingsPatchInput) => {
      const preparedUpdates = createSettingsPatch(updates)
      const updated = await patch<Settings>("/api/settings", preparedUpdates)
      if (typeof preparedUpdates.api_token === "string") {
        const token = preparedUpdates.api_token.trim()
        if (token) await post<AuthStatus>("/api/auth/unlock", { token })
      }
      if (typeof preparedUpdates.allow_remote_filesystem === "boolean") {
        dispatchApiEvent("mpp:capabilities-change", {})
      }
      if (typeof preparedUpdates.data_root === "string") {
        dispatchApiEvent("mpp:workspace-change", { workspace_id: updated.data_root })
      }
      if ("pipeline_workflow" in preparedUpdates || "generate_video_detail" in preparedUpdates || "force_asr" in preparedUpdates) {
        dispatchApiEvent("mpp:settings-change", {})
      }
      return updated
    },
    detectLocalUvr: () => get<{ found: boolean; path: string; models: string[] }>("/api/settings/uvr/local"),
    localAsrModels: () => get<LocalAsrModelsStatus>("/api/settings/asr/models"),
    fetchSiliconFlowModels: () =>
      get<{ models: ProviderModelListItem[] }>("/api/settings/providers/siliconflow/models"),
    fetchProviderModels: (providerId: string, capability?: string) => {
      const params = new URLSearchParams()
      if (capability) params.set("capability", capability)
      const suffix = params.toString() ? `?${params}` : ""
      return get<ProviderModelCatalogResult>(`/api/settings/providers/${providerId}/models/catalog${suffix}`)
    },
    syncProviderModels: (providerId: string) =>
      post<ProviderModelSyncResult>(`/api/settings/providers/${providerId}/models/sync`),
    inferProviderModelMetadata: (body: { model_id: string; model_type?: string; display_name?: string; provider_id?: string }) =>
      post<ProviderModelRecord>("/api/settings/providers/models/metadata", body),
    queryProviderBalance: (providerId: string) =>
      post<{ provider_id: string; balance: unknown }>(`/api/settings/providers/${providerId}/balance`),
    providerOAuthStatus: (providerId: string) =>
      get<ProviderOAuthStatus>(`/api/settings/providers/${providerId}/oauth/status`),
    checkYoutube: () => post<YoutubeAccessCheck>("/api/settings/youtube/check"),
    ytdlpStatus: () => get<YtdlpStatus>("/api/settings/ytdlp"),
    upgradeYtdlp: () => post<YtdlpUpgradeResult>("/api/settings/ytdlp/upgrade"),
  },

  mediaRetention: {
    preview: (path: string, policy?: import("@/lib/media-retention").MediaPolicy) =>
      post<import("@/lib/media-retention").MediaRetentionPreview>("/api/pipeline/media-retention/preview", { path, policy }),
    apply: (path: string, policy: import("@/lib/media-retention").MediaPolicy, files: string[]) =>
      post<import("@/lib/media-retention").MediaRetentionPreview>("/api/pipeline/media-retention/apply", { path, policy, files }),
  },
  library: {
    directory: () => get<LibraryDirectory>("/api/library/folders"),
    keyForTask: (id: string) => get<{ content_key: string }>(`/api/library/contents/task/${encodeURIComponent(id)}`),
    create: (name: string) => post<LibraryFolder>("/api/library/folders", { name }),
    rename: (id: string, name: string) => patch<LibraryFolder>(`/api/library/folders/${encodeURIComponent(id)}`, { name }),
    deleteFolder: (id: string) => httpDelete<{ released: number }>(`/api/library/folders/${encodeURIComponent(id)}`),
    /** Pin a content as the folder cover; null returns to the newest content. */
    setCover: (id: string, content_key: string | null) =>
      put<{ folder_id: string; cover_content_key: string | null; library_revision: number }>(`/api/library/folders/${encodeURIComponent(id)}/cover`, { content_key }),
    avatarUrl: (id: string) => resolveApiUrl(`/api/library/folders/${encodeURIComponent(id)}/avatar`),
    move: (content_keys: string[], folder_id: string | null) => post<import("@/lib/library-types").LibraryMoveResult>("/api/library/folder-members/move", { content_keys, folder_id }),
    resolve: (key: string) => get<{ content_key: string; folder_id: string | null; archive: import("@/repositories/archive-types").ArchiveItem | null; task_id: string | null }>(`/api/library/contents/resolve?content_key=${encodeURIComponent(key)}`),
    preview: (action: BatchAction, scope: BatchScope) => post<BatchPreview>("/api/library/batch/preview", { action, scope }),
    deleteContent: (target: BatchTarget) => post<{ outcome: "deleted" | "partial"; errors: Array<{ error: string }>; remaining_records: number }>("/api/library/contents/delete", target),
  },
  archives: {
    page: (query: ArchiveQuery) => {
      const params = new URLSearchParams({ ...Object.fromEntries(
        Object.entries(query).map(([key, value]) => [key, String(value)])), lite: "true" })
      return get<ArchivePage>(`/api/pipeline/archives?${params}`)
    },
    indexStatus: () => get<ArchiveIndexStatus>("/api/pipeline/archives/index"),
    reconcile: () => post<ArchiveIndexStatus>("/api/pipeline/archives/reconcile"),
    duplicateCleanupPreview: () =>
      get<{ items: Array<{ path: string; title: string }>; count: number }>("/api/pipeline/archives/duplicates/cleanup"),
    cleanupDuplicates: () =>
      post<{ deleted: number; errors: Array<{ path: string; title: string; error: string }> }>("/api/pipeline/archives/duplicates/cleanup"),
    lookup: (sources: string[]) =>
      post<{ matches: Record<string, LibraryMatch[]>; errors?: Record<string, string> }>("/api/pipeline/archives/lookup", { sources }),
    list: (options: { lite?: boolean } = {}) => {
      const params = new URLSearchParams()
      if (options.lite) params.set("lite", "true")
      const suffix = params.toString() ? `?${params}` : ""
      return get<{ archives: unknown[] }>(`/api/pipeline/archives${suffix}`)
    },
    get: (path: string) =>
      get<{ archive: unknown }>(`/api/pipeline/archives/detail?path=${encodeURIComponent(path)}`),
    delete: (path: string) =>
      httpDelete<{ message: string; path: string }>("/api/pipeline/archives", { path }),
    rename: (path: string, title: string) =>
      post<{ success: boolean; title: string }>("/api/pipeline/archives/rename", { path, title }),
    thumbnailUrl: (path: string) => resolveApiUrl(`/api/pipeline/archives/thumbnail?path=${encodeURIComponent(path)}`),
  },

  sync: {
    pull: () => post<
      | { enabled: true; upserted: number; deleted: number; skipped: number; library_changed?: boolean }
      | { enabled: false; reason?: "self_workspace"; upserted: 0; deleted: 0; skipped: 0 }
    >("/api/sync/pull"),
    push: () => post<{
      enabled: boolean
      uploaded: number
      library_pushed: boolean
      task_ids?: string[]
    }>("/api/sync/push"),
    status: () => get<{ workspace_id: string; revision: number }>("/api/sync/status"),
    changes: (cursor = 0, limit = 100) =>
      get<{ changes: SyncChange[]; next_cursor: number; has_more: boolean; server_revision: number }>(
        `/api/sync/changes?cursor=${cursor}&limit=${limit}`,
      ),
    manifest: (archiveId: string) =>
      get<{ archive_id: string; revision: number; files: SyncManifestFile[]; total_size: number }>(
        `/api/sync/archives/${encodeURIComponent(archiveId)}/manifest`,
      ),
    fileUrl: (archiveId: string, relativePath: string) =>
      resolveApiUrl(`/api/sync/archives/${encodeURIComponent(archiveId)}/files/${relativePath.split("/").map(encodeURIComponent).join("/")}`),
    rebuild: () => post<{ archives: number; revision: number }>("/api/sync/rebuild"),
  },

  filesystem: {
    read: (path: string) =>
      get<{ success: boolean; content?: string; path?: string; error?: string }>(
        `/api/filesystem/read?path=${encodeURIComponent(path)}`,
      ),
    write: (path: string, content: string, expectedContent?: string) =>
      post<{ success: boolean; error?: string }>("/api/filesystem/write", { path, content, expected_content: expectedContent }),
    mediaUrl: (path: string) => resolveApiUrl(`/api/filesystem/media?path=${encodeURIComponent(path)}`),
    drives: () =>
      get<{ success: boolean; drives: Array<{ name: string; path: string; is_dir: boolean; size?: number | null }> }>(
        "/api/filesystem/drives",
      ),
    browse: (path: string, mode: "file" | "directory" | "all" = "all") =>
      get<{
        success: boolean
        path: string
        error?: string
        items: Array<{ name: string; path: string; is_dir: boolean; size: number | null }>
      }>(`/api/filesystem/browse?path=${encodeURIComponent(path)}&mode=${mode}`),
    openFolder: (path: string) =>
      post<{ success: boolean; path: string }>("/api/filesystem/open-folder", { path }),
    scanFolder: (path: string, recursive = true) =>
      get<{ success: boolean; files: { path: string; name: string; size: number }[]; count: number }>(
        `/api/filesystem/scan-folder?path=${encodeURIComponent(path)}&recursive=${recursive}`,
      ),
  },

  pipeline: {
    steps: () => get<{ steps: PipelineStep[] }>("/api/tasks/steps"),
    stage: async (file: File, signal?: AbortSignal) => {
      const form = new FormData()
      form.append("file", file)
      return request<{
        staging_id: string
        path: string
        filename: string
        title: string
        size: number
        media_type: string
      }>("/api/pipeline/stage", {
        method: "POST",
        headers: requestedHeaders(),
        body: form,
        signal,
      })
    },
    deleteStaged: (stagingId: string) =>
      httpDelete<{ deleted: boolean }>(`/api/pipeline/stage/${stagingId}`),
    probe: (url: string) =>
      get<ProbeResult>(`/api/pipeline/probe?url=${encodeURIComponent(url)}`),
    bilibiliCollection: (url: string) =>
      get<BilibiliCollectionResult>(
        `/api/pipeline/bilibili/collection?url=${encodeURIComponent(url)}`,
      ),
  },

  voiceprints: {
    repairTaskSpeakers: (taskId: string, mode: "failed" | "all" | "auto" | "audio", numSpeakers?: number) =>
      post<{ status: string; message: string }>(`/api/tasks/${taskId}/speakers/repair`, { mode, num_speakers: numSpeakers }),
    reconcileTaskSpeakers: (taskId: string, expectedSrt: string) =>
      post<{ status: string; speakers: string[]; revision: number }>(`/api/tasks/${taskId}/speakers/reconcile`, { expected_srt: expectedSrt }),
    speakerRepairPreview: (taskId: string) =>
      get<SpeakerReviewPreview>(`/api/tasks/${taskId}/speakers/repair-preview`),
    applySpeakerPreview: (taskId: string, selection: SpeakerReviewSelection) =>
      post<{ updated_cues: number; derived_content_stale: boolean }>(`/api/tasks/${taskId}/speakers/assign`, selection),
    listPersons: () =>
      get<Array<{ id: string; name: string; notes: string; created_at: string; sample_count: number }>>(
        "/api/voiceprints/persons",
      ),
    patchPerson: (id: string, body: { name?: string; notes?: string }) =>
      patch<{ id: string; name: string; notes: string; created_at: string; sample_count: number }>(
        `/api/voiceprints/persons/${id}`,
        body,
      ),
    deletePerson: (id: string) =>
      httpDelete<{ success: boolean }>(`/api/voiceprints/persons/${id}`),
    mergePersons: (dstId: string, srcId: string) =>
      post<{ id: string; name: string; notes: string; created_at: string; sample_count: number }>(
        `/api/voiceprints/persons/${dstId}/merge`,
        { src_person_id: srcId },
      ),
    sampleClipUrl: (sampleId: string) => resolveApiUrl(`/api/voiceprints/samples/${sampleId}/clip`),
    renameTaskSpeaker: (
      taskId: string,
      oldName: string,
      newName: string,
      onConflict: "ask" | "merge" | "new" = "ask",
      expectedSrt?: string,
    ) =>
      patch<{
        status: "renamed" | "merged" | "conflict"
        person_id?: string
        person_name?: string
        derived_content_stale?: boolean
        updated_files?: string[]
        conflict_person_id?: string
        conflict_person_name?: string
        conflict_sample_count?: number
      }>(`/api/tasks/${taskId}/speakers`, { old_name: oldName, new_name: newName, on_conflict: onConflict, expected_srt: expectedSrt }),
  },

  bilibili: {
    generateQr: () => post<{ session_id: string; image: string; expires_in: number }>(
      "/api/pipeline/bilibili/auth/qr", {}),
    pollQr: (sessionId: string) => post<{
      state: "waiting" | "scanned" | "expired" | "success"; message: string; uid?: string
    }>("/api/pipeline/bilibili/auth/qr/poll", { session_id: sessionId }),
    status: () => get<BilibiliAuthStatus>("/api/pipeline/bilibili/status"),
  },

  xiaohongshu: {
    status: () =>
      get<XiaohongshuAuthStatus>("/api/pipeline/xiaohongshu/auth/status"),
    login: (timeoutSec = 180) =>
      post<XiaohongshuAuthStatus>("/api/pipeline/xiaohongshu/auth/login", { timeout_sec: timeoutSec }),
  },

  twitter: {
    status: () => get<TwitterAuthStatus>("/api/pipeline/twitter/auth/status"),
    login: (timeoutSec = 180) =>
      post<TwitterAuthStatus>("/api/pipeline/twitter/auth/login", { timeout_sec: timeoutSec }),
  },

  platforms: {
    list: () =>
      get<{
        platforms: Array<{
          id: string
          name: string
          status: "active" | "coming_soon"
          auth_status: string
          preferred_quality: number | string | null
          prefer_subtitle: boolean
          subtitle_engine?: string
          subtitle_languages?: string
          allow_translated_subtitles?: boolean
          subtitle_strict_validation?: boolean
          subtitle_min_coverage?: number
          subtitle_allow_legacy_fallback?: boolean
          image_strategy_order?: string[]
          fail_on_missing_images?: boolean
          storage_state_path?: string
          storage_state_exists?: boolean
          login_cookie?: boolean
        }>
      }>("/api/pipeline/platforms"),
    update: (id: string, config: {
      preferred_quality?: number | string
      prefer_subtitle?: boolean
      subtitle_engine?: string
      subtitle_languages?: string
      allow_translated_subtitles?: boolean
      subtitle_strict_validation?: boolean
      subtitle_min_coverage?: number
      subtitle_allow_legacy_fallback?: boolean
      image_strategy_order?: string[]
      fail_on_missing_images?: boolean
    }) =>
      put<{ ok: boolean }>(`/api/pipeline/platforms/${id}`, config),
  },
}

// ---- SSE ----

export function subscribeTaskEvents(
  taskId: string,
  onEvent: (event: { task_id: string; type: string; data: Record<string, unknown>; timestamp: string }) => void,
): () => void {
  return subscribeEvents(`/api/tasks/${taskId}/events`, onEvent)
}

type TaskEventPayload = { task_id: string; type: string; data: Record<string, unknown>; timestamp: string }

// Everyone listening to the global stream shares one connection: browsers allow only a few
// open connections per host, and each EventSource keeps one.
const allEventListeners = new Set<{ onEvent: (event: TaskEventPayload) => void }>()
let closeAllEvents: (() => void) | null = null

export function subscribeAllEvents(onEvent: (event: TaskEventPayload) => void): () => void {
  const entry = { onEvent }
  allEventListeners.add(entry)
  if (!closeAllEvents) {
    closeAllEvents = subscribeEvents("/api/tasks/events", (event) => {
      allEventListeners.forEach((listener) => listener.onEvent(event))
    })
  }
  return () => {
    if (!allEventListeners.delete(entry) || allEventListeners.size > 0) return
    closeAllEvents?.()
    closeAllEvents = null
  }
}

function subscribeEvents(path: string, onEvent: (event: TaskEventPayload) => void): () => void {
  const subscriptionHeaders = headers()
  const normalizedHeaders = new Headers(subscriptionHeaders)

  if (!normalizedHeaders.has("Authorization")) {
    const eventSource = new EventSource(resolveApiUrl(path), {
      withCredentials: apiClientConfig.credentials === "include",
    })
    eventSource.onmessage = (event) => emitSsePayload(event.data, onEvent)
    eventSource.onopen = () => window.dispatchEvent(new Event("mpp:events-connected"))
    return () => eventSource.close()
  }

  const controller = new AbortController()
  void streamAuthenticatedEvents(path, subscriptionHeaders, controller.signal, onEvent)
  return () => controller.abort()
}

async function streamAuthenticatedEvents(
  path: string,
  requestHeaders: HeadersInit,
  signal: AbortSignal,
  onEvent: (event: TaskEventPayload) => void,
) {
  while (!signal.aborted) {
    const shouldReconnect = await readAuthenticatedEventStream(path, requestHeaders, signal, onEvent)
    if (!shouldReconnect || signal.aborted) return
    await waitForReconnect(signal)
  }
}

async function readAuthenticatedEventStream(
  path: string,
  requestHeaders: HeadersInit,
  signal: AbortSignal,
  onEvent: (event: TaskEventPayload) => void,
): Promise<boolean> {
  try {
    const response = await fetch(resolveApiUrl(path), {
      credentials: apiClientConfig.credentials,
      headers: requestHeaders,
      signal,
    })
    if (!response.ok) {
      const error = await parseError(response, path)
      if (response.status === 401 || response.status === 403) {
        dispatchApiEvent("mpp:api-error", { status: response.status, path, message: error.message })
        return false
      }
      throw error
    }
    if (!response.body) throw new Error("服务未返回事件流")
    window.dispatchEvent(new Event("mpp:events-connected"))

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ""
    while (!signal.aborted) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, "\n")
      let boundary = buffer.indexOf("\n\n")
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        const payload = frame
          .split("\n")
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart())
          .join("\n")
        if (payload) emitSsePayload(payload, onEvent)
        boundary = buffer.indexOf("\n\n")
      }
    }
    return true
  } catch (error) {
    if (signal.aborted) return false
    if (!(error instanceof ApiRequestError && (error.status === 401 || error.status === 403))) {
      dispatchApiEvent("mpp:offline", { path })
    }
    return !(error instanceof ApiRequestError && (error.status === 401 || error.status === 403))
  }
}

function waitForReconnect(signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const finish = () => {
      window.clearTimeout(timer)
      signal.removeEventListener("abort", finish)
      resolve()
    }
    const timer = window.setTimeout(finish, 1500)
    signal.addEventListener("abort", finish, { once: true })
  })
}

function emitSsePayload(data: string, onEvent: (event: TaskEventPayload) => void) {
  try {
    onEvent(JSON.parse(data) as TaskEventPayload)
  } catch {
    // Interrupted or incomplete frames are ignored until the next refresh.
  }
}
