export type SubtitleMode = "auto" | "text" | "asr"

export function validSpeakerCount(value: string) {
  return !value || (/^\d{1,2}$/.test(value) && Number(value) >= 1 && Number(value) <= 32)
}

export function subtitleMode(settings?: { force_asr?: boolean; subtitle_text_only?: boolean }): SubtitleMode {
  return settings?.force_asr ? "asr" : settings?.subtitle_text_only ? "text" : "auto"
}

export interface WorkflowConfig {
  source_analysis: boolean
  visual_speaker_count: boolean
  transcript_context: boolean
  reference_links: boolean
  separate: boolean
  diarize: boolean
  speaker_review: boolean
  polish: boolean
  analyze: boolean
  summary: boolean
  mindmap: boolean
  detail: boolean
}

export const DEFAULT_WORKFLOW: WorkflowConfig = {
  source_analysis: true, visual_speaker_count: false, transcript_context: true, reference_links: false,
  separate: true, diarize: true, speaker_review: true,
  polish: true, analyze: true, summary: true, mindmap: true, detail: true,
}

export function workflowDefaults(settings: {
  pipeline_workflow?: Partial<WorkflowConfig> | null
  generate_video_detail?: boolean
  enable_diarization?: boolean
}): WorkflowConfig {
  return { ...DEFAULT_WORKFLOW, detail: settings.generate_video_detail ?? true,
    diarize: settings.enable_diarization ?? true, ...settings.pipeline_workflow }
}

export const WORKFLOW_GROUPS: { label: string; steps: { key: keyof WorkflowConfig; label: string; description: string }[] }[] = [
  { label: "识别前", steps: [
    { key: "source_analysis", label: "素材分析", description: "分析标题、简介和画面，补充术语与人物线索。" },
    { key: "visual_speaker_count", label: "看画面估计人数", description: "将 3 帧交给视觉模型。画面一致时限制分离人数上限，手填人数优先。需要开启区分说话人。" },
    { key: "separate", label: "人声分离", description: "去除背景音乐。无 GPU 的服务器耗时较长。" },
  ] },
  { label: "识别后", steps: [
    { key: "diarize", label: "区分说话人", description: "按声音区分说话人；声纹功能按已有设置运行。" },
    { key: "speaker_review", label: "说话人修正", description: "用模型核对说话人标签和姓名。" },
    { key: "transcript_context", label: "润色前提取主旨", description: "从首版字幕的开头、中段和结尾提取主旨与术语。较长内容会多一次分析。需要开启内容分析和润色。" },
    { key: "reference_links", label: "参考简介中的网页", description: "提取主旨时，读取简介中最多两个公开网页的标题和描述。仅辅助理解术语。" },
    { key: "polish", label: "字幕润色", description: "修正用词与断句，保留原始字幕。" },
    { key: "analyze", label: "内容分析", description: "提取主题、关键词和内容类型。" },
    { key: "summary", label: "摘要", description: "生成总结与要点。" },
    { key: "mindmap", label: "思维导图", description: "生成可浏览的内容结构。" },
    { key: "detail", label: "视频详情", description: "额外生成详细的 Markdown 笔记。" },
  ] },
]

// A desktop app can serve the new web bundle before the running daemon restarts.
// Older daemons reject the entire task if any workflow key is unrecognized.
export const NEW_WORKFLOW_STEPS: (keyof WorkflowConfig)[] = [
  "visual_speaker_count", "transcript_context", "reference_links",
]

export function workflowForServer(steps: WorkflowConfig, version?: number) {
  if (version !== 1) return steps
  const compatible: Partial<WorkflowConfig> = { ...steps }
  for (const key of NEW_WORKFLOW_STEPS) delete compatible[key]
  return compatible
}

export function minimalWorkflow(summary: boolean): WorkflowConfig {
  return {
    source_analysis: false, visual_speaker_count: false, transcript_context: false,
    reference_links: false, separate: false, diarize: false, speaker_review: false,
    polish: false, analyze: false, summary, mindmap: false, detail: false,
  }
}
