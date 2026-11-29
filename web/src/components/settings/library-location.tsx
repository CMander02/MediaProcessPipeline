import { useEffect, useState } from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { Copy01Icon, Loading03Icon } from "@hugeicons/core-free-icons"

import { SettingsButton as Button } from "@/components/settings/read-only-controls"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { useAppAccess } from "@/hooks/use-app-access-context"
import { api } from "@/lib/api"
import { notifyError, notifySuccess } from "@/lib/notify"
import { PathBrowser } from "./path-browser"
import { parentOf } from "./path-parent"

/** Folders below the drive; the backend refuses a drive root or its first level as the library. */
function folderDepth(path: string): number {
  return path.replace(/^[A-Za-z]:/, "").split(/[\\/]+/).filter(Boolean).length
}

function CommandLine({ command }: { command: string }) {
  const copy = () => {
    void navigator.clipboard.writeText(command)
      .then(() => notifySuccess("已复制命令"))
      .catch((error) => notifyError("复制失败", error))
  }
  return (
    <div className="flex items-center gap-2 rounded-md bg-muted px-2 py-1.5">
      <code className="min-w-0 flex-1 truncate font-mono text-xs" title={command}>{command}</code>
      <Button type="button" variant="ghost" size="icon-sm" className="size-9 sm:size-7" onClick={copy} aria-label="复制命令">
        <HugeiconsIcon icon={Copy01Icon} className="size-3.5" />
      </Button>
    </div>
  )
}

/**
 * Where the library lives. Switching only points MPP at another folder; moving the library there
 * is the storage migration, which needs MPP stopped and so runs from the command line.
 */
export function LibraryLocation({
  value,
  onSwitch,
}: {
  value: string
  /** Rejects with the backend's reason when the folder can't be used. */
  onSwitch: (path: string) => Promise<void>
}) {
  const { capabilities } = useAppAccess()
  const [open, setOpen] = useState(false)
  const [browsing, setBrowsing] = useState("")
  const [target, setTarget] = useState("")
  const [archiveCount, setArchiveCount] = useState<number | null>(null)
  const [switching, setSwitching] = useState(false)
  const [switchError, setSwitchError] = useState<string | null>(null)
  const canBrowse = capabilities?.filesystem_browse !== false

  useEffect(() => {
    let cancelled = false
    api.archives.page({ page: 1, page_size: 1, search: "", media: "all", source: "all", sort: "created_desc" })
      .then((page) => { if (!cancelled) setArchiveCount(page.total) })
      .catch(() => { if (!cancelled) setArchiveCount(null) })
    return () => {
      cancelled = true
    }
  }, [value])

  const begin = () => {
    setBrowsing(parentOf(value))
    setTarget("")
    setSwitchError(null)
    setOpen(true)
  }

  const chosen = target.trim()
  const unchanged = !chosen || chosen.replace(/[\\/]+$/, "").toLowerCase() === value.replace(/[\\/]+$/, "").toLowerCase()

  const tooShallow = Boolean(chosen) && folderDepth(chosen) < 2
  const ready = !unchanged && !tooShallow

  const switchNow = async () => {
    setSwitching(true)
    setSwitchError(null)
    try {
      await onSwitch(chosen)
      setOpen(false)
      notifySuccess("已切换资料库", chosen)
    } catch (error) {
      setSwitchError(error instanceof Error ? error.message : String(error))
    } finally {
      setSwitching(false)
    }
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-3">
        <span className="settings-label">位置</span>
        <span className="min-w-0 flex-1 wrap-anywhere font-mono text-sm" title={value}>{value || "未设置"}</span>
        <Button type="button" variant="outline" size="sm" className="min-h-9" onClick={begin}>
          更改…
        </Button>
      </div>
      {archiveCount !== null && (
        <p className="settings-indent text-xs text-muted-foreground">{archiveCount} 个条目</p>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[calc(100dvh-1rem)] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>更改资料库位置</DialogTitle>
            <DialogDescription>
              切换后，MPP 读写新文件夹里的资料库。现在这个资料库的条目、任务记录和声纹都留在原处，不会移动也不会删除，切回来就能再看到。
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3">
            {canBrowse && (
              <PathBrowser
                key={browsing}
                mode="directory"
                path={browsing}
                onOpen={(path) => {
                  setBrowsing(path)
                  if (path) setTarget(path)
                }}
              />
            )}
            <div className="space-y-1.5">
              <label htmlFor="library-target" className="text-sm font-medium">新位置</label>
              <Input
                id="library-target"
                value={target}
                onChange={(event) => setTarget(event.target.value)}
                placeholder="例如 E:\Media\MPP"
                className="font-mono text-sm"
                autoComplete="off"
              />
              {tooShallow && (
                <p className="text-xs text-destructive">选一个至少两层深的文件夹，例如 E:\Media\MPP；不能直接用整个盘或盘下第一层。</p>
              )}
            </div>
            {ready && (
              <div className="space-y-1.5 rounded-md border px-3 py-2.5">
                <p className="text-sm font-medium">想把现在的资料库搬过去？</p>
                <p className="text-xs leading-5 text-muted-foreground">
                  先关掉 MPP，在项目目录运行第一条命令预览；确认没有冲突后运行第二条复制过去，原资料库保留不动。复制完成后再回到这里切换。
                </p>
                <CommandLine command={`mpp storage migrate --target "${chosen}"`} />
                <CommandLine command={`mpp storage migrate --target "${chosen}" --apply`} />
              </div>
            )}
            {switchError && <p role="alert" className="text-sm text-destructive">没能切换：{switchError}</p>}
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" className="min-h-9" onClick={() => setOpen(false)}>取消</Button>
            <Button type="button" className="min-h-9" onClick={() => void switchNow()} disabled={!ready || switching}>
              {switching && <HugeiconsIcon icon={Loading03Icon} className="size-4 animate-spin" />}
              切换到这里
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
