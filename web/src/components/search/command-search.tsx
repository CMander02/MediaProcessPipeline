import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import {
  Add01Icon,
  AiBrain01Icon,
  Cancel01Icon,
  CheckListIcon,
  DatabaseSync01Icon,
  Note01Icon,
  ServerStack01Icon,
  WorkflowSquare01Icon,
  YoutubeIcon,
  Folder01Icon,
  Loading03Icon,
  Search01Icon,
  Settings01Icon,
  SubtitleIcon,
  UserIcon,
  File02Icon,
  Image01Icon,
  MusicNote01Icon,
  Video01Icon,
} from "@hugeicons/core-free-icons"

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { api, type TranscriptHit, type TranscriptSearchResult } from "@/lib/api"
import { openComposer } from "@/lib/composer-store"
import { formatDuration } from "@/lib/format"
import { libraryHash, navigate } from "@/lib/router"
import { closeSearch, openSearch, toggleSearch, useSearchOpen } from "@/lib/search-store"
import { matchParts, snippetAround } from "@/lib/search-snippet"
import { archiveDisplayTitle } from "@/lib/task-display"
import { cn } from "@/lib/utils"
import { useOnline } from "@/hooks/use-app-access-context"
import { usePlatform } from "@/platform/use-platform"
import { createArchiveRepository } from "@/repositories/archive-repository"
import type { ArchiveItem } from "@/repositories/archive-types"

type IconData = Parameters<typeof HugeiconsIcon>[0]["icon"]

type Item =
  | { kind: "command"; key: string; label: string; icon: IconData; run: () => void }
  | { kind: "title"; key: string; archive: ArchiveItem }
  | { kind: "speaker"; key: string; path: string; title: string; speaker: string }
  | { kind: "hit"; key: string; path: string; title: string; hit: TranscriptHit; first: boolean; count: number }

const SCOPES = ["全部", "文件", "字幕与说话人", "操作"] as const
type Scope = (typeof SCOPES)[number]
interface Results {
  online: boolean
  query: string
  scope: Scope
  titles: ArchiveItem[]
  total: number
  transcripts: TranscriptSearchResult | null
  errors: string[]
}

const EMPTY: Results = { online: true, query: "", scope: "全部", titles: [], total: 0, transcripts: null, errors: [] }
const MIN_TRANSCRIPT_QUERY = 2

const COMMANDS = [
  { key: "new", label: "新建处理", icon: Add01Icon, keywords: "添加 上传 链接 下载 新任务", run: () => openComposer() },
  { key: "files", label: "文件库", icon: Folder01Icon, keywords: "归档 文件夹", run: () => navigate(libraryHash()) },
  { key: "failed", label: "查看失败任务", icon: CheckListIcon, keywords: "重试 错误", run: () => navigate("#/files?scope=all&status=failed") },
  { key: "workflow", label: "默认流程", icon: WorkflowSquare01Icon, keywords: "字幕 转写 分离 说话人", run: () => navigate("#/settings?group=pipeline&section=workflow") },
  { key: "models", label: "模型服务商", icon: AiBrain01Icon, keywords: "GPT Codex API 密钥 更新模型", run: () => navigate("#/settings?group=providers") },
  { key: "settings", label: "设置", icon: Settings01Icon, keywords: "偏好 外观 主题", run: () => navigate("#/settings") },
  { key: "youtube", label: "YouTube 字幕与登录", icon: YoutubeIcon, keywords: "油管 翻译 浏览器 cookie", run: () => navigate("#/settings?group=sources&section=youtube") },
  { key: "bindings", label: "各步骤的模型", icon: WorkflowSquare01Icon, keywords: "分析 润色 总结 摘要 导图 视觉 推理", run: () => navigate("#/settings?group=pipeline&section=models") },
  { key: "sync", label: "多设备与同步", icon: DatabaseSync01Icon, keywords: "远程 服务器 节点", run: () => navigate("#/settings?group=devices&section=multi-device") },
  { key: "system", label: "后端 · 系统状态", icon: ServerStack01Icon, keywords: "服务 运行", run: () => navigate("#/backend") },
  { key: "logs", label: "后端 · 实时日志", icon: Note01Icon, keywords: "报错 日志", run: () => navigate("#/backend?tab=logs") },
]

function archiveIcon(archive: ArchiveItem) {
  if (archive.has_video) return Video01Icon
  if (archive.metadata?.content_subtype === "subtitle") return SubtitleIcon
  if (archive.has_audio) return MusicNote01Icon
  return archive.has_image ? Image01Icon : File02Icon
}

function archiveHash(path: string, seconds?: number): string {
  return `#/result/archive?path=${encodeURIComponent(path)}${seconds !== undefined ? `&t=${seconds}` : ""}`
}

function Highlight({ text, query }: { text: string; query: string }) {
  return (
    <>
      {matchParts(text, query).map((part, index) => (
        part.match
          ? <mark key={index} className="rounded-sm bg-amber-200/70 px-0.5 text-foreground dark:bg-amber-500/30">{part.text}</mark>
          : <span key={index}>{part.text}</span>
      ))}
    </>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={title} className="py-1">
      <div className="px-3 pb-1 pt-2 text-xs font-medium text-muted-foreground">{title}</div>
      {children}
    </div>
  )
}

/** Ctrl+F outside text editing and the transcript. Ctrl+K always opens global search. */
export function CommandSearch() {
  const open = useSearchOpen()
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || event.shiftKey) return
      const key = event.key.toLowerCase()
      if (!(event.ctrlKey || event.metaKey) || (key !== "k" && key !== "f")) return
      const target = event.target
      if (!open) {
        if (document.querySelector('[role="dialog"][data-state="open"],[role="alertdialog"][data-state="open"]')) return
        if (key === "f") {
          if (target instanceof HTMLElement && (target.isContentEditable || target.closest("textarea, input, [role=textbox]"))) return
          if (Array.from(document.querySelectorAll<HTMLElement>("[data-transcript-find]")).some((node) => node.offsetParent !== null)) return
        }
      }
      event.preventDefault()
      if (key === "k") toggleSearch()
      else if (open) document.querySelector<HTMLInputElement>("#command-search-input")?.select()
      else openSearch()
    }
    window.addEventListener("keydown", handler)
    return () => window.removeEventListener("keydown", handler)
  }, [open])

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? openSearch() : closeSearch())}>
      {open && <SearchPanel />}
    </Dialog>
  )
}

function SearchPanel() {
  const online = useOnline()
  const platform = usePlatform()
  const [query, setQuery] = useState("")
  const [selectedScope, setScope] = useState<Scope>("全部")
  const scope = online ? selectedScope : "文件"
  const [results, setResults] = useState<Results>(EMPTY)
  const [activeIndex, setActiveIndex] = useState(0)
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const text = query.trim()
  const wantsTitles = scope === "全部" || scope === "文件"
  const wantsTranscripts = scope === "全部" || scope === "字幕与说话人"
  const searchLines = wantsTranscripts && text.length >= MIN_TRANSCRIPT_QUERY
  const searching = Boolean(text) && (wantsTitles || searchLines)

  // A cleared input, a changed scope or a closed dialog also invalidates in-flight results.
  useEffect(() => {
    if (!searching) return
    let disposed = false
    let timer: number
    const search = async () => {
      const errors: string[] = []
      const titleQuery = { page: 1, page_size: 6, search: text, include_folders: false, media: "all", source: "all", sort: "created_desc" } as const
      const [page, transcripts] = await Promise.all([
        wantsTitles
          ? (online ? api.archives.page(titleQuery) : createArchiveRepository(platform).listPage(titleQuery, true))
            .catch(() => { errors.push("文件"); return null })
          : null,
        searchLines
          ? api.searchTranscripts(text).catch(() => { errors.push("字幕"); return null })
          : null,
      ])
      if (disposed) return
      const titles = page?.archives ?? []
      const next = { online, query: text, scope, titles, total: page?.total ?? titles.length, transcripts, errors }
      setResults(next)
      // Recheck until indexing completes. Never re-fetch the title list while waiting.
      const refresh = async () => {
        try {
          const updated = await api.searchTranscripts(text)
          if (disposed) return
          setResults({ ...next, transcripts: updated })
          if (updated.indexing) timer = window.setTimeout(refresh, 1500)
        } catch {
          if (!disposed) setResults((previous) => ({ ...previous, transcripts: null, errors: [...errors, "字幕"] }))
        }
      }
      if (transcripts?.indexing) timer = window.setTimeout(refresh, 1500)
    }
    timer = window.setTimeout(search, 180)
    return () => {
      disposed = true
      window.clearTimeout(timer)
    }
  }, [online, platform, searching, text, scope, searchLines, wantsTitles])

  const shown = searching && results.online === online && results.query === text && results.scope === scope ? results : EMPTY
  const pending = searching && shown === EMPTY
  const indexing = shown.transcripts?.indexing
  const items = useMemo<Item[]>(() => {
    const lower = text.toLowerCase()
    const available = !lower && scope === "全部" ? COMMANDS.slice(0, 8) : COMMANDS
    const commands: Item[] = scope === "全部" || scope === "操作" ? available
      .filter(({ label, keywords }) => !lower || `${label} ${keywords}`.toLowerCase().includes(lower))
      .map((command) => ({ kind: "command", ...command })) : []
    const titles: Item[] = shown.titles.map((archive) => ({ kind: "title", key: `title:${archive.path}`, archive }))
    const speakers: Item[] = (shown.transcripts?.speakers ?? []).slice(0, 5).map((entry) => ({
      kind: "speaker", key: `speaker:${entry.path}:${entry.speaker}`, ...entry,
    }))
    const hits: Item[] = (shown.transcripts?.groups ?? []).flatMap((group) => group.hits.map((hit, index) => ({
      kind: "hit" as const,
      key: `hit:${group.path}:${hit.start_ms}:${index}`,
      path: group.path,
      title: group.title,
      hit,
      first: index === 0,
      count: group.count,
    })))
    return [...commands, ...titles, ...speakers, ...hits]
  }, [shown, text, scope])

  const active = Math.min(activeIndex, Math.max(0, items.length - 1))

  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" })
  }, [active])

  const choose = (item: Item) => {
    closeSearch()
    if (item.kind === "command") item.run()
    else if (item.kind === "title") navigate(archiveHash(item.archive.path))
    else if (item.kind === "speaker") navigate(archiveHash(item.path))
    else navigate(archiveHash(item.path, Math.floor(item.hit.start_ms / 1000)))
  }

  const onKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      if (!items.length) return
      const step = event.key === "ArrowDown" ? 1 : -1
      setActiveIndex((active + step + items.length) % items.length)
    } else if (event.key === "Enter" && items[active]) {
      event.preventDefault()
      choose(items[active])
    }
  }

  const row = (item: Item, index: number, content: ReactNode) => (
    <button
      key={item.key}
      type="button"
      role="option"
      id={`command-result-${index}`}
      tabIndex={-1}
      aria-selected={index === active}
      data-index={index}
      onMouseMove={() => index !== active && setActiveIndex(index)}
      onClick={() => choose(item)}
      className={cn(
        "flex min-h-11 w-full min-w-0 items-center gap-3 rounded-lg px-3 py-2 text-left text-sm",
        index === active ? "bg-accent text-accent-foreground" : "",
      )}
    >
      {content}
    </button>
  )

  const commandItems = items.filter((item) => item.kind === "command")
  const titleItems = items.filter((item) => item.kind === "title")
  const speakerItems = items.filter((item) => item.kind === "speaker")
  const hitItems = items.filter((item) => item.kind === "hit")
  const indexOf = (item: Item) => items.indexOf(item)
  const progress = shown.transcripts?.progress
  const tooShort = wantsTranscripts && text.length > 0 && text.length < MIN_TRANSCRIPT_QUERY
  const nothing = Boolean(text) && !pending && !indexing && !items.length && !shown.errors.length && !(tooShort && !wantsTitles)

  return (
    <DialogContent
      showCloseButton={false}
      overlayClassName="bg-black/20 supports-backdrop-filter:backdrop-blur-md"
      className="flex h-[min(34rem,82dvh)] max-w-[calc(100%-1rem)] flex-col gap-0 overflow-hidden rounded-2xl p-0 shadow-2xl sm:max-w-[44rem] max-sm:top-[max(1rem,var(--mpp-safe-top))] max-sm:translate-y-0"
      onOpenAutoFocus={(event) => { event.preventDefault(); inputRef.current?.focus() }}
    >
        <DialogTitle className="sr-only">全局搜索</DialogTitle>
        <DialogDescription className="sr-only">搜索文件标题、说话人、字幕和常用操作</DialogDescription>
        <div className="flex items-center gap-3 px-4 sm:px-5">
          <HugeiconsIcon icon={Search01Icon} className="size-5 shrink-0 text-muted-foreground sm:size-6" />
          <input
            ref={inputRef}
            id="command-search-input"
            autoComplete="off"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActiveIndex(0) }}
            onKeyDown={onKeyDown}
            placeholder={!online ? "搜索本机文件标题" : scope === "全部" ? "搜索文件、字幕、说话人或操作" : `搜索${scope === "文件" ? "文件标题" : scope}`}
            aria-label="搜索"
            role="combobox"
            aria-expanded="true"
            aria-autocomplete="list"
            aria-controls="command-search-list"
            aria-activedescendant={items[active] ? `command-result-${active}` : undefined}
            className="h-16 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground sm:h-[4.5rem] sm:text-xl"
          />
          {pending && <HugeiconsIcon icon={Loading03Icon} className="size-4 shrink-0 animate-spin text-muted-foreground" />}
          <button type="button" aria-label="关闭搜索" onClick={closeSearch} className="flex size-9 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground">
            <HugeiconsIcon icon={Cancel01Icon} className="size-5 sm:hidden" />
            <kbd className="hidden rounded border px-1.5 py-0.5 text-xs sm:block">Esc</kbd>
          </button>
        </div>
        <div role="group" aria-label="搜索范围" className="flex shrink-0 items-center gap-1 overflow-x-auto border-b px-3 sm:gap-3 sm:px-5">
          {SCOPES.filter((value) => online || value === "文件").map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={value === scope}
              onClick={() => { setScope(value); setActiveIndex(0); inputRef.current?.focus() }}
              className={cn("shrink-0 border-b-2 px-2 py-2.5 text-[13px] font-medium", value === scope ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}
            >{value}</button>
          ))}
        </div>

        <div ref={listRef} id="command-search-list" role="listbox" aria-label="搜索结果" aria-busy={pending} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 py-1.5">
          {commandItems.length > 0 && (
            <Section title={!text && scope === "全部" ? "常用操作" : "操作"}>
              {commandItems.map((item) => item.kind === "command" && row(item, indexOf(item), (
                <>
                  <HugeiconsIcon icon={item.icon} className="size-4 shrink-0 text-muted-foreground" />
                  <span className="truncate">{item.label}</span>
                  {item.key === "new" && <kbd className="ml-auto hidden text-xs text-muted-foreground md:inline">Ctrl N</kbd>}
                </>
              )))}
            </Section>
          )}

          {titleItems.length > 0 && (
            <Section title="标题">
              {titleItems.map((item) => item.kind === "title" && row(item, indexOf(item), (
                <>
                  <HugeiconsIcon icon={archiveIcon(item.archive)} className="size-4 shrink-0 text-muted-foreground" />
                  <span className="truncate"><Highlight text={archiveDisplayTitle(item.archive).title} query={text} /></span>
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">{item.archive.date}</span>
                </>
              )))}
            </Section>
          )}

          {speakerItems.length > 0 && (
            <Section title="说话人">
              {speakerItems.map((item) => item.kind === "speaker" && row(item, indexOf(item), (
                <>
                  <HugeiconsIcon icon={UserIcon} className="size-4 shrink-0 text-muted-foreground" />
                  <span className="shrink-0"><Highlight text={item.speaker} query={text} /></span>
                  <span className="min-w-0 truncate text-xs text-muted-foreground">{item.title}</span>
                </>
              )))}
            </Section>
          )}

          {hitItems.length > 0 && (
            <Section title="字幕">
              {hitItems.map((item) => item.kind === "hit" && (
                <div key={item.key}>
                  {item.first && (
                    <div className="flex min-w-0 items-center gap-2 px-3 pb-0.5 pt-2 text-xs">
                      <HugeiconsIcon icon={SubtitleIcon} className="size-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate font-medium">{item.title}</span>
                      <span className="shrink-0 text-muted-foreground">{item.count} 处</span>
                    </div>
                  )}
                  {row(item, indexOf(item), (
                    <>
                      <span className="w-[4.5rem] shrink-0 pl-4 text-right text-xs tabular-nums text-muted-foreground">
                        {formatDuration(item.hit.start_ms / 1000)}
                      </span>
                      <span className="min-w-0 flex-1 truncate">
                        {item.hit.speaker && <span className="mr-1.5 text-xs text-muted-foreground">{item.hit.speaker}</span>}
                        <Highlight text={snippetAround(item.hit.text, text)} query={text} />
                      </span>
                    </>
                  ))}
                </div>
              ))}
            </Section>
          )}

          {nothing && <p className="px-3 py-8 text-center text-sm text-muted-foreground">没有找到「{text}」</p>}
          {!text && scope === "文件" && <p className="p-8 text-center text-sm text-muted-foreground">
            {online ? "输入标题，搜索所有文件夹中的文件" : "可搜索已同步到本机的文件"}
          </p>}
          {!text && scope === "字幕与说话人" && <p className="p-8 text-center text-sm text-muted-foreground">输入说话人或一句话，打开字幕对应的时间点</p>}
          {shown.errors.length > 0 && <p role="status" className="px-3 py-2 text-sm text-muted-foreground">{shown.errors.join("、")}搜索暂时不可用，请检查后端连接。</p>}
          {tooShort && (
            <p className="px-3 pb-2 pt-1 text-xs text-muted-foreground">再输入一个字，同时搜索字幕内容</p>
          )}
        </div>

        <div className="flex min-h-10 shrink-0 items-center gap-3 border-t px-5 py-2 text-xs text-muted-foreground max-sm:empty:hidden">
          {indexing && progress ? (
            <span className="flex items-center gap-1.5">
              <HugeiconsIcon icon={Loading03Icon} className="size-3.5 animate-spin" />
              正在建立字幕索引 {progress[0]}/{progress[1]}，结果还不完整
            </span>
          ) : (
            <span className="hidden md:inline">↑↓ 选择 · Enter 打开 · Esc 关闭</span>
          )}
          {shown.total > shown.titles.length && <button type="button" className="ml-auto text-primary hover:underline" onClick={() => {
            closeSearch()
            navigate(`#/files?scope=all&q=${encodeURIComponent(text)}&sort=created_desc`)
          }}>查看全部 {shown.total} 个文件</button>}
        </div>
    </DialogContent>
  )
}
