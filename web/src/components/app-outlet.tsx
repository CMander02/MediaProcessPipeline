import { lazy, Suspense } from "react"

import { LibraryPage } from "@/components/pages/library-page"
import { LoadingState, OfflineState } from "@/components/ui/page-state"
import { Button } from "@/components/ui/button"
import { useAppAccess } from "@/hooks/use-app-access-context"
import { isOfflineArchivePath } from "@/repositories/archive-repository"
import type { LibraryFilters } from "@/lib/archive-filters"
import type { Route } from "@/lib/router"

const SubmitPage = lazy(() => import("@/components/pages/submit-page").then((module) => ({ default: module.SubmitPage })))
const BackendPage = lazy(() => import("@/components/pages/backend-page").then((module) => ({ default: module.BackendPage })))
const ResultPageWrapper = lazy(() => import("@/components/pages/result-page-wrapper").then((module) => ({ default: module.ResultPageWrapper })))
const SettingsPage = lazy(() => import("@/components/pages/settings-page").then((module) => ({ default: module.SettingsPage })))

interface AppOutletProps {
  route: Route
  library: {
    filters: LibraryFilters
    page: number
    onPageChange: (page: number) => void
  }
}

export function AppOutlet({ route, library }: AppOutletProps) {
  const { online, checkingConnection, authExpired, editConnection, refresh } = useAppAccess()
  const remoteResult = route.page === "result" && !isOfflineArchivePath(route.resultId ?? "")
  if (!online && (route.page === "submit" || route.page === "backend" || remoteResult)) {
    if (checkingConnection) return <LoadingState title="正在连接服务器" className="h-full" />
    return (
      <OfflineState
        className="h-full"
        title={authExpired ? "访问令牌已失效" : "需要连接服务器"}
        description="文件页仍可阅读已同步的资料。"
        action={<Button className="h-11" onClick={authExpired ? editConnection : () => void refresh()}>
          {authExpired ? "更新令牌" : "重新连接"}
        </Button>}
      />
    )
  }
  return (
    <Suspense fallback={<LoadingState title="正在载入页面" className="h-full" />}>
      {route.page === "files" ? <LibraryPage {...library} /> : null}
      {route.page === "submit" ? <SubmitPage /> : null}
      {route.page === "backend" ? <BackendPage /> : null}
      {route.page === "result" ? <ResultPageWrapper /> : null}
      {route.page === "settings" ? <SettingsPage /> : null}
    </Suspense>
  )
}
