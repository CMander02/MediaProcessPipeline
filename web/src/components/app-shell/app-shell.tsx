import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react"
import { ArrowLeft01Icon, Cancel01Icon, Menu01Icon, Search01Icon, Settings01Icon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { ActivityPanel } from "@/components/activity/activity-panel"
import { DesktopHeader } from "@/components/app-shell/desktop-header"
import { HistoryButtons } from "@/components/app-shell/history-buttons"
import { MobileBottomNav } from "@/components/app-shell/mobile-bottom-nav"
import { PAGE_TITLES } from "@/components/app-shell/navigation"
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
  const [mobileToolsLocation, setMobileToolsLocation] = useState<string | null>(null)
  const mobileToolsOpen = mobileToolsLocation === window.location.hash
  const header = useRef<HTMLElement>(null)
  useTitleBarColors(header)

  return (
    <>
      <div data-mobile-detail={mobileDetail || undefined} className="relative flex h-screen supports-[height:100dvh]:h-dvh flex-col overflow-hidden bg-background">
        {mobileDetail && !mobileToolsOpen && <nav data-mobile-overlay aria-label="内容导航" className="flex shrink-0 items-center justify-between border-b bg-card px-2 pb-0.5 pt-[max(0.125rem,var(--mpp-safe-top))] md:hidden">
          <button type="button" aria-label={mobileBackLabel} onClick={onMobileBack} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted"><HugeiconsIcon icon={ArrowLeft01Icon} className="size-6" /></button>
          <button type="button" aria-label="展开顶部工具栏" aria-expanded={false} onClick={() => setMobileToolsLocation(window.location.hash)} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted"><HugeiconsIcon icon={Menu01Icon} className="size-5" /></button>
        </nav>}
        <header ref={header} className={cn("shrink-0 border-b bg-card text-foreground pt-[var(--mpp-safe-top)]", mobileDetail && !mobileToolsOpen && "max-md:hidden")}>
          {/* Keep the main tools on a separate row when the title bar is narrow. */}
          <div
            className={cn(
              "flex min-h-14 flex-wrap items-center gap-2 px-3 py-2",
              "md:min-h-11 md:gap-x-1.5 md:gap-y-0 md:px-2 md:py-0",
              toolbar ? "min-[1400px]:flex-nowrap" : "md:flex-nowrap",
              settingsGroup && "max-md:min-h-0 max-md:py-0.5",
              desktopApp && "app-drag mpp-title-bar",
              desktopApp && toolbar && "mpp-title-bar-split",
            )}
          >
            <div className="contents" data-title-bar-row>
              <HistoryButtons className="hidden md:flex" />
              {mobileDetail && mobileToolsOpen && <button type="button" aria-label={mobileBackLabel} onClick={onMobileBack} className="flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-muted md:hidden"><HugeiconsIcon icon={ArrowLeft01Icon} className="size-6" /></button>}
              {mobileDetail && <button type="button" aria-label="收起顶部工具栏" aria-expanded={mobileToolsOpen} onClick={() => setMobileToolsLocation(null)} className="flex size-11 shrink-0 items-center justify-center rounded-md md:hidden"><HugeiconsIcon icon={Cancel01Icon} className="size-5" /></button>}
              <DesktopHeader activePage={activePage} />
              {crumbs && <div className="hidden min-w-0 max-w-36 md:block min-[1700px]:max-w-72">{crumbs}</div>}

              <div className="flex min-w-0 flex-1 items-center gap-2 md:hidden" data-mobile-header>
                <img src="/favicon.svg" className="size-5 shrink-0" alt="" aria-hidden="true" />
                {crumbs ?? <h1 className="truncate text-base font-semibold tracking-tight">{PAGE_TITLES[activePage]}</h1>}
              </div>

              <div className={cn("ml-auto flex shrink-0 items-center gap-1", toolbar && "min-[1400px]:order-1")}>
                {trailing}
                {/* Phones only; on desktop Ctrl+K opens the same search. */}
                {runtimeControls && !toolbar && (
                  <button
                    type="button"
                    onClick={openSearch}
                    aria-label="搜索"
                    title="搜索标题、说话人和字幕"
                    className="flex size-11 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground md:hidden"
                  >
                    <HugeiconsIcon icon={Search01Icon} className="size-4" />
                  </button>
                )}
                {runtimeControls && <ActivityPanel />}
                {runtimeControls && (
                  <button
                    type="button"
                    onClick={() => navigate("#/settings")}
                    aria-label="打开设置"
                    aria-current={settingsActive ? "page" : undefined}
                    className={cn(
                      "flex size-11 items-center justify-center rounded-md transition-colors md:size-8",
                      settingsActive
                        ? "bg-primary/10 text-primary"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                    title="设置"
                  >
                    <HugeiconsIcon icon={Settings01Icon} className="size-4" />
                  </button>
                )}
              </div>
            </div>
            {toolbar ? (
              <div data-title-bar-toolbar className="order-last w-full min-w-0 pt-1 md:pb-1.5 md:pt-0 min-[1400px]:order-none min-[1400px]:w-auto min-[1400px]:flex-1 min-[1400px]:pb-0">
                {toolbar}
              </div>
            ) : (
              <div className="hidden min-w-0 flex-1 md:block" />
            )}

          </div>
        </header>

        <main className="min-h-0 flex-1 overflow-hidden" id="main-content">
          {children}
        </main>

        <div className={mobileDetail || settingsGroup ? "hidden md:contents" : "contents"}><MobileBottomNav activePage={activePage} /></div>
      </div>
    </>
  )
}
