import { useContext } from "react"
import { SettingsReadOnly } from "../read-only"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { type PurposeModelBindingsProps, type PurposeBindingDef } from "./types"
import {
  buildProviderModelOptions,
  getRuntimeModelBindings,
  getProviders,
  missingProviderKey,
  bindingValue,
  asrBindingValue,
  splitModelValue,
  capabilityForBinding,
} from "./registry-utils"
import { CardLikeSection } from "./controls"

export function PurposeModelBindings({ settings, updateSetting, updateSettings }: PurposeModelBindingsProps) {
  const readOnly = useContext(SettingsReadOnly)
  const textOptions = buildProviderModelOptions(settings, "llm")
  const asrOptions = buildProviderModelOptions(settings, "asr")
  const visionOptions = buildProviderModelOptions(settings, "vision")
  const embeddingOptions = buildProviderModelOptions(settings, "embedding")
  const runtimeBindings = getRuntimeModelBindings(settings)
  const providers = getProviders(settings)

  const bindings: PurposeBindingDef[] = [
    {
      key: "polish",
      label: "字幕润色",
      description: "结合上下文修正错字、统一专名和调整断句。",
      options: textOptions,
      fallback: bindingValue(runtimeBindings.polish, "deepseek", settings.deepseek_polish_model, "deepseek-v4-flash"),
    },
    {
      key: "analyze",
      label: "字幕分析",
      description: "语言、主题、专名和结构线索抽取。",
      options: textOptions,
      fallback: bindingValue(runtimeBindings.analyze, "deepseek", settings.deepseek_analyze_model, "deepseek-v4-flash"),
    },
    {
      key: "summary",
      label: "全文总结",
      description: "生成全文摘要、要点和章节总结。",
      options: textOptions,
      fallback: bindingValue(runtimeBindings.summary, "deepseek", settings.deepseek_summary_model, "deepseek-v4-pro"),
    },
    {
      key: "mindmap",
      label: "思维导图",
      description: "导图的分段归纳和层级结构生成。",
      options: textOptions,
      fallback: bindingValue(runtimeBindings.mindmap, "deepseek", settings.deepseek_mindmap_model, "deepseek-v4-flash"),
    },
    {
      key: "asr",
      label: "ASR",
      description: "语音识别，可选择本地模型或 ASR API。",
      options: asrOptions,
      fallback: asrBindingValue(settings, runtimeBindings.asr),
    },
    {
      key: "vision",
      label: "图文理解",
      description: "看画面估计说话人数、识别图片文字和理解图文笔记。",
      options: visionOptions,
      fallback: bindingValue(runtimeBindings.vision, "custom-vision-default", settings.vlm_model, "Qwen/Qwen3.5-4B"),
    },
    {
      key: "embedding",
      label: "知识库向量",
      description: "任务完成后的字幕、摘要和片段索引。",
      options: embeddingOptions,
      fallback: bindingValue(runtimeBindings.embedding, "custom-embedding-default", settings.kb_embedding_model, "qwen3-embedding-0.6b"),
    },
  ]

  const updateBinding = async (binding: PurposeBindingDef, value: string) => {
    const [providerId, modelId] = splitModelValue(value)
    await updateSettings((current) => ({
      runtime_model_bindings: {
        ...getRuntimeModelBindings(current),
        [binding.key]: {
          provider_id: providerId,
          model_id: modelId,
          capability: capabilityForBinding(binding.key),
        },
      },
    }))
  }

  return (
    <CardLikeSection title="各步骤的模型">
      <p className="mb-3 text-sm text-muted-foreground">
        {readOnly ? "这里只显示已启用的模型。" : <>
          缺少模型时，先在<a href="#/settings?group=providers" className="mx-1 font-medium text-primary hover:underline">模型服务商</a>
          中配置 API 或检测 CLI 登录，再在这里选择模型。
        </>}
      </p>
      <div className="mb-4 flex items-center justify-between gap-4 rounded-lg border border-border/70 p-3">
        <div className="space-y-1">
          <Label htmlFor="polish-concurrency">润色并发数</Label>
          <p className="text-xs leading-5 text-muted-foreground">
            同时处理的字幕分块数，适用于本地 GGUF、模型 API 和 OAuth Coding Agent。
            本地 GGUF 同时受本地模型并发槽位限制；Transformers 按 1 并发执行。
          </p>
        </div>
        <Select
          disabled={readOnly}
          value={String(settings.llm_polish_concurrency ?? 4)}
          onValueChange={(value) => void updateSetting("llm_polish_concurrency", Number(value))}
        >
          <SelectTrigger id="polish-concurrency" className="w-20 shrink-0" aria-label="润色并发数">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Array.from({ length: 8 }, (_, index) => index + 1).map((value) => (
              <SelectItem key={value} value={String(value)}>{value}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="grid min-w-0 max-w-full grid-cols-1 gap-3 lg:grid-cols-2">
        {bindings.map((binding) => {
          const [providerId] = splitModelValue(binding.fallback)
          const provider = providers.find((item) => item.id === providerId)
          let setupLink: { href: string; label: string } | undefined
          if (provider && missingProviderKey(provider)) {
            setupLink = { href: "#/settings?group=providers&provider=" + encodeURIComponent(providerId), label: "尚未填写 API Key，去配置" }
          } else if (providerId === "local" && !settings.local_llm_model_path) {
            setupLink = { href: "#/settings?group=pipeline&section=local-llm", label: "尚未选择本地模型文件，去配置" }
          } else if (providerId === "llama_cpp" && !settings.llama_asr_model_path) {
            setupLink = { href: "#/settings?group=pipeline&section=asr", label: "尚未选择语音识别模型文件，去配置" }
          }
          return <PurposeBindingRow
            key={binding.key}
            binding={binding}
            value={binding.fallback}
            setupLink={setupLink}
            onChange={(value) => updateBinding(binding, value)}
          />
        })}
      </div>
    </CardLikeSection>
  )
}

function PurposeBindingRow({
  binding,
  value,
  setupLink,
  onChange,
}: {
  binding: PurposeBindingDef
  setupLink?: { href: string; label: string }
  value: string
  onChange: (value: string) => Promise<void>
}) {
  const readOnly = useContext(SettingsReadOnly)
  const hasSelectedValue = binding.options.some((option) => option.value === value)
  const selectedValue = hasSelectedValue ? value : ""

  return (
    <div className="flex min-w-0 max-w-full flex-col gap-2 overflow-hidden rounded-lg border border-border/70 p-3">
      <div className="flex flex-col gap-1">
        <Label className="text-sm font-medium">{binding.label}</Label>
        <p className="text-xs leading-5 text-muted-foreground">{binding.description}</p>
      </div>
      <Select
        value={selectedValue}
        onValueChange={(nextValue) => void onChange(nextValue)}
        disabled={readOnly || binding.options.length === 0}
      >
        <SelectTrigger className="w-full min-w-0 max-w-full overflow-hidden *:data-[slot=select-value]:block! *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:truncate" aria-label={binding.label}>
          <SelectValue placeholder={binding.options.length === 0 ? "无可用模型" : value ? "已选模型不可用，请重新选择" : "请选择模型"} />
        </SelectTrigger>
        <SelectContent position="popper" align="start" className="max-w-(--radix-select-content-available-width)">
          <SelectGroup>
            {binding.options.map((option) => (
              <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </Select>
      {hasSelectedValue && setupLink && !readOnly && (
        <a className="self-start text-xs text-primary hover:underline" href={setupLink.href}>
          {setupLink.label}
        </a>
      )}
    </div>
  )
}
