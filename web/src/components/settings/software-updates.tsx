import { useEffect, useSyncExternalStore } from "react"
import { api, getApiClientConfig } from "@/lib/api"
import { getDesktopApp } from "@/lib/desktop-bridge"
import type { UpdateCheckResponse, UpdateDownloadResponse } from "@/lib/software-update"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { SelectSettingRow } from "./models/controls"
import { usePlatform } from "@/platform/use-platform"

type UpdateState =
  | { kind: "idle" }
  | { kind: "checking"; release: UpdateCheckResponse | null }
  | { kind: "ready"; release: UpdateCheckResponse }
  | { kind: "downloading"; release: UpdateCheckResponse }
  | { kind: "downloaded"; release: UpdateCheckResponse; download: UpdateDownloadResponse }
  | { kind: "installing"; release: UpdateCheckResponse; download: UpdateDownloadResponse }
  | { kind: "error"; release: UpdateCheckResponse | null; message: string }

type UpdateSnapshot = { version: string | null; versionError: boolean; state: UpdateState; assetName: string }

function createUpdateStore() {
  let snapshot: UpdateSnapshot = { version: null, versionError: false, state: { kind: "idle" }, assetName: "" }
  let healthInFlight: Promise<void> | null = null
  let checkInFlight: Promise<void> | null = null
  const listeners = new Set<() => void>()
  const publish = (patch: Partial<UpdateSnapshot>) => {
    snapshot = { ...snapshot, ...patch }
    listeners.forEach((listener) => listener())
  }

  const ensureVersion = () => {
    if (snapshot.version || healthInFlight) return
    healthInFlight = api.health().then((health) => {
      if (!snapshot.version) publish({ version: health.version || "未提供版本号", versionError: false })
    }).catch(() => {
      if (!snapshot.version) publish({ versionError: true })
    }).finally(() => { healthInFlight = null })
  }

  const check = () => {
    if (checkInFlight || snapshot.state.kind === "downloading") return checkInFlight
    const release = "release" in snapshot.state ? snapshot.state.release : null
    publish({ state: { kind: "checking", release } })
    checkInFlight = api.updates.check(true).then((result) => {
      publish({
        version: result.current_version,
        versionError: false,
        assetName: result.assets.find((asset) => asset.recommended && asset.name !== "SHA256SUMS.txt")?.name || "",
        state: { kind: "ready", release: result },
      })
    }).catch((error) => {
      publish({ state: { kind: "error", release, message: error instanceof Error ? error.message : "检查更新失败" } })
    }).finally(() => { checkInFlight = null })
    return checkInFlight
  }

  const download = async () => {
    const { state, assetName } = snapshot
    const release = "release" in state ? state.release : null
    if (checkInFlight || !release || !assetName || state.kind === "checking" || state.kind === "downloading") return
    publish({ state: { kind: "downloading", release } })
    try {
      const result = await api.updates.download(assetName)
      publish({ state: { kind: "downloaded", release, download: result } })
    } catch (error) {
      publish({ state: { kind: "error", release, message: error instanceof Error ? error.message : "下载更新失败" } })
    }
  }

  const install = async () => {
    const { state } = snapshot
    if (state.kind !== "downloaded") return
    const bridge = getDesktopApp()
    if (!bridge?.installUpdate) return
    publish({ state: { kind: "installing", release: state.release, download: state.download } })
    try {
      await bridge.installUpdate({ path: state.download.path, sha256: state.download.sha256 })
    } catch (error) {
      publish({
        state: {
          kind: "error",
          release: state.release,
          message: error instanceof Error ? error.message : "启动更新安装失败",
        },
      })
    }
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    getSnapshot: () => snapshot,
    ensureVersion,
    check,
    download,
    install,
    publish,
  }
}

const updateStores = new Map<string, ReturnType<typeof createUpdateStore>>()

function updatesForServer(baseUrl: string) {
  const existing = updateStores.get(baseUrl)
  if (existing) return existing
  const store = createUpdateStore()
  updateStores.set(baseUrl, store)
  return store
}

export function SoftwareUpdates({ mobile }: { mobile: boolean }) {
  const platform = usePlatform()
  const store = updatesForServer(getApiClientConfig().baseUrl)
  const { version, versionError, state, assetName } = useSyncExternalStore(store.subscribe, store.getSnapshot)
  const release = "release" in state ? state.release : null
  const busy = state.kind === "checking" || state.kind === "downloading" || state.kind === "installing"
  const externalDownload = mobile || platform.isNative
  const canInstallInDesktop = Boolean(getDesktopApp()?.installUpdate)

  useEffect(() => { store.ensureVersion() }, [store])

  const openRelease = async (url: string) => {
    try {
      await platform.openExternal(url)
    } catch (error) {
      store.publish({ state: { kind: "error", release, message: error instanceof Error ? error.message : "无法打开 GitHub Release" } })
    }
  }

  const packages = release?.assets.filter((asset) => asset.name !== "SHA256SUMS.txt") ?? []
  return <Card>
    <CardHeader><CardTitle className="text-base" role="heading" aria-level={3}>软件更新</CardTitle></CardHeader>
    <CardContent className="space-y-4">
      <p className="text-sm">当前后端版本：{version ?? (versionError ? "无法读取当前版本" : "读取中")}</p>
      <Button variant="outline" disabled={busy} onClick={() => void store.check()}>{state.kind === "checking" ? "检查中…" : "检查更新"}</Button>
      {state.kind === "error" && <p role="alert" className="text-sm text-destructive">{state.message}</p>}
      {release && <div className="space-y-4">
        <p role="status" className="text-sm">{release.update_available ? `发现新版本：${release.latest_version}` : `当前已是最新版本：${release.current_version}`}</p>
        {release.published_at && <p className="break-all text-xs text-muted-foreground">发布时间：{release.published_at}</p>}
        <div className="space-y-2">
          <h3 className="text-sm font-medium">更新日志</h3>
          <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-md border p-3 font-sans text-sm">{release.notes || "此版本未提供更新日志。"}</pre>
        </div>
        {release.update_available && !externalDownload && packages.length > 0 && <div className="space-y-3">
          <SelectSettingRow label="更新包" value={assetName} disabled={busy}
            onChange={(value) => store.publish({ assetName: value, state: { kind: "ready", release } })}>
            <option value="">请选择更新包</option>
            {packages.map((asset) => <option key={asset.name} value={asset.name}>{asset.recommended ? "推荐 · " : ""}{asset.name}</option>)}
          </SelectSettingRow>
          <p className="text-xs text-muted-foreground">更新包下载至后端所在设备，通过 SHA-256 校验后显示文件路径和安装步骤。</p>
          <Button disabled={busy || !assetName} onClick={() => void store.download()}>{state.kind === "downloading" ? "下载并校验中…" : "下载并校验更新包"}</Button>
        </div>}
        <Button variant="link" asChild><a href={release.release_url} target="_blank" rel="noopener noreferrer" onClick={(event) => {
          event.preventDefault()
          void openRelease(release.release_url)
        }}>前往 GitHub Release 下载</a></Button>
      </div>}
      {(state.kind === "downloaded" || state.kind === "installing") && <div role="status" className="space-y-2 rounded-md border p-3 text-sm">
        <p>更新包已通过 SHA-256 校验。</p>
        <p className="break-all">文件路径：{state.download.path}</p>
        <p className="break-all text-xs text-muted-foreground">SHA-256：{state.download.sha256}</p>
        <p className="whitespace-pre-wrap">{state.download.instructions}</p>
        {canInstallInDesktop && (state.download.asset_name.endsWith("-Setup.exe") || state.download.asset_name.endsWith(".dmg")) && (
          <div className="pt-1">
            <Button disabled={state.kind === "installing"} onClick={() => void store.install()}>
              {state.kind === "installing" ? "正在退出并安装更新…" : "安装更新并重启"}
            </Button>
          </div>
        )}
      </div>}
    </CardContent>
  </Card>
}
