import { useState } from "react"
import { LIBRARY_LIST_QUERY } from "@/components/app-shell/navigation"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowDown01Icon, FolderAddIcon, GridViewIcon, LayoutTwoColumnIcon, ListViewIcon } from "@hugeicons/core-free-icons"
import { useLibraryControls, type LibraryScope } from "@/hooks/use-library-controls"
import { libraryChanged, useLibraryDirectory } from "@/hooks/use-library-directory"
import { useAppAccess } from "@/hooks/use-app-access-context"
import { usePreferences } from "@/hooks/use-preferences"
import { useMediaQuery } from "@/hooks/use-media-query"
import { api } from "@/lib/api"
import { notifyError } from "@/lib/notify"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

const SCOPES: Array<{ value: LibraryScope; label: string; hint: string }> = [
  { value: "all", label: "全部", hint: "所有内容按顺序排在一起，不分文件夹" },
  { value: "folders", label: "文件夹", hint: "文件夹和未归类的内容" },
]

/** The current scope doubles as the parent link when browsing a folder. */
export function LibraryCrumbs() {
  const library = useLibraryControls()
  const { update } = usePreferences()
  const { folders } = useLibraryDirectory()
  const folder = folders.find((item) => item.id === library.folder)
  const inFolder = library.scope === "folders" && library.folder
  const goUp = () => library.setLocation({ folder: undefined, item: undefined })
  const choose = (scope: LibraryScope) => {
    update({ libraryScope: scope })
    if (scope === "folders" && inFolder) goUp()
    else library.setScope(scope)
  }
  return (
    <nav aria-label="文件位置" className="flex min-w-0 items-center gap-1 text-sm">
      {inFolder && (
        <>
          <button type="button" className="hidden h-8 shrink-0 rounded-md px-1.5 text-muted-foreground hover:bg-muted hover:text-foreground md:block" onClick={goUp} title="返回文件夹列表">
            文件夹
          </button>
          <span aria-hidden className="hidden text-muted-foreground md:inline">/</span>
        </>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" aria-label="选择文件范围" title={folder?.name ?? "选择文件范围"} className="flex h-11 min-w-0 items-center gap-1 rounded-md px-1.5 font-medium hover:bg-muted md:h-8">
            <span className="truncate">{inFolder ? folder?.name ?? "当前文件夹" : library.scope === "all" ? "全部" : "文件夹"}</span>
            <HugeiconsIcon icon={ArrowDown01Icon} className="size-3.5 shrink-0 text-muted-foreground" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuRadioGroup value={inFolder ? "" : library.scope} onValueChange={(value) => choose(value as LibraryScope)}>
            {SCOPES.map((scope) => (
              <DropdownMenuRadioItem key={scope.value} value={scope.value} title={scope.hint} className="min-h-10 md:min-h-8">
                {scope.value === "folders" && inFolder ? "返回文件夹列表" : scope.label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </nav>
  )
}

export function LibraryViewControls() {
  const library = useLibraryControls()
  const narrow = useMediaQuery(LIBRARY_LIST_QUERY)
  const { online, capabilities } = useAppAccess()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [busy, setBusy] = useState(false)
  const create = async () => {
    if (busy || !name.trim()) return
    setBusy(true)
    try { await api.library.create(name.trim()); libraryChanged(); setOpen(false); setName("") }
    catch (error) { notifyError("创建文件夹失败", error) }
    finally { setBusy(false) }
  }
  return <div className="flex shrink-0 items-center md:gap-1" role="group" aria-label="文件视图">
    {capabilities.archive_mutation && (
      <>
        <Button size="icon-sm" className="max-md:size-11 max-md:in-[[data-mobile-detail]]:hidden" variant="ghost" disabled={!online} aria-label="新建文件夹" title="新建文件夹" onClick={() => setOpen(true)}><HugeiconsIcon icon={FolderAddIcon} className="size-4" /></Button>
        <div className="hidden h-4 w-px bg-border md:block" aria-hidden="true" />
      </>
    )}
    <div className="flex items-center rounded-md md:gap-0.5 md:bg-muted md:p-0.5">
      {(["grid", "split"] as const).map((view) => {
        const label = view === "grid" ? "网格视图" : narrow ? "列表视图" : "分栏视图"
        const icon = view === "grid" ? GridViewIcon : narrow ? ListViewIcon : LayoutTwoColumnIcon
        const active = library.view === view
        return (
          <Button
            key={view}
            size="icon-sm"
            className={cn(
              "max-md:size-11 md:size-7 md:rounded-[4px]",
              active && "max-md:hidden",
              active ? "md:bg-background md:text-foreground md:shadow-sm" : "md:text-muted-foreground md:hover:bg-transparent md:hover:text-foreground",
            )}
            variant={active ? "secondary" : "ghost"}
            aria-label={label}
            title={label}
            aria-pressed={active}
            onClick={() => library.setView(view)}
          >
            <HugeiconsIcon icon={icon} className="size-4 md:size-3.5" />
          </Button>
        )
      })}
    </div>
    <Dialog open={open} onOpenChange={setOpen}><DialogContent><DialogHeader><DialogTitle>新建文件夹</DialogTitle><DialogDescription>用文件夹整理内容。名称最多 120 个字符。</DialogDescription></DialogHeader><Input aria-label="文件夹名称" autoFocus maxLength={120} value={name} onChange={(event) => setName(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && name.trim()) void create() }} /><DialogFooter><Button variant="ghost" disabled={busy} onClick={() => setOpen(false)}>取消</Button><Button disabled={busy || !name.trim()} onClick={() => void create()}>创建</Button></DialogFooter></DialogContent></Dialog>
  </div>
}
