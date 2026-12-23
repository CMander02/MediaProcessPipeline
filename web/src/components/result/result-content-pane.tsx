import type { ReactNode } from "react"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Button } from "@/components/ui/button"
import { HugeiconsIcon } from "@hugeicons/react"
import {
  AiMagicIcon,
  Tick02Icon,
  Copy01Icon,
  Download01Icon,
  Loading03Icon,
  Gps01Icon,
  ArrowDown01Icon,
} from "@hugeicons/core-free-icons"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ScrollArea } from "@/components/ui/scroll-area"
import { cn } from "@/lib/utils"
import { SummaryTab } from "@/components/result/summary-tab"
import { TranscriptTab } from "@/components/result/transcript-tab"
import { MindmapViewer } from "@/components/result/mindmap-viewer"
import { useResultViewer } from "../../hooks/use-result-viewer"
import { NoteMarkdown } from "./note-content"
import { flattenChapterTree } from "@/lib/result-chapters"

export function ResultSourcePane({ view }: { view: ReturnType<typeof useResultViewer> }) {
  const { noteText, archivePath, sep, isProcessing, sourceTabLabel } = view
  return (
    <TabsContent value="source" className="mt-3 relative flex-1">
      <div className={cn("flex flex-col overflow-hidden rounded-md border", !(view.isMobileLayout && view.isNoteContent) && "absolute inset-0")}>
        <ScrollArea className={view.isMobileLayout && view.isNoteContent ? undefined : "min-h-0 flex-1"}>
          <div className="p-5 text-sm leading-7">
            {noteText ? (
              <NoteMarkdown content={noteText} archivePath={archivePath} sep={sep} />
            ) : isProcessing ? (
              <div className="flex min-h-40 items-center justify-center text-muted-foreground">
                <HugeiconsIcon icon={Loading03Icon} className="mr-2 size-4 animate-spin" />
                <span className="text-sm">等待{sourceTabLabel}内容…</span>
              </div>
            ) : (
              <div className="flex min-h-40 items-center justify-center text-sm text-muted-foreground">
                暂无{sourceTabLabel}内容
              </div>
            )}
          </div>
        </ScrollArea>
      </div>
    </TabsContent>
  )
}


/** 复制 and 导出 act on the tab that is open, so they sit in the tab row. */
function ContentActions({ view }: { view: ReturnType<typeof useResultViewer> }) {
  const { getTabContent, handleCopy, copied, handleExport, canExportZip, hasExportableContent, subtitles } = view
  const mobileMedia = view.isMobileLayout && !view.isNoteContent
  const tabContent = getTabContent()
  return (
    <>
    {!mobileMedia && view.activeTab === "summary" && view.canRerunTranscript && (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        disabled={view.rerunBlocked}
        onClick={() => view.setRerunStage(view.suggestedOutput ?? "summary")}
        className="h-7 shrink-0 gap-1 px-2 text-xs text-primary"
        title={view.rerunBlocked ? "请先保存或取消编辑" : "选择需要补生成或重新处理的内容"}
      >
        <HugeiconsIcon icon={AiMagicIcon} className="size-3.5" />
        <span>{view.suggestedOutput === "mindmap" ? "补生成思维导图" : view.suggestedOutput === "detail" ? "补生成详情" : view.summary ? "重写摘要" : "生成摘要"}</span>
      </Button>
    )}
    {tabContent?.content && (!mobileMedia || !hasExportableContent) && (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={handleCopy}
        className={cn("shrink-0 gap-1 text-xs text-muted-foreground hover:text-foreground", mobileMedia ? "size-11 p-0" : "h-7 px-2")}
        title={`复制「${tabContent.suffix}」的全部内容`}
      >
        <HugeiconsIcon icon={copied ? Tick02Icon : Copy01Icon} className={cn("size-3.5", copied && "text-emerald-500")} />
        <span className={mobileMedia ? "sr-only" : undefined}>{copied ? "已复制" : "复制"}</span>
      </Button>
    )}
    {hasExportableContent && (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className={cn("shrink-0 gap-1 text-xs text-muted-foreground hover:text-foreground", mobileMedia ? "size-11 p-0" : "h-7 px-2")}
          >
            <HugeiconsIcon icon={Download01Icon} className="size-3.5" />
            <span className={mobileMedia ? "sr-only" : undefined}>{mobileMedia && tabContent?.content ? "复制或导出" : "导出"}</span>
            {!mobileMedia && <HugeiconsIcon icon={ArrowDown01Icon} className="size-3" />}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-52">
          {mobileMedia && tabContent?.content && (
            <>
              <DropdownMenuItem onClick={handleCopy}>
                <HugeiconsIcon icon={copied ? Tick02Icon : Copy01Icon} className="size-4" />
                {copied ? "已复制" : "复制"}{tabContent.suffix}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
            </>
          )}
          <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">保存为文件</DropdownMenuLabel>
          <DropdownMenuItem disabled={!tabContent?.content} onClick={() => void handleExport("markdown")}>
            <span className="flex-1">{tabContent?.suffix ?? "当前标签"}</span>
            <span className="text-xs text-muted-foreground">Markdown</span>
          </DropdownMenuItem>
          <DropdownMenuItem disabled={subtitles.length === 0} onClick={() => void handleExport("srt")}>
            <span className="flex-1">字幕（带时间轴）</span>
            <span className="text-xs text-muted-foreground">SRT</span>
          </DropdownMenuItem>
          <DropdownMenuItem disabled={subtitles.length === 0} onClick={() => void handleExport("txt")}>
            <span className="flex-1">字幕（纯文本）</span>
            <span className="text-xs text-muted-foreground">TXT</span>
          </DropdownMenuItem>
          {canExportZip && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => void handleExport("zip")}>
                <span className="flex-1">全部打包</span>
                <span className="text-xs text-muted-foreground">zip</span>
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    )}
    </>
  )
}

/** Summary and mind map written before the latest name changes, with the way to rewrite them. */
function StaleNotice({ view, what, floating = false }: { view: ReturnType<typeof useResultViewer>; what: string; floating?: boolean }) {
  const { derivedContentStale, isProcessing, online, resolvedTaskId, regenerating, handleRegenerateDerived } = view
  if (!derivedContentStale || isProcessing || !online || !resolvedTaskId || !view.canRerunTranscript) return null
  return (
    <div className={cn(
      "flex items-center gap-2 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-900 dark:text-amber-200",
      floating ? "absolute left-2 top-2 z-10 max-w-[calc(100%-1rem)] rounded-md border border-amber-500/20 bg-background/95 shadow-sm backdrop-blur" : "shrink-0 rounded-t-md border-b",
    )} role="status">
      <span className="min-w-0 flex-1">人物已修改，请核对{what}中的姓名。</span>
      <Button type="button" size="sm" variant="outline" className="h-6 shrink-0 gap-1 bg-background px-2 text-xs"
        disabled={view.rerunBlocked} onClick={handleRegenerateDerived}>
        {regenerating && <HugeiconsIcon icon={Loading03Icon} className="size-3.5 animate-spin" />}
        更新摘要和导图
      </Button>
    </div>
  )
}

export function ResultContentPane({ view, mobileOverview, mobileSpeakers }: { view: ReturnType<typeof useResultViewer>; mobileOverview?: ReactNode; mobileSpeakers?: ReactNode }) {
  const {
    isPortraitLayout,
    isMobileLayout,
    activeTab,
    setActiveTab,
    updateActiveTab,
    showSourceTab,
    sourceTabLabel,
    isPureWebpage,
    isLongArticle,
    isImageNote,
    isTextNote,
    isNoteContent,
    generatedContentLoading,
    transcript,
    isPolished,
    isProcessing,
    mindmap,
    detail,
    mindmapFit,
    summary,
    imageDescriptions,
    activeImageIdx,
    setActiveImageIdx,
    archivePath,
    sep,
    subtitleTracks,
    activeTrackLang,
    polishedLang,
    selectTrack,
    isPrimaryTrack,
    secondaryTrackLang,
    selectSecondaryTrack,
    secondaryTexts,
    subtitles,
    currentSegmentIndex,
    autoScroll,
    seekTo,
    handleTimestampClick,
    currentTime,
    chapterTocNodes,
    onManualScroll,
    setSubtitles,
    setTranscriptEditing,
    setTranscript,
    renamingSpeaker,
    mergeInfo,
    displayTitle,
    setMindmapFit,
  } = view
  const mobileMedia = isMobileLayout && !isNoteContent
  const flows = isMobileLayout && isNoteContent
  const panelPosition = flows ? "min-h-28" : "absolute inset-0"
  const showTranscript = !isPureWebpage && !isLongArticle && !isTextNote
  const renderSourceTab = () => <ResultSourcePane view={view} />


  const contentPane = (
    <div className={cn(
      "h-full min-h-0 flex flex-col",
      isPortraitLayout || isMobileLayout ? "p-0" : "p-4",
    )}>
      <Tabs value={activeTab} onValueChange={(value) => { setActiveTab(value); updateActiveTab(value) }} className="flex flex-col flex-1 min-h-0">
        <div className={cn("shrink-0 flex min-w-0 items-center gap-1.5", mobileMedia && "gap-0 border-b px-2")}>
          <div className={cn("min-w-0 flex-1 overflow-x-auto", mobileMedia ? "py-1" : "pb-1")}>
          <TabsList variant={mobileMedia ? "line" : "default"} className={cn("w-max", mobileMedia && "h-11! w-full gap-1 [&>button]:min-w-10 [&>button]:px-0")}>
            <TabsTrigger value="summary">摘要</TabsTrigger>
            {showSourceTab && <TabsTrigger value="source">{sourceTabLabel}</TabsTrigger>}
            {showTranscript && (
              <TabsTrigger value="transcript">
                {isImageNote ? "图片" : "字幕"}
                {!isNoteContent && transcript && !isPolished && isProcessing && (
                  <span className="ml-1 text-[10px] text-amber-600">(原始)</span>
                )}
              </TabsTrigger>
            )}
            {(mindmap || isProcessing) && <TabsTrigger value="mindmap">导图</TabsTrigger>}
            {detail && !isLongArticle && <TabsTrigger value="detail">详情</TabsTrigger>}
          </TabsList>
          </div>
          {activeTab === "mindmap" && mindmapFit && (
            <button
              onClick={mindmapFit}
              className="rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              title="回正视角"
            >
              <HugeiconsIcon icon={Gps01Icon} className="h-3.5 w-3.5" />
            </button>
          )}
          <ContentActions view={view} />
        </div>

        <TabsContent value="summary" className={cn("relative flex-1", mobileMedia ? "mt-0" : "mt-3")}>
          {mobileOverview ? <div className="absolute inset-0"><ScrollArea className="h-full overscroll-contain">{mobileOverview}</ScrollArea></div> : (
          <div className={cn(panelPosition, "flex flex-col rounded-md border")}>
            {summary && !view.summaryRefreshed && <StaleNotice view={view} what="摘要" />}
            <div className="relative min-h-0 flex-1">
            {summary ? (
              <SummaryTab content={summary} scrollable={!flows} />
            ) : isProcessing || generatedContentLoading ? (
              <div role="status" className="flex h-full min-h-28 items-center justify-center text-muted-foreground">
                <HugeiconsIcon icon={Loading03Icon} className="mr-2 size-4 animate-spin" />
                <span className="text-sm">{isProcessing ? "等待分析完成..." : "正在加载摘要…"}</span>
              </div>
            ) : (
              <div className="flex h-full min-h-28 items-center justify-center text-sm text-muted-foreground">
                暂无摘要
              </div>
            )}
            </div>
          </div>
          )}
        </TabsContent>

        {showSourceTab ? renderSourceTab() : null}

        {showTranscript && (
          <TabsContent value="transcript" className={cn("relative flex-1", mobileMedia ? "mt-0" : "mt-3")}>
            <div className={cn(panelPosition, "flex flex-col", !mobileMedia && "rounded-md border")}>
              {isImageNote ? (
                imageDescriptions.length > 0 ? (
                  <div className="overflow-y-auto flex-1 p-3 space-y-3">
                    {imageDescriptions.map((d) => (
                      <div
                        key={d.index}
                        className={cn(
                          "rounded-md border p-2 cursor-pointer transition-colors text-sm",
                          activeImageIdx === d.index ? "border-primary bg-primary/5" : "hover:bg-muted/30",
                        )}
                        onClick={() => setActiveImageIdx(d.index)}
                      >
                        <div className="flex items-center gap-1.5 mb-1">
                          <span className="text-[10px] font-medium text-muted-foreground tabular-nums">
                            图片 {d.index + 1}
                          </span>
                          {d.kind === "text" && (
                            <span className="rounded bg-sky-500/10 px-1 text-[9px] text-sky-600 dark:text-sky-400">文字</span>
                          )}
                        </div>
                        {d.text ? (
                          <p className="text-xs leading-relaxed whitespace-pre-wrap">{d.text}</p>
                        ) : (
                          <p className="text-xs text-muted-foreground italic">无描述</p>
                        )}
                      </div>
                    ))}
                  </div>
                ) : isProcessing ? (
                  <div className="flex items-center justify-center h-full text-muted-foreground">
                    <HugeiconsIcon icon={Loading03Icon} className="h-4 w-4 animate-spin mr-2" />
                    <span className="text-sm">正在分析图片...</span>
                  </div>
                ) : (
                  <div className="flex items-center justify-center h-full text-muted-foreground text-sm">无图片数据</div>
                )
              ) : (
                <>
                  {mobileSpeakers && <div className="shrink-0 border-b px-3 py-2">{mobileSpeakers}</div>}
                  {subtitles.length > 0 ? (
                    <div className="min-h-0 flex-1">
                    <TranscriptTab
                      subtitles={subtitles}
                      baselineContent={transcript}
                      currentSegmentIndex={currentSegmentIndex}
                      autoScroll={autoScroll}
                      onSegmentClick={(sub) => seekTo(sub.startTime)}
                      onTimestampClick={handleTimestampClick}
                      currentTime={currentTime}
                      tocNodes={chapterTocNodes}
                      tracks={subtitleTracks}
                      shownTrackLang={activeTrackLang ?? polishedLang}
                      onSelectTrack={(lang) => void selectTrack(lang)}
                      secondaryTrackLang={secondaryTrackLang}
                      onSelectSecondary={(lang) => void selectSecondaryTrack(lang)}
                      secondaryTexts={secondaryTexts}
                      readOnly={!isPrimaryTrack || !view.canEditArchive}
                      onTocSeek={handleTimestampClick}
                      onManualScroll={onManualScroll}
                      srtPath={archivePath + sep + (
                        activeTrackLang && !subtitleTracks.find((t) => t.lang === activeTrackLang)?.polished
                          ? `transcript.${activeTrackLang}.srt`
                          : (isPolished ? "transcript_polished.srt" : "transcript.srt")
                      )}
                      onSubtitlesChange={setSubtitles}
                      onEditingChange={setTranscriptEditing}
                      onSaved={setTranscript}
                      editingDisabled={renamingSpeaker || Boolean(mergeInfo)}
                    />
                    </div>
                  ) : isProcessing ? (
                    <div className="flex items-center justify-center h-full text-muted-foreground">
                      <HugeiconsIcon icon={Loading03Icon} className="h-4 w-4 animate-spin mr-2" />
                      <span className="text-sm">等待转录完成...</span>
                    </div>
                  ) : (
                    <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
                      无字幕数据
                    </div>
                  )}
                </>
              )}
            </div>
          </TabsContent>
        )}

        {(mindmap || isProcessing) && (
          <TabsContent value="mindmap" className="mt-3 relative flex-1 min-h-0">
            <div className={flows ? "h-[min(54dvh,32rem)] min-h-44" : "absolute inset-0"}>
              {mindmap && <StaleNotice view={view} what="导图" floating />}
              {mindmap ? (
                <MindmapViewer
                  markdown={mindmap}
                  fillContainer
                  title={displayTitle}
                  onFitReady={(fn) => setMindmapFit(() => fn)}
                  chapters={flattenChapterTree(chapterTocNodes).map(({ node }) => node)}
                  currentTime={currentTime}
                  onSeek={handleTimestampClick}
                />
              ) : isProcessing || generatedContentLoading ? (
                <div role="status" className="flex h-full min-h-28 items-center justify-center text-muted-foreground">
                  <HugeiconsIcon icon={Loading03Icon} className="mr-2 size-4 animate-spin" />
                  <span className="text-sm">{isProcessing ? "等待分析完成..." : "正在加载摘要…"}</span>
                </div>
              ) : null}
            </div>
          </TabsContent>
        )}
        {detail && !isLongArticle && (
          <TabsContent value="detail" className="mt-3 relative flex-1">
            <div className={cn(panelPosition, "rounded-md border")}>
              <SummaryTab content={detail} scrollable={!flows} />
            </div>
          </TabsContent>
        )}
      </Tabs>
    </div>
  )
  return contentPane
}
