import { useContext, useId } from "react"
import { Checkbox } from "@/components/ui/checkbox"
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field"
import { SettingsButton as Button } from "@/components/settings/read-only-controls"
import { DEFAULT_WORKFLOW, NEW_WORKFLOW_STEPS, WORKFLOW_GROUPS, minimalWorkflow, type SubtitleMode, type WorkflowConfig } from "@/lib/workflow"
import { SettingsReadOnly } from "./settings/read-only"

const presets = [
  { label: "仅字幕", steps: minimalWorkflow(false) },
  { label: "字幕和摘要", steps: minimalWorkflow(true) },
  { label: "完整流程", steps: DEFAULT_WORKFLOW },
]

export function WorkflowControls({ value, onChange, disabled = false, mode, onModeChange, version }: {
  value: WorkflowConfig
  onChange: (value: WorkflowConfig) => void
  disabled?: boolean
  version?: number
  mode: SubtitleMode
  onModeChange: (value: SubtitleMode) => void
}) {
  const id = useId()
  const readOnly = useContext(SettingsReadOnly)
  const legacy = version === 1
  const busy = disabled || readOnly
  const needsAnalysis = !value.analyze || !value.polish
  const unavailable = (key: keyof WorkflowConfig) =>
    (key === "visual_speaker_count" && !value.diarize)
    || (key === "transcript_context" && needsAnalysis)
    || (key === "reference_links" && (!value.transcript_context || needsAnalysis))
  return <div className="flex flex-col gap-4">
    {legacy && <p className="text-xs leading-5 text-muted-foreground" role="status">
      后端仍在运行旧版流程。更新并重启后端，再刷新页面，即可使用仅存字幕、画面估人数和单独重写摘要。
    </p>}
    <div role="group" aria-label="流程预设" className="flex flex-wrap items-center gap-2">
      <span className="mr-1 text-xs text-muted-foreground">快速选择</span>
      {presets.map(({ label, steps }) => {
        const active = (Object.keys(steps) as (keyof WorkflowConfig)[]).every((key) => value[key] === steps[key])
        return <Button key={label} type="button" size="sm" variant={active ? "default" : "outline"} aria-pressed={active}
          disabled={busy} onClick={() => onChange({ ...steps })}>{label}</Button>
      })}
    </div>
    <Field className="rounded-md border p-3">
      <label className="flex flex-wrap items-center justify-between gap-2 text-sm font-medium">
        字幕来源
        <select className="h-9 max-w-full rounded-md border bg-background px-2" value={mode}
          onChange={(event) => onModeChange(event.target.value as SubtitleMode)} disabled={busy}>
          <option value="auto">优先使用已有字幕</option>
          {!legacy && <option value="text">有平台字幕时只保存文字</option>}
          <option value="asr">强制语音识别</option>
        </select>
      </label>
      <FieldDescription>{mode === "asr"
        ? "忽略已有字幕，直接识别音频。需要按声音区分人物时，可选此项。"
        : mode === "text"
          ? "平台字幕可用时跳过媒体下载和语音识别。没有可用字幕时下载媒体并识别音频。"
          : "按来源设置检查平台或本地字幕。字幕可用时跳过人声分离和语音识别，否则识别音频。"}</FieldDescription>
    </Field>
    {WORKFLOW_GROUPS.map((group) => <FieldSet key={group.label}>
      <FieldLegend variant="label">{group.label}</FieldLegend>
      <FieldGroup className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {group.steps.filter((step) => !legacy || !NEW_WORKFLOW_STEPS.includes(step.key)).map((step) => <Field key={step.key} orientation="horizontal" data-disabled={busy || unavailable(step.key)}>
          <Checkbox id={`${id}-${step.key}`} checked={value[step.key] && !unavailable(step.key)} disabled={busy || unavailable(step.key)}
            onCheckedChange={(checked) => onChange({ ...value, [step.key]: checked === true })} />
          <FieldContent>
            <FieldLabel htmlFor={`${id}-${step.key}`}>{step.label}</FieldLabel>
            <FieldDescription>{step.description}</FieldDescription>
          </FieldContent>
        </Field>)}
      </FieldGroup>
    </FieldSet>)}
    <p className="text-xs text-muted-foreground">未勾选的步骤会跳过。输出文件始终归档保存。</p>
  </div>
}
