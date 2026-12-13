import { HugeiconsIcon } from "@hugeicons/react"

import { navigate, primaryNavigationHash, type Route } from "@/lib/router"
import { AppMenu } from "@/components/app-shell/app-menu"
import { HistoryButtons } from "@/components/app-shell/history-buttons"
import { PRIMARY_NAV_ITEMS, titleBarButtonClass } from "@/components/app-shell/navigation"

interface DesktopHeaderProps {
  activePage: Route["page"]
}

/** MPP menu, optional desktop history controls, and main navigation. */
export function DesktopHeader({ activePage }: DesktopHeaderProps) {
  return (
    <div className="hidden shrink-0 items-center gap-1.5 md:flex" data-desktop-header>
      <AppMenu />
      <HistoryButtons />
      <div className="mx-0.5 h-4 w-px shrink-0 bg-border" aria-hidden="true" />

      <nav className="flex items-center gap-0.5" aria-label="主导航">
        {PRIMARY_NAV_ITEMS.map((item) => {
          const active = activePage === item.page || (activePage === "result" && item.page === "files")
          return (
            <button
              type="button"
              key={item.page}
              title={item.label}
              onClick={() => navigate(primaryNavigationHash(item.page, activePage))}
              aria-current={active ? "page" : undefined}
              className={titleBarButtonClass(active)}
            >
              <HugeiconsIcon icon={item.icon} className="size-4" />
              <span className="@max-[880px]/bar:sr-only">{item.label}</span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
