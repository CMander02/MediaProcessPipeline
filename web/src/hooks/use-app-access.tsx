import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"

import { AppShell } from "@/components/app-shell/app-shell"
import { LibraryLoading } from "@/components/library/library-loading"
import { NativeConnectionScreen } from "@/components/native-connection"
import { PHONE_SETTINGS_QUERY } from "@/components/settings/device-policy"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { LoadingState, OfflineState, UnauthorizedState } from "@/components/ui/page-state"
import { AppAccessContext } from "@/hooks/use-app-access-context"
import { api, type AuthStatus, type Capabilities } from "@/lib/api"
import { useRoute } from "@/lib/router"
import { usePlatform } from "@/platform/use-platform"
import type { ServerConnection } from "@/platform"

const OFFLINE_CAPABILITIES: Capabilities = {
  mode: "remote",
  authenticated: false,
  url_submission: false,
  browser_file_upload: false,
  browser_folder_upload: false,
  task_control: false,
  settings: false,
  filesystem_browse: false,
  local_path_submission: false,
  open_local_folder: false,
  archive_mutation: false,
}

export function AppAccessBoundary({ children }: { children: ReactNode }) {
  const route = useRoute()
  const platform = usePlatform()
  const [auth, setAuth] = useState<AuthStatus | null>(null)
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null)
  const [connection, setConnection] = useState<ServerConnection | null>(null)
  const [connectionDown, setConnectionDown] = useState(false)
  const [networkOffline, setNetworkOffline] = useState(false)
  const [editingConnection, setEditingConnection] = useState(false)
  const [unlockToken, setUnlockToken] = useState("")
  const [unlocking, setUnlocking] = useState(false)
  const [unlockError, setUnlockError] = useState<string | null>(null)
  const [offlineArchiveCount, setOfflineArchiveCount] = useState<number | null>(platform.isNative ? null : 0)
  const pending = useRef<{ controller: AbortController; promise: Promise<void> } | null>(null)

  const cancelRefresh = useCallback(() => {
    pending.current?.controller.abort()
    pending.current = null
  }, [])
  const expireAccess = useCallback(() => {
    cancelRefresh()
    setAuth((current) => ({ required: true, authenticated: false, mode: current?.mode ?? "remote" }))
    setCapabilities(null)
    setConnectionDown(false)
  }, [cancelRefresh])
  const refresh = useCallback(() => {
    if (pending.current) return pending.current.promise
    const controller = new AbortController()
    const { signal } = controller
    const timeout = window.setTimeout(() => {
      if (signal.aborted) return
      cancelRefresh()
      setConnectionDown(true)
    }, 12_000)
    signal.addEventListener("abort", () => window.clearTimeout(timeout), { once: true })
    const phone = platform.isNative || window.matchMedia?.(PHONE_SETTINGS_QUERY).matches
    const promise = api.capabilities(signal, !phone)
      .then(async (nextCapabilities) => {
        if (signal.aborted) return
        const { required, authenticated, mode } = nextCapabilities
        // Older daemons don't include the full access status in capabilities.
        const nextAuth = typeof required === "boolean"
          ? { required, authenticated, mode }
          : await api.auth.status(signal)
        if (signal.aborted) return
        setAuth(nextCapabilities.authenticated === false ? { ...nextAuth, authenticated: false } : nextAuth)
        setCapabilities(platform.applyCapabilities(nextCapabilities))
        setConnectionDown(false)
      })
      .catch((error) => {
        if (signal.aborted) return
        if (error?.status === 401) expireAccess()
        else setConnectionDown(true)
      })
      .finally(() => {
        window.clearTimeout(timeout)
        if (pending.current?.controller === controller) pending.current = null
      })
    pending.current = { controller, promise }
    return promise
  }, [cancelRefresh, expireAccess, platform])

  useEffect(() => {
    let active = true
    let configured = false
    let disconnected = false
    let networkChanged = false
    let connectionVersion = 0
    const readConnection = () => {
      const version = ++connectionVersion
      void platform.getConnection().then((nextConnection) => {
        if (!active || version !== connectionVersion) return
        configured = nextConnection.configured
        setConnection(nextConnection)
        if (configured && !disconnected) void refresh()
      })
    }
    const handleOnline = () => {
      networkChanged = true
      disconnected = false
      setNetworkOffline(false)
      if (configured) void refresh()
    }
    const handleOffline = (event?: Event) => {
      // A failed HTTP request is retryable. A disconnected network should
      // wait for the next online/resume event instead of waking every 5 s.
      if (event?.type !== "mpp:offline") {
        networkChanged = true
        disconnected = true
        setNetworkOffline(true)
      }
      cancelRefresh()
      setConnectionDown(true)
    }
    void platform.getNetworkStatus().then((connected) => {
      if (active && !networkChanged && !connected) handleOffline()
    }).catch(() => {})
    readConnection()
    const handleConnectionChange = () => {
      cancelRefresh()
      setAuth(null)
      setCapabilities(null)
      setConnectionDown(disconnected)
      readConnection()
    }
    const handleApiError = (event: Event) => {
      const status = (event as CustomEvent<{ status?: number }>).detail?.status
      if (status === 401) expireAccess()
    }
    let statusVersion = 0
    const handleOfflineLibrary = (event?: Event) => {
      if (!platform.isNative) return
      const version = ++statusVersion
      if (event?.type === "mpp:offline-scope-change") setOfflineArchiveCount(null)
      const detail = (event as CustomEvent<{ archiveCount?: number }> | undefined)?.detail
      if (typeof detail?.archiveCount === "number") setOfflineArchiveCount(detail.archiveCount)
      else void platform.getOfflineSyncStatus().then((status) => {
        if (active && version === statusVersion) setOfflineArchiveCount(status.archiveCount)
      }).catch(() => {
        if (active && version === statusVersion) setOfflineArchiveCount(0)
      })
    }
    handleOfflineLibrary()
    window.addEventListener("online", handleOnline)
    window.addEventListener("offline", handleOffline)
    window.addEventListener("mpp:offline", handleOffline)
    window.addEventListener("mpp:api-error", handleApiError)
    window.addEventListener("mpp:capabilities-change", handleOnline)
    window.addEventListener("mpp:app-resume", handleOnline)
    window.addEventListener("mpp:connection-change", handleConnectionChange)
    window.addEventListener("mpp:offline-scope-change", handleOfflineLibrary)
    window.addEventListener("mpp:offline-sync-change", handleOfflineLibrary)
    window.addEventListener("mpp:offline-library-change", handleOfflineLibrary)
    return () => {
      active = false
      cancelRefresh()
      window.removeEventListener("online", handleOnline)
      window.removeEventListener("offline", handleOffline)
      window.removeEventListener("mpp:offline", handleOffline)
      window.removeEventListener("mpp:api-error", handleApiError)
      window.removeEventListener("mpp:capabilities-change", handleOnline)
      window.removeEventListener("mpp:app-resume", handleOnline)
      window.removeEventListener("mpp:connection-change", handleConnectionChange)
      window.removeEventListener("mpp:offline-scope-change", handleOfflineLibrary)
      window.removeEventListener("mpp:offline-sync-change", handleOfflineLibrary)
      window.removeEventListener("mpp:offline-library-change", handleOfflineLibrary)
    }
  }, [cancelRefresh, expireAccess, platform, refresh])

  // The daemon can still be starting when the page loads (it takes several seconds):
  // keep retrying quietly instead of waiting for a click on 重新连接.
  useEffect(() => {
    if (networkOffline || !connectionDown || !connection?.configured) return
    let attempt = 0
    let timer = 0
    const retry = () => {
      attempt += 1
      void refresh()
      timer = window.setTimeout(retry, Math.min(5000, 1000 * attempt))
    }
    timer = window.setTimeout(retry, 1000)
    return () => window.clearTimeout(timer)
  }, [networkOffline, connectionDown, connection?.configured, refresh])

  const unlock = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setUnlocking(true)
    setUnlockError(null)
    try {
      cancelRefresh()
      const nextAuth = await api.auth.unlock(unlockToken)
      const nextCapabilities = await api.capabilities()
      setAuth(nextAuth)
      setCapabilities(platform.applyCapabilities(nextCapabilities))
      setConnectionDown(false)
      setUnlockToken("")
    } catch (error) {
      setUnlockError(error instanceof Error ? error.message : String(error))
    } finally {
      setUnlocking(false)
    }
  }

  const hasLocalLibrary = platform.isNative && (offlineArchiveCount ?? 0) > 0
  const authExpired = auth?.authenticated === false
  const online = Boolean(!connectionDown && auth?.authenticated && capabilities)
  const checking = !connectionDown && !authExpired && !online
  if (connection && platform.isNative && (!connection.configured || editingConnection || (authExpired && offlineArchiveCount === 0))) {
    return (
      <AppShell activePage={route.page} runtimeControls={false}>
        <NativeConnectionScreen
          serverUrl={connection.serverUrl}
          onConnected={() => setEditingConnection(false)}
          onCancel={editingConnection ? () => setEditingConnection(false) : undefined}
        />
      </AppShell>
    )
  }

  // Keep the reader mounted as a local page is refreshed from the server.
  if (connection?.configured && (online || hasLocalLibrary)) {
    return (
      <AppAccessContext.Provider value={{
        auth: auth ?? { required: true, authenticated: false, mode: "remote" },
        capabilities: online && capabilities ? capabilities : OFFLINE_CAPABILITIES,
        refresh, online, authExpired, checkingConnection: checking,
        editConnection: () => setEditingConnection(true),
      }}>
        {children}
      </AppAccessContext.Provider>
    )
  }

  if (!connection || offlineArchiveCount === null || checking) {
    return (
      <AppShell activePage={route.page} runtimeControls={false}>
        {route.page === "files"
          ? <LibraryLoading title="正在读取文件" />
          : <LoadingState title="正在连接 MPP 服务" className="h-full" />}
      </AppShell>
    )
  }

  if (connectionDown) {
    return (
      <AppShell activePage={route.page} runtimeControls={false}>
        <OfflineState
          title="当前处于离线状态"
          description="正在自动重试。连接恢复后即可读取归档和操作任务。"
          action={(
            <div className="flex gap-2">
              <Button className="h-11" variant="outline" onClick={() => void refresh()}>重新连接</Button>
              {platform.isNative && (
                <Button className="h-11" onClick={() => setEditingConnection(true)}>连接设置</Button>
              )}
            </div>
          )}
          className="h-full"
        />
      </AppShell>
    )
  }

  if (authExpired) {
    return (
      <AppShell activePage={route.page} runtimeControls={false}>
        <UnauthorizedState
          title="输入访问令牌"
          description="服务器已启用访问保护，解锁后可继续使用任务、归档和设置。"
          action={(
            <form className="w-[min(22rem,calc(100vw-3rem))] space-y-2" onSubmit={unlock}>
              <Input
                className="h-11"
                type="password"
                value={unlockToken}
                onChange={(event) => setUnlockToken(event.target.value)}
                autoComplete="current-password"
                aria-label="访问令牌"
                placeholder="输入 API Token"
                required
              />
              {unlockError && <p className="text-sm text-destructive" role="alert">{unlockError}</p>}
              <Button className="h-11 w-full" type="submit" disabled={unlocking}>
                {unlocking ? "正在解锁…" : "解锁"}
              </Button>
            </form>
          )}
          className="h-full"
        />
      </AppShell>
    )
  }

  return null
}
