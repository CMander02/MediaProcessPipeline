import { useEffect, useState } from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, File01Icon, Folder01Icon, HardDriveIcon } from "@hugeicons/core-free-icons"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"

import { parentOf } from "./path-parent"

type PathEntry = { name: string; path: string; is_dir: boolean }
type Listing = { kind: "loading" } | { kind: "ready"; entries: PathEntry[] } | { kind: "error"; message: string }

export function PathBrowser({
  path,
  mode,
  selected,
  onOpen,
  onSelect,
}: {
  path: string
  mode: "directory" | "all"
  selected?: string
  onOpen: (path: string) => void
  onSelect?: (path: string) => void
}) {
  const [listing, setListing] = useState<Listing>({ kind: "loading" })

  useEffect(() => {
    let active = true
    async function load() {
      try {
        let entries: PathEntry[]
        if (path) {
          const result = await api.filesystem.browse(path, mode)
          if (!result.success) throw new Error(result.error || "打不开这个文件夹")
          entries = result.items.filter((item) => item.name !== "..")
        } else {
          const result = await api.filesystem.drives()
          if (!result.success) throw new Error("无法读取服务器磁盘")
          entries = result.drives
        }
        if (active) setListing({ kind: "ready", entries })
      } catch (reason) {
        if (active) setListing({ kind: "error", message: reason instanceof Error ? reason.message : String(reason) })
      }
    }
    void load()
    return () => { active = false }
  }, [path, mode])

  return (
    <div className="rounded-md border">
      <div className="flex items-center gap-1 border-b px-1 py-1">
        <Button type="button" variant="ghost" size="sm" className="min-h-9 gap-1 px-2 text-xs"
          disabled={!path} onClick={() => onOpen(parentOf(path))}>
          <HugeiconsIcon icon={ArrowLeft01Icon} className="size-3.5" />
          上一级
        </Button>
        <span className="min-w-0 truncate font-mono text-xs text-muted-foreground" title={path}>{path || "此电脑"}</span>
      </div>
      <ul className="max-h-56 overflow-y-auto py-1" aria-label={mode === "directory" ? "文件夹" : "文件和文件夹"}>
        {listing.kind === "loading" && <li className="px-3 py-2 text-sm text-muted-foreground">正在读取…</li>}
        {listing.kind === "error" && <li role="alert" className="wrap-anywhere px-3 py-2 text-sm text-destructive">{listing.message}</li>}
        {listing.kind === "ready" && listing.entries.length === 0 && (
          <li className="px-3 py-2 text-sm text-muted-foreground">此位置没有可选项目</li>
        )}
        {listing.kind === "ready" && listing.entries.map((entry) => (
          <li key={entry.path}>
            <button
              type="button"
              title={entry.path}
              aria-pressed={entry.is_dir ? undefined : entry.path === selected}
              onClick={() => entry.is_dir ? onOpen(entry.path) : onSelect?.(entry.path)}
              className="flex min-h-9 w-full items-center gap-2 px-3 py-1.5 text-left text-sm hover:bg-muted aria-pressed:bg-primary/10"
            >
              <HugeiconsIcon icon={!path ? HardDriveIcon : entry.is_dir ? Folder01Icon : File01Icon} className="size-4 shrink-0 text-muted-foreground" />
              <span className="truncate">{entry.name || entry.path}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
