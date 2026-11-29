/**
 * Routes between live task view and completed archive viewer
 * based on the current URL route.
 */
import { useEffect, useState } from "react"
import { useRoute } from "@/lib/router"
import { api } from "@/lib/api"
import { ResultPageLive } from "./result-page-live"
import { ResultPageComplete } from "./result-page-complete"
import { LoadingState } from "@/components/ui/page-state"

/** `t` in the link: open the transcript at this second (from search results). */
function startSeconds(value: string | undefined): number | undefined {
  const seconds = Number(value)
  return value && Number.isFinite(seconds) && seconds >= 0 ? seconds : undefined
}

export function ResultPageWrapper() {
  const route = useRoute()

  // Archive route (new default path) — pass taskId for SSE if available
  if (route.resultType === "archive" && route.resultId) {
    return (
      <ResultPageComplete
        key={`${route.resultId}:${route.taskId ?? ""}`}
        archivePath={route.resultId}
        taskId={route.taskId}
        startAt={startSeconds(route.params.t)}
      />
    )
  }

  // Legacy task route — resolve output_dir then redirect to archive view
  if (route.resultType === "task" && route.resultId) {
    return <TaskResolver key={route.resultId} taskId={route.resultId} startAt={startSeconds(route.params.t)} />
  }

  // Fallback
  return (
    <div className="flex h-full items-center justify-center text-muted-foreground">
      <p>无效的结果链接</p>
    </div>
  )
}

type TaskResultLocation = { kind: "loading" | "live" } | { kind: "archive"; path: string }

function TaskResolver({ taskId, startAt }: { taskId: string; startAt?: number }) {
  const [location, setLocation] = useState<TaskResultLocation>({ kind: "loading" })

  useEffect(() => {
    let cancelled = false
    api.tasks.get(taskId).then((task) => {
      if (cancelled) return
      const archive = task.result?.archive
      const path = task.result?.output_dir ?? (archive && typeof archive === "object" && "output_dir" in archive ? archive.output_dir : undefined)
      setLocation(typeof path === "string" && path ? { kind: "archive", path } : { kind: "live" })
    }).catch(() => {
      if (cancelled) return
      setLocation({ kind: "live" })
    })
    return () => { cancelled = true }
  }, [taskId])

  if (location.kind === "loading") {
    return <LoadingState title="正在加载任务" className="h-full" />
  }

  if (location.kind === "archive") {
    return <ResultPageComplete archivePath={location.path} taskId={taskId} startAt={startAt} />
  }

  return <ResultPageLive taskId={taskId} />
}
