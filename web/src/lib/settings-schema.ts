export const DEEPSEEK_STAGES = ["analyze", "polish", "summary", "mindmap"] as const

export type DeepSeekStage = (typeof DEEPSEEK_STAGES)[number]
export type LlmProvider = "local" | "deepseek" | "custom" | "anthropic" | "openai"
export type AsrProvider = "moss_cpp" | "llama_cpp" | "sherpa_onnx" | "siliconflow" | "groq"
export type AudioProcessingFlow = "asr" | "moss"
export type DeviceValue = "auto" | "gpu" | "cpu" | "cuda" | "mps" | "metal"
export type RemoteOfflinePolicy = "fallback_server" | "wait" | "fallback_any_online"
export type ModelCapability = "llm" | "vlm" | "chat" | "fast" | "thinking" | "reasoning" | "vision" | "asr" | "embedding" | "rerank" | "local" | "json"
export type ServiceModelType = "llm" | "vlm" | "embedding" | "rerank" | "asr"
export type ModelStage = DeepSeekStage | "asr" | "vision" | "embedding"

export interface CustomLLMProfile {
  id: string
  name: string
  api_base: string
  model: string
  api_key: string
  [key: string]: unknown
}

export interface ServiceModelRecord {
  id: string
  connection_id: string
  model_id: string
  display_name?: string
  model_type?: ServiceModelType | string
  capabilities?: ModelCapability[] | string[]
  endpoint_path?: string
  enabled?: boolean
  default_params?: Record<string, unknown>
  [key: string]: unknown
}

export interface ProviderModelRecord {
  id: string
  model_id: string
  display_name?: string
  enabled?: boolean
  model_type?: ServiceModelType | string
  capabilities?: ModelCapability[] | string[]
  endpoint_path?: string
  default_params?: Record<string, unknown>
  cli_model_name?: string
  reasoning_levels?: string[]
  [key: string]: unknown
}

export interface ProviderBalanceConfig {
  enabled?: boolean
  endpoint_path?: string
  method?: string
  [key: string]: unknown
}

export interface ProviderConfig {
  id: string
  name: string
  provider_type?: string
  enabled?: boolean
  api_base?: string
  api_key?: string
  api_mode?: string
  cli_path?: string
  timeout_sec?: number
  headers?: Record<string, unknown>
  extra_body?: Record<string, unknown>
  balance?: ProviderBalanceConfig
  models?: ProviderModelRecord[]
  [key: string]: unknown
}

export interface RuntimeModelBinding {
  provider_id: string
  model_id: string
  capability: string
  [key: string]: unknown
}

export interface RuntimeSettings {
  pipeline_workflow?: import("./workflow").WorkflowConfig | null
  force_asr?: boolean
  subtitle_text_only?: boolean
  llm_provider?: LlmProvider | string
  asr_provider?: AsrProvider | string
  audio_processing_flow?: AudioProcessingFlow | string

  anthropic_api_key?: string
  anthropic_api_base?: string
  anthropic_model?: string
  openai_api_key?: string
  openai_api_base?: string
  openai_model?: string
  custom_api_key?: string
  custom_api_base?: string
  custom_model?: string
  custom_name?: string
  custom_llm_profiles?: CustomLLMProfile[]
  custom_active_profile_id?: string
  service_models?: ServiceModelRecord[]
  service_connections?: Record<string, unknown>[]
  providers?: ProviderConfig[]
  deleted_provider_ids?: string[]
  runtime_model_bindings?: Record<string, RuntimeModelBinding>

  deepseek_api_key?: string
  deepseek_api_base?: string
  deepseek_analyze_model?: string
  deepseek_analyze_thinking?: string
  deepseek_analyze_effort?: string
  deepseek_polish_model?: string
  deepseek_polish_thinking?: string
  deepseek_polish_effort?: string
  deepseek_summary_model?: string
  deepseek_summary_thinking?: string
  deepseek_summary_effort?: string
  deepseek_mindmap_model?: string
  deepseek_mindmap_thinking?: string
  deepseek_mindmap_effort?: string

  sherpa_model_id?: string
  llama_asr_model_path?: string
  llama_asr_mmproj_path?: string
  llama_asr_device?: DeviceValue | string
  llama_asr_concurrency?: number
  llama_asr_max_new_tokens?: number
  llama_asr_timeout_sec?: number
  sherpa_model_root?: string
  sherpa_device?: DeviceValue | string
  sherpa_num_threads?: number
  sherpa_chunk_strategy?: "vad" | "fixed" | string
  sherpa_max_chunk_sec?: number
  sherpa_vad_model_path?: string
  sherpa_debug?: boolean
  asr_timestamp_mode?: "auto" | "native" | "vad" | "qwen_forced" | string
  qwen3_aligner_model_path?: string
  aligner_device?: DeviceValue | string
  pyannote_device?: DeviceValue | string
  llama_cpp_binary_path?: string
  uvr_model?: string
  uvr_device?: DeviceValue | string
  uvr_model_dir?: string
  uvr_mdx_inst_hq3_path?: string
  uvr_hp_uvr_path?: string
  uvr_denoise_lite_path?: string
  uvr_kim_vocal_2_path?: string
  uvr_deecho_dereverb_path?: string
  uvr_htdemucs_path?: string
  uvr_chunk_duration_sec?: number
  moss_cpp_binary_path?: string
  moss_cpp_model_path?: string
  moss_cpp_device?: DeviceValue | string
  moss_cpp_threads?: number
  moss_cpp_max_new_tokens?: number
  moss_cpp_chunk_duration_sec?: number
  moss_cpp_chunk_overlap_sec?: number
  moss_cpp_timeout_sec?: number
  groq_api_base?: string
  groq_api_key?: string
  groq_asr_model?: string
  groq_asr_language?: string
  groq_asr_max_chunk_sec?: number
  groq_asr_timeout_sec?: number
  siliconflow_asr_max_chunk_sec?: number
  siliconflow_asr_timeout_sec?: number
  siliconflow_asr_chunk_strategy?: "ffmpeg" | "auto" | "vad"
  siliconflow_asr_timestamp_mode?: "auto" | "qwen_forced"
  siliconflow_asr_language?: string
  siliconflow_api_base?: string
  siliconflow_api_key?: string
  siliconflow_asr_model?: string
  defuddle_enabled?: boolean
  playwright_enabled?: boolean
  jina_reader_enabled?: boolean
  jina_reader_api_base?: string
  jina_reader_api_key?: string
  jina_reader_bypass_cache?: boolean
  web_scrape_timeout_sec?: number

  local_llm_model_path?: string
  local_llm_engine?: "transformers" | "llama_cpp" | string
  local_llm_name?: string
  local_llm_mmproj_path?: string
  local_llm_device?: DeviceValue | string
  local_llm_dtype?: string
  local_llm_max_new_tokens?: number
  local_llm_thinking?: boolean
  local_llm_n_gpu_layers?: number
  local_llm_n_ctx?: number
  local_llm_n_batch?: number
  local_llm_timeout_sec?: number
  local_llm_keepalive_sec?: number
  local_llm_concurrency?: number
  llm_polish_concurrency?: number
  polish_provider?: LlmProvider | "" | string
  vlm_api_base?: string
  vlm_api_key?: string
  vlm_model?: string
  vlm_max_tokens?: number
  vlm_concurrency?: number
  vlm_timeout_sec?: number

  remote_server_url?: string
  remote_api_token?: string
  remote_worker_id?: string
  remote_worker_name?: string
  remote_preferred_worker_id?: string
  remote_sync_enabled?: boolean
  remote_sync_upload_results?: boolean
  remote_sync_download_results?: boolean
  remote_execution_worker_enabled?: boolean
  remote_execution_enabled?: boolean
  remote_execution_offline_policy?: RemoteOfflinePolicy

  api_token?: string
  allow_remote_filesystem?: boolean
  data_root?: string
  media_retention_policy?: "all" | "playback" | "text"
  network_proxy?: string
  ytdlp_auto_update?: boolean

  [key: string]: unknown
}

export const SECRET_SETTING_KEYS = [
  "api_token",
  "remote_api_token",
  "anthropic_api_key",
  "openai_api_key",
  "custom_api_key",
  "deepseek_api_key",
  "hf_token",
  "hf_proxy",
  "siliconflow_api_key",
  "groq_api_key",
  "bilibili_sessdata",
  "bilibili_bili_jct",
  "bilibili_dede_user_id",
  "xiaohongshu_cookie",
  "vlm_api_key",
  "kb_embedding_api_key",
  "jina_reader_api_key",
] as const

export type SecretSettingKey = (typeof SECRET_SETTING_KEYS)[number]

const SECRET_SETTING_KEY_SET = new Set<string>(SECRET_SETTING_KEYS)

export function isSecretSettingKey(key: string): key is SecretSettingKey {
  return SECRET_SETTING_KEY_SET.has(key)
}
