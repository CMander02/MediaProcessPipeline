import { useState } from "react"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"
import type { CheckpointOptions, RerunStage } from "@/lib/api"

type Props = {
  stage: RerunStage
  onStageChange: (stage: RerunStage | null) => void
  onConfirm: (options: CheckpointOptions) => void
  pending: boolean
  disabled: boolean
  hasSummary: boolean
  hasMindmap?: boolean
  hasDetail?: boolean
  singleOutput?: boolean
  outputsOnly?: boolean
}

const choices = [
  { id: "summary", label: "只重写摘要", hint: "使用已保存的润色字幕，没有时使用原始字幕。保留导图和详情。" },
  { id: "mindmap", label: "只重写思维导图", hint: "从已有字幕生成导图，保留摘要和详情。" },
  { id: "detail", label: "只重写详情", hint: "从已有字幕生成详细笔记，保留摘要和导图。" },
  { id: "analyze", label: "重新分析并生成摘要和导图", hint: "保留字幕和人物。清除旧分析、摘要、导图和详情，按流程重新生成。" },
  { id: "polish", label: "从字幕润色开始", hint: "保留原始字幕和人物复核结果。清除润色字幕及其手动编辑，重做后续步骤。" },
  { id: "speaker_review", label: "从人物复核开始", hint: "从原始字幕重新判断每句话的说话人。清除已有复核、人物标注和润色结果，重做后续步骤。" },
] as const

export function RegenerateDialog({ stage, onStageChange, onConfirm, pending, disabled, hasSummary, hasMindmap, hasDetail, singleOutput, outputsOnly }: Props) {
  const [focus, setFocus] = useState("")
  const summaryOnly = stage === "summary"
  const action = stage === "mindmap" ? (hasMindmap ? "重写思维导图" : "生成思维导图")
    : stage === "detail" ? (hasDetail ? "重写详情" : "生成详情")
    : summaryOnly ? (hasSummary ? "重写摘要" : "生成摘要") : null
  const submit = () => {
    const options: CheckpointOptions = { from_step: stage }
    if (summaryOnly) {
      if (focus.trim()) options.summary_focus = focus.trim()
    } else if (stage === "analyze") {
      options.workflow = { analyze: true, summary: true, mindmap: true }
    } else if (!action) {
      options.workflow = { [stage]: true }
    }
    onConfirm(options)
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !pending) onStageChange(null) }}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>补生成或重新处理</DialogTitle>
          <DialogDescription>使用已保存的字幕，跳过下载和语音识别。</DialogDescription>
        </DialogHeader>
        <fieldset className="grid gap-2" disabled={pending}>
          <legend className="sr-only">重新处理的步骤</legend>
          {choices.filter(({ id }) => id === "summary" || (id === "mindmap" || id === "detail" ? singleOutput : !outputsOnly)).map(({ id, label, hint }) => (
            <label key={id} className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5 hover:bg-muted/50">
              <input type="radio" name="rerun-stage" className="mt-1 accent-primary" checked={stage === id} onChange={() => onStageChange(id)} />
              <span>
                <span className="block text-sm font-medium">{id === "summary" && !hasSummary ? "只生成摘要" : id === "mindmap" && !hasMindmap ? "补生成思维导图" : id === "detail" && !hasDetail ? "补生成详情" : label}</span>
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {summaryOnly ? (
          <label className="grid gap-2 text-sm font-medium">
            摘要侧重点（可选）
            <Textarea
              maxLength={600} rows={3} value={focus} disabled={pending}
              onChange={(event) => setFocus(event.target.value)}
              placeholder="例如，说明两位嘉宾的分歧、各自的依据和仍未解决的问题。"
            />
            {hasSummary && <span className="text-xs font-normal text-muted-foreground">新摘要生成成功后才会替换原摘要。</span>}
          </label>
        ) : action ? (
          <p className="text-sm text-muted-foreground">生成成功后才会保存，其他内容保持不变。</p>
        ) : (
          <p className="text-sm text-destructive">开始后会立即清除所选步骤及后续步骤的旧结果。需要保留时，请先导出。</p>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={pending} onClick={() => onStageChange(null)}>取消</Button>
          <Button variant={action ? "default" : "destructive"} disabled={disabled || pending} onClick={submit}>
            {pending ? "正在加入队列…" : action ?? "清除并重新处理"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
