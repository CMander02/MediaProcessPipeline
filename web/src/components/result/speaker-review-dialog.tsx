import { useEffect, useRef, useState, type RefObject } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { api, type SpeakerReviewPreview, type SpeakerReviewSelection } from "@/lib/api"
import { validSpeakerCount } from "@/lib/workflow"
import { errorMessage } from "@/lib/notify"
import { parseSRT } from "@/lib/srt"

type ReviewMode = "audio" | "all"
type Candidate = SpeakerReviewPreview["candidates"][number]
type Props = {
  taskId: string
  hasPreview: boolean
  mediaRef?: RefObject<HTMLMediaElement | null>
  disabled: boolean
  onSeek: (timeMs: number) => void
  onStart: (mode: ReviewMode, count?: number) => Promise<void>
  onApply: (selection: SpeakerReviewSelection) => Promise<void>
  onClose: () => void
}

const PAGE_SIZE = 20

export function SpeakerReviewDialog({ taskId, hasPreview, mediaRef, disabled, onSeek, onStart, onApply, onClose }: Props) {
  const [setup, setSetup] = useState(!hasPreview)
  const [mode, setMode] = useState<ReviewMode>(mediaRef ? "audio" : "all")
  const [count, setCount] = useState("")
  const [preview, setPreview] = useState<SpeakerReviewPreview>()
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [names, setNames] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [playing, setPlaying] = useState<number | null>(null)
  const stopClip = useRef<(() => void) | null>(null)

  useEffect(() => {
    if (!hasPreview) return
    let current = true
    api.voiceprints.speakerRepairPreview(taskId)
      .then((data) => { if (current) setPreview(data) })
      .catch((reason) => { if (current) setError(errorMessage(reason)) })
    return () => { current = false }
  }, [hasPreview, taskId])

  useEffect(() => () => stopClip.current?.(), [])

  const listen = async (row: Candidate) => {
    stopClip.current?.()
    if (playing === row.index) return
    const media = mediaRef?.current
    const cue = parseSRT(`1\n${row.timestamp}\n_`)[0]
    if (!media || !cue) {
      setError("无法定位这段录音，请检查媒体和时间码。")
      return
    }
    const end = () => { if (media.currentTime * 1000 >= cue.endTime) stop() }
    const stop = () => {
      media.removeEventListener("timeupdate", end)
      media.removeEventListener("pause", stop)
      stopClip.current = null
      media.pause()
      setPlaying(null)
    }
    stopClip.current = stop
    media.addEventListener("timeupdate", end)
    media.addEventListener("pause", stop)
    setPlaying(row.index)
    try {
      onSeek(cue.startTime)
      await media.play()
    } catch (reason) {
      if (stopClip.current !== stop) return
      stop()
      setError(errorMessage(reason))
    }
  }

  const rows = preview?.candidates ?? []
  const visible = rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
  const pages = Math.ceil(rows.length / PAGE_SIZE)
  const allVisible = visible.every((row) => selected.has(row.index))
  const setChecked = (items: Candidate[], checked: boolean) => {
    const next = new Set(selected)
    for (const row of items) {
      if (checked) next.add(row.index)
      else next.delete(row.index)
    }
    setSelected(next)
  }
  const ready = !busy && !disabled && (setup
    ? mode === "all" || (mediaRef !== undefined && validSpeakerCount(count))
    : selected.size > 0 && rows.every((row) => !selected.has(row.index) || (names[row.index] ?? row.proposed_speaker)?.trim()))
  const submit = async () => {
    if (!ready) return
    setBusy(true)
    setError("")
    stopClip.current?.()
    try {
      if (setup) await onStart(mode, mode === "audio" && count ? Number(count) : undefined)
      else await onApply({
        apply_preview: true, expected_run_id: preview?.run_id, preview_indices: [...selected],
        assignments: rows.filter((row) => selected.has(row.index) && names[row.index] !== undefined)
          .map((row) => ({ index: row.index, speaker: names[row.index].trim() })),
      })
      onClose()
    } catch (reason) {
      setError(errorMessage(reason))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl" showCloseButton={!busy}>
        <DialogHeader className="pr-7">
          <DialogTitle>{setup ? "复核说话人" : "核对说话人"}</DialogTitle>
          <DialogDescription>
            {setup ? "只生成修改建议。现有字幕、时间码和摘要会保留。" : "勾选要改的字幕。可以修改建议的名字，未勾选的内容保持原样。"}
          </DialogDescription>
        </DialogHeader>
        {setup ? (
          <fieldset className="grid min-w-0 gap-3" disabled={busy}>
            <legend className="sr-only">复核方式</legend>
            {mediaRef && (
              <label className="flex cursor-pointer gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5">
                <input className="mt-1 self-start accent-primary" type="radio" name="review" checked={mode === "audio"} onChange={() => setMode("audio")} />
                <span>重新按声音分离<span className="mt-1 block text-xs leading-5 text-muted-foreground">用已有音视频判断谁在说话，保留字幕原文。跳过时间重叠、声音过短或混杂的片段。</span></span>
              </label>
            )}
            {mode === "audio" && (
              <label className="flex items-center justify-between gap-3 text-sm">
                说话人数（可选）
                <Input className="w-36" type="number" min={1} max={32} step={1} aria-invalid={!validSpeakerCount(count)} value={count} placeholder="自动判断" onChange={(event) => setCount(event.target.value)} />
              </label>
            )}
            {mode === "audio" && !validSpeakerCount(count) && <p role="alert" className="text-xs text-destructive">
              说话人数请填 1 到 32 的整数，留空则自动判断。
            </p>}
            <label className="flex cursor-pointer gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5">
              <input className="mt-1 self-start accent-primary" type="radio" name="review" checked={mode === "all"} onChange={() => setMode("all")} />
              <span>按字幕上下文复核<span className="mt-1 block text-xs leading-5 text-muted-foreground">让润色模型根据前后文判断说话人。无需音视频。</span></span>
            </label>
            {hasPreview && <p className="text-xs text-muted-foreground">新建议生成后会替换上次的候选清单。</p>}
          </fieldset>
        ) : preview ? (
          <>
            {!!preview.report?.unassigned && <p className="text-xs text-muted-foreground">跳过 {preview.report.unassigned} 段声音证据不足或时间重叠的字幕。</p>}
            {rows.length === 0 ? <p role="status">本次没有需要修改的字幕。</p> : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" className="size-4 accent-primary" checked={allVisible} disabled={busy} onChange={(event) => setChecked(visible, event.target.checked)} />
                    选择本页 · 共 {rows.length} 条
                  </label>
                  {pages > 1 && (
                    <div className="flex items-center gap-2">
                      <Button size="sm" variant="ghost" disabled={!page} onClick={() => { stopClip.current?.(); setPage(page - 1) }}>上一页</Button>
                      {page + 1} / {pages}
                      <Button size="sm" variant="ghost" disabled={page + 1 >= pages} onClick={() => { stopClip.current?.(); setPage(page + 1) }}>下一页</Button>
                    </div>
                  )}
                </div>
                <div key={page} className="max-h-[45dvh] min-w-0 divide-y overflow-y-auto overscroll-contain rounded-md border">
                  {visible.map((row) => (
                    <div key={row.index} className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-start gap-3 px-3 py-2 has-checked:bg-primary/5">
                      <input type="checkbox" className="mt-2 size-4 accent-primary" aria-label={`选择字幕 ${row.index}`} disabled={busy}
                        checked={selected.has(row.index)} onChange={(event) => setChecked([row], event.target.checked)} />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="max-w-[26%] truncate">{row.old_speaker || "待定"}</span> →
                          <Input className="h-8 min-w-0 flex-1" aria-label={`字幕 ${row.index} 的说话人`} disabled={busy}
                            value={names[row.index] ?? row.proposed_speaker ?? ""}
                            onChange={(event) => {
                              setNames({ ...names, [row.index]: event.target.value })
                              setChecked([row], true)
                            }} />
                          {mediaRef && <Button size="sm" variant="ghost" className="shrink-0 px-1.5 text-xs tabular-nums" disabled={busy} onClick={() => void listen(row)}>
                            {playing === row.index ? "停止" : "试听"} {row.timestamp.split(/[,. ]/)[0].replace(/^00:/, "")}
                          </Button>}
                        </div>
                        <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-muted-foreground">{row.old_speaker ? row.text.replace(/^\s*\[[^\]]+\]\s*/, "") : row.text}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </>
        ) : !error && <p role="status">读取复核结果…</p>}
        {error && <p role="alert" className="break-words text-sm text-destructive">{error}</p>}
        <DialogFooter>
          {hasPreview && (
            <Button disabled={busy} variant="ghost" className="sm:mr-auto" onClick={() => {
              stopClip.current?.()
              setError("")
              setSetup(!setup)
            }}>{setup ? "返回上次结果" : "重新复核"}</Button>
          )}
          <Button variant="outline" disabled={busy} onClick={onClose}>关闭</Button>
          {(setup || rows.length > 0) && <Button disabled={!ready} onClick={() => void submit()}>
            {busy ? "处理中…" : setup ? "生成建议" : `应用所选（${selected.size}）`}
          </Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
