import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react"
import { ArrowLeft01Icon, Cancel01Icon, Menu01Icon, Search01Icon, Settings01Icon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { ActivityPanel } from "@/components/activity/activity-panel"
import { ResultTitleTarget } from "@/components/app-shell/result-title-target"
import { DesktopHeader } from "@/components/app-shell/desktop-header"
import { MobileBottomNav } from "@/components/app-shell/mobile-bottom-nav"
import { PAGE_TITLES } from "@/components/app-shell/navigation"
import { useMediaQuery } from "@/hooks/use-media-query"
import { cssColorToHex, desktopApp } from "@/lib/desktop-bridge"
import { navigate, type Route } from "@/lib/router"
import { openSearch } from "@/lib/search-store"
import { cn } from "@/lib/utils"

interface AppShellProps {
  activePage: Route["page"]
  toolbar?: ReactNode
  crumbs?: ReactNode
  trailing?: ReactNode
  children: ReactNode
  runtimeControls?: boolean
  mobileDetail?: boolean
  settingsGroup?: boolean
  onMobileBack?: () => void
  mobileBackLabel?: string
}

/** Keep the overlaid window buttons in the title bar's colours, including after a theme switch. */
function useTitleBarColors(header: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!desktopApp || !header.current) return
    const element = header.current
    let last = ""
    const sync = () => {
      const style = getComputedStyle(element)
      const color = cssColorToHex(style.backgroundColor)
      const symbolColor = cssColorToHex(style.color)
      if (!color || !symbolColor || `${color}${symbolColor}` === last) return
      last = `${color}${symbolColor}`
      desktopApp?.setTitleBarColors({ color, symbolColor }).catch(() => {})
    }
    sync()
    const observer = new MutationObserver(sync)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style"] })
    const media = window.matchMedia("(prefers-color-scheme: dark)")
    media.addEventListener("change", sync)
    return () => {
      observer.disconnect()
      media.removeEventListener("change", sync)
    }
  }, [header])
}

export function AppShell({ activePage, toolbar, crumbs, trailing, children, runtimeControls = true, mobileDetail = false, settingsGroup = false, onMobileBack, mobileBackLabel = "返回" }: AppShellProps) {
  const settingsActive = activePage === "settings"
  const isResult = activePage === "result"
  const modifier = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl"
  const [titleTarget, setTitleTarget] = useState<HTMLDivElement | null>(null)
  const isDesktop = useMediaQuery("(min-width: 768px)")
  const [mobileToolsLocation, setMobileToolsLocation] = useState<string | null>(null)
  const mobileToolsOpen = mobileToolsLocation === window.location.hash
  const header = useRef<HTMLElement>(null)
  useTitleBarColors(header)

  return (
    <>
      <div data-mobile-detail={mobileDetail || undefined} className="relative flex h-screen supports-[height:100dvh]:h-dvh flex-col overflow-hidden bg-background">
        {!isDesktop && mobileDetail && !mobileToolsOpen && <nav data-mobile-overlay aria-label="内容导航" className="flex shrink-0 items-center justify-between border-b bg-card px-2 pb-0.5 pt-[max(0.125rem,var(--mpp-safe-top))] md:hidden">
          <button type="button" aria-label={mobileBackLabel} onClick={onMobileBack} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted"><HugeiconsIcon icon={ArrowLeft01Icon} className="size-6" /></button>
          {isResult && <div ref={setTitleTarget} className="flex min-w-0 flex-1 items-center gap-1" />}
          <button type="button" aria-label="展开顶部工具栏" aria-expanded={false} onClick={() => setMobileToolsLocation(window.location.hash)} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted"><HugeiconsIcon icon={Menu01Icon} className="size-5" /></button>
        </nav>}
        <header ref={header} className={cn("shrink-0 bg-card text-foreground pt-[var(--mpp-safe-top)]", !isDesktop && mobileDetail && !mobileToolsOpen && "max-md:hidden")}>
          <div
            data-title-bar-row
            className={cn(
              "@container/bar flex h-12 min-w-0 items-center gap-0.5 border-b px-1 md:h-11 md:gap-2 md:px-3",
              desktopApp && isDesktop && "app-drag mpp-title-bar",
            )}
          >
            {isDesktop ? <DesktopHeader activePage={activePage} /> : mobileDetail && mobileToolsOpen ? (
              <>
                <button type="button" aria-label={mobileBackLabel} onClick={onMobileBack} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted">
                  <HugeiconsIcon icon={ArrowLeft01Icon} className="size-6" />
                </button>
                <button type="button" aria-label="收起顶部工具栏" aria-expanded onClick={() => setMobileToolsLocation(null)} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted">
                  <HugeiconsIcon icon={Cancel01Icon} className="size-5" />
                </button>
              </>
            ) : null}
            {crumbs ? (
              <div className={cn(
                "flex min-w-0 flex-1 items-center gap-2 md:max-w-[26cqw] md:flex-initial",
                mobileDetail && mobileToolsOpen && "max-md:hidden",
              )}>
                <span aria-hidden className="hidden h-5 w-px shrink-0 bg-border md:block" />
                {crumbs}
              </div>
            ) : !isDesktop && !mobileDetail && (
              <h1 className="min-w-0 flex-1 truncate pl-2 text-base font-semibold">{PAGE_TITLES[activePage]}</h1>
            )}
            {isResult && isDesktop ? (
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <span aria-hidden className="h-5 w-px shrink-0 bg-border" />
                <div ref={setTitleTarget} className="flex min-w-0 flex-1 items-center gap-1.5" />
              </div>
            ) : !runtimeControls && <div className="min-w-0 flex-1" />}
            {runtimeControls && (
              <div className={cn("flex shrink-0 items-center justify-center", !isResult && "md:min-w-8 md:flex-1 md:px-1")}>
                <button
                  type="button"
                  onClick={openSearch}
                  aria-label="全局搜索"
                  aria-keyshortcuts="Control+f Meta+f Control+k Meta+k"
                  title={`搜索文件、字幕、说话人或操作（${modifier}+K）`}
                  className={cn(
                    "flex size-11 items-center justify-center gap-2 rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground md:size-8",
                    !isResult && "@min-[940px]/bar:w-full @min-[940px]/bar:max-w-[23rem] @min-[940px]/bar:justify-start @min-[940px]/bar:bg-muted/65 @min-[940px]/bar:px-2.5 @min-[940px]/bar:hover:bg-muted",
                  )}
                >
                  <HugeiconsIcon icon={Search01Icon} className="size-4 shrink-0" />
                  {!isResult && <>
                    <span className="hidden min-w-0 truncate text-[13px] @min-[940px]/bar:block">搜索文件、字幕或操作</span>
                    <kbd className="ml-auto hidden shrink-0 rounded border bg-background px-1.5 font-sans text-[11px] @min-[1100px]/bar:inline">{modifier} K</kbd>
                  </>}
                </button>
              </div>
            )}
            {toolbar}
            {trailing}
            {runtimeControls && (
              <div className="flex shrink-0 items-center md:gap-1">
                <ActivityPanel />
                <button
                  type="button"
                  onClick={() => navigate("#/settings")}
                  aria-label="打开设置"
                  aria-current={settingsActive ? "page" : undefined}
                  className={cn(
                    "flex size-11 items-center justify-center rounded-md transition-colors md:size-8",
                    settingsActive
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                  title="设置"
                >
                  <HugeiconsIcon icon={Settings01Icon} className="size-[18px]" />
                </button>
              </div>
            )}
          </div>
        </header>

        <main className="min-h-0 flex-1 overflow-hidden" id="main-content">
          <ResultTitleTarget value={isResult ? titleTarget : undefined}>{children}</ResultTitleTarget>
        </main>

        <div className={mobileDetail || settingsGroup ? "hidden md:contents" : "contents"}><MobileBottomNav activePage={activePage} /></div>
      </div>
    </>
  )
}
