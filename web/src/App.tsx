import { useDeferredValue, useMemo } from "react"

import { AppOutlet } from "@/components/app-outlet"
import { GROUPS } from "@/components/settings/groups"
import { AppShell } from "@/components/app-shell/app-shell"
import { PageToolbar } from "@/components/app-shell/page-toolbar"
import { LibraryCrumbs, LibraryViewControls } from "@/components/library/library-navigation"
import { ComposerDialog } from "@/components/composer/composer-dialog"
import { GlobalIntake } from "@/components/composer/global-intake"
import { CommandSearch } from "@/components/search/command-search"
import { PwaStatus } from "@/components/pwa-status"
import { Toaster } from "@/components/ui/sonner"
import { useAppStartup } from "@/hooks/use-app-startup"
import { useLibraryControls } from "@/hooks/use-library-controls"
import { useTaskNotifications } from "@/hooks/use-task-notifications"
import { useLibrarySync } from "@/hooks/use-library-sync"
import { AppAccessBoundary } from "@/hooks/use-app-access"
import { useRoute } from "@/lib/router"

export default function App() {
  return (
    <>
      <AppAccessBoundary>
        <AuthenticatedApp />
      </AppAccessBoundary>
      <PwaStatus />
      <Toaster />
    </>
  )
}

function AuthenticatedApp() {
  const route = useRoute()
  const library = useLibraryControls()
  const deferredSearch = useDeferredValue(library.search)

  useAppStartup()
  useTaskNotifications()
  useLibrarySync()

  const showLibraryHeader = route.page === "files"
  const mobileDetail = route.page === "result" || (route.page === "files" && library.view === "split" && !!library.item)
  const toolbar = showLibraryHeader ? <PageToolbar library={library} /> : undefined
  const crumbs = showLibraryHeader ? <LibraryCrumbs /> : route.page === "settings" ? (
    <nav aria-label="设置位置" className="flex min-w-0 items-center gap-2 text-sm">
      <a href="#/settings" className="shrink-0 text-muted-foreground hover:text-foreground">设置</a>
      <span aria-hidden className="text-muted-foreground max-md:hidden">/</span>
      <span aria-current="page" className="truncate font-semibold max-md:hidden">
        {(GROUPS.find((group) => group.id === route.params.group) ?? GROUPS[0]).label}
      </span>
    </nav>
  ) : undefined
  const filters = useMemo(() => ({
    search: deferredSearch,
    media: library.media,
    sources: library.sources,
    statuses: library.statuses,
    duplicates: library.duplicates,
    sort: library.sort,
  }), [deferredSearch, library.duplicates, library.media, library.sort, library.sources, library.statuses])

  return (
    <AppShell activePage={route.page} settingsGroup={route.page === "settings" && Boolean(route.params.group)} mobileDetail={mobileDetail} onMobileBack={library.returnToList} mobileBackLabel={route.page === "files" ? "返回列表" : "返回"} toolbar={toolbar} crumbs={crumbs} trailing={showLibraryHeader ? <LibraryViewControls /> : undefined}>
      <AppOutlet
        route={route}
        library={{ filters, page: library.page, onPageChange: library.setPage }}
      />
      <ComposerDialog />
      <GlobalIntake />
      <CommandSearch />
    </AppShell>
  )
}
