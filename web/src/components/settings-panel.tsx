import { useCallback, useEffect, useRef, useState, type ReactNode } from "react"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { SettingsButton as Button, SettingsSwitch as Switch } from "@/components/settings/read-only-controls"
import { SettingsReadOnly } from "@/components/settings/read-only"
import { useMediaQuery } from "@/hooks/use-media-query"
import { PHONE_SETTINGS_QUERY } from "@/components/settings/device-policy"
import { Input } from "@/components/ui/input"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type BilibiliAuthStatus, type Settings, type TwitterAuthStatus, type XiaohongshuAuthStatus, type YoutubeAccessCheck, type YtdlpStatus } from "@/lib/api"
import { usePreferences } from "@/hooks/use-preferences"
import { systemNotificationsAvailable } from "@/hooks/use-task-notifications"
import { OptionSelect, ProxySetting, SettingRow } from "@/components/settings/setting-controls"
import { MultiDeviceSettings } from "@/components/settings/multi-device"
import { SoftwareUpdates } from "@/components/settings/software-updates"
import { LibraryLocation } from "@/components/settings/library-location"
import { SourceOverview, SourceStatusDot } from "@/components/settings/source-overview"
import { SettingsSaveErrors } from "@/components/settings/save-errors"
import { notifyError } from "@/lib/notify"
import { describeProxy } from "@/lib/proxy"
import { LocalModelSection, ProviderSummary, PurposeModelBindings, RegistrySettings } from "@/components/settings/model-sections"
import { getProviderModels, getProviders, getRuntimeModelBindings } from "@/components/settings/models/registry-utils"
import { BilibiliCard, PlaceholderSection, TwitterCard, XiaohongshuCard, YoutubeCard, ZhihuCard } from "@/components/settings/source-cards"
import { HugeiconsIcon } from "@hugeicons/react"
import {
  ArrowLeft01Icon, ArrowRight01Icon, ComputerIcon, ComputerPhoneSyncIcon, CubeIcon,
  Database01Icon, InformationCircleIcon, Loading03Icon, Moon02Icon, Route01Icon,
  Search01Icon, Settings01Icon, SlidersHorizontalIcon, Sun01Icon, Tick02Icon, UserIcon,
} from "@hugeicons/core-free-icons"
import { NativeConnectionSettings } from "@/components/native-connection"
import { OfflineSyncStatus } from "@/components/offline-sync-status"
import { usePlatform } from "@/platform/use-platform"
import { getThemePreference, setThemePreference, type ThemePreference } from "@/lib/theme"
import { useAppAccess } from "@/hooks/use-app-access-context"
import { mediaPolicies } from "@/lib/media-retention"
import { subtitleMode, workflowDefaults, workflowForServer } from "@/lib/workflow"
import { WorkflowControls } from "@/components/workflow-controls"
import { buildHash, navigate, useRoute } from "@/lib/router"

import { GROUPS, isGroupId, type GroupId, type SectionDef } from "@/components/settings/groups"

const groupIcons = {
  general: Settings01Icon,
  pipeline: Route01Icon,
  providers: CubeIcon,
  sources: UserIcon,
  storage: Database01Icon,
  devices: ComputerPhoneSyncIcon,
  advanced: SlidersHorizontalIcon,
  system: InformationCircleIcon,
}

export function SettingsPanel() {
  const platform = usePlatform()
  const { online, capabilities, refresh } = useAppAccess()
  const workflowVersion = capabilities?.workflow_version
  const [settings, setSettings] = useState<Settings | null>(null)
  const latestSettings = useRef<Settings | null>(null)
  const settingsWrites = useRef<Promise<unknown>>(Promise.resolve())
  const applySettings = useCallback((value: Settings) => {
    latestSettings.current = value
    setSettings(value)
  }, [])
  const [saving, setSaving] = useState<Record<string, boolean>>({})
  const [saved, setSaved] = useState<Record<string, boolean>>({})
  const [saveErrors, setSaveErrors] = useState<Record<string, string>>({})
  const [loadError, setLoadError] = useState<string | null>(null)
  const [apiTokenInput, setApiTokenInput] = useState("")
  const [authenticating, setAuthenticating] = useState(false)
  const [themePreference, setThemePreferenceState] = useState<ThemePreference>(getThemePreference)
  const { prefs, update: updatePrefs } = usePreferences()
  const [notificationPermission, setNotificationPermission] = useState<NotificationPermission | "unsupported">(
    () => (systemNotificationsAvailable() ? Notification.permission : "unsupported"),
  )
  const route = useRoute()
  // The group lives in the link, so it can be opened directly and survives a reload.
  const activeGroupId: GroupId = isGroupId(route.params.group) ? route.params.group : "general"
  const [sectionLocation, setSectionLocation] = useState<{ route: typeof route; sectionId: string } | null>(null)
  const activeSection = sectionLocation?.route === route ? sectionLocation.sectionId : null
  const [query, setQuery] = useState("")
  const [pendingJump, setPendingJump] = useState<string | null>(null)
  const [flashSection, setFlashSection] = useState<string | null>(null)
  const narrow = useMediaQuery("(width < 768px)")
  const phone = useMediaQuery(PHONE_SETTINGS_QUERY)
  const onlyMobile = platform.isNative || phone
  const torchPending = !capabilities?.compute_capabilities || capabilities.compute_capabilities.torch_checked === false
  useEffect(() => {
    // A task may have verified the runtimes since the app first connected.
    if (online && !onlyMobile && activeGroupId === "pipeline" && torchPending) void refresh()
  }, [activeGroupId, online, onlyMobile, refresh, torchPending])

  const scrollRef = useRef<HTMLDivElement>(null)
  const stickyRef = useRef<HTMLDivElement>(null)
  const anchorNav = useRef<HTMLElement>(null)
  const selectedAnchor = useRef<{ groupId: GroupId; sectionId: string } | null>(null)
  const [uvrDetecting, setUvrDetecting] = useState(false)
  const [uvrDetection, setUvrDetection] = useState<string | null>(null)
  const [ytdlpStatus, setYtdlpStatus] = useState<YtdlpStatus | null>(null)
  const [ytdlpUpdating, setYtdlpUpdating] = useState(false)
  const [ytdlpMessage, setYtdlpMessage] = useState<string | null>(null)

  // Bilibili auth status (needed for sidebar dot indicator)
  const [youtubeCheck, setYoutubeCheck] = useState<{ key: string; result: YoutubeAccessCheck | null } | null>(null)
  const [biliStatus, setBiliStatus] = useState<BilibiliAuthStatus | null>(null)
  const [twitterStatus, setTwitterStatus] = useState<TwitterAuthStatus | null>(null)
  const [xiaohongshuStatus, setXiaohongshuStatus] = useState<XiaohongshuAuthStatus | null>(null)
  useEffect(() => {
    if (route.page === "settings" && route.params.group !== undefined && !isGroupId(route.params.group)) {
      navigate("#/settings", { replace: true })
    }
  }, [route])

  useEffect(() => {
    selectedAnchor.current = null
    if (scrollRef.current) scrollRef.current.scrollTop = 0
  }, [activeGroupId])

  useEffect(() => {
    const nav = anchorNav.current
    const active = nav?.querySelector('[aria-current="location"]')
    if (!nav || !active) return
    const outer = nav.getBoundingClientRect()
    const inner = active.getBoundingClientRect()
    if (inner.left < outer.left) nav.scrollLeft -= outer.left - inner.left
    if (inner.right > outer.right) nav.scrollLeft += inner.right - outer.right
  }, [activeSection, activeGroupId, narrow, query])

  const loadSettings = useCallback(async () => {
    if (!online) return false
    try {
      const loaded = await api.settings.get()
      applySettings(loaded)
      setLoadError(null)
      return true
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error))
      return false
    }
  }, [online, applySettings])

  const loadYtdlpStatus = useCallback(async () => {
    if (!online) return
    try {
      const status = await api.settings.ytdlpStatus()
      setYtdlpStatus(status)
    } catch (error) {
      setYtdlpMessage(error instanceof Error ? error.message : String(error))
    }
  }, [online])

  useEffect(() => {
    if (!online) return
    void loadSettings()
    void loadYtdlpStatus()
    void api.twitter.status().then(setTwitterStatus).catch(() => {})
    void api.xiaohongshu.status().then(setXiaohongshuStatus).catch(() => {})
    api.bilibili.status()
      .then(setBiliStatus)
      .catch(() => setBiliStatus({ logged_in: false, message: "无法连接后端" }))
  }, [online, loadSettings, loadYtdlpStatus])

  const unlockSettings = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setAuthenticating(true)
    try {
      await api.auth.unlock(apiTokenInput)
      await loadSettings()
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error))
    } finally {
      setAuthenticating(false)
    }
  }

  const updateSettings = useCallback(
    (change: (current: Settings) => Record<string, unknown>) => {
      const write = settingsWrites.current.then(async () => {
        if (!latestSettings.current) return false
        const updates = change(latestSettings.current)
        if (workflowVersion === 1 && updates.pipeline_workflow) {
          updates.pipeline_workflow = workflowForServer(updates.pipeline_workflow as NonNullable<Settings["pipeline_workflow"]>, workflowVersion)
        }
        const keys = Object.keys(updates)
        setSaving((s) => keys.reduce((acc, key) => ({ ...acc, [key]: true }), s))
        try {
          const updated = await api.settings.patch(updates)
          applySettings(updated)
          if ("ytdlp_auto_update" in updates) {
            setYtdlpStatus((status) => (
              status ? { ...status, auto_update: Boolean(updates.ytdlp_auto_update) } : status
            ))
          }
          setSaveErrors((errors) => {
            const next = { ...errors }
            for (const key of keys) delete next[key]
            return next
          })
          setSaved((s) => keys.reduce((acc, key) => ({ ...acc, [key]: true }), s))
          setTimeout(() => {
            setSaved((s) => keys.reduce((acc, key) => ({ ...acc, [key]: false }), s))
          }, 1500)
          return true
        } catch (e) {
          const message = e instanceof Error ? e.message : String(e)
          // Fields show this next to themselves; the toast covers switches and selects.
          setSaveErrors((errors) => keys.reduce((acc, key) => ({ ...acc, [key]: message }), errors))
          notifyError("设置没保存上", e)
          return false
        } finally {
          setSaving((s) => keys.reduce((acc, key) => ({ ...acc, [key]: false }), s))
        }
      })
      settingsWrites.current = write.catch(() => {})
      return write
    },
    [applySettings, workflowVersion],
  )

  const updateSetting = useCallback(
    async (key: string, value: unknown) => { await updateSettings(() => ({ [key]: value })) },
    [updateSettings],
  )

  // The library dialog shows its own errors, so this one lets them through.
  const switchLibrary = useCallback(async (path: string) => {
    const write = settingsWrites.current.then(async () => {
      applySettings(await api.settings.patch({ data_root: path }))
    })
    settingsWrites.current = write.catch(() => {})
    await write
  }, [applySettings])

  useEffect(() => {
    const handleThemeChange = (event: Event) => {
      const detail = (event as CustomEvent<{ preference: ThemePreference; dark: boolean }>).detail
      setThemePreferenceState(detail.preference)
    }
    window.addEventListener("mpp:theme-change", handleThemeChange)
    return () => window.removeEventListener("mpp:theme-change", handleThemeChange)
  }, [])

  // Scroll so the section starts right under the sticky group header.
  const jumpTo = useCallback((id: string, behavior: ScrollBehavior = "smooth") => {
    const container = scrollRef.current
    const element = container?.querySelector<HTMLElement>("#settings-" + id)
    if (!container || !element) return
    const location = { groupId: activeGroupId, sectionId: id }
    selectedAnchor.current = location
    setSectionLocation({ route, sectionId: id })
    const offset = element.getBoundingClientRect().top - container.getBoundingClientRect().top
    const top = container.scrollTop + offset - (stickyRef.current?.offsetHeight ?? 0) - 16
    const motion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "instant" : behavior
    if (typeof container.scrollTo === "function") container.scrollTo({ top, behavior: motion })
    else container.scrollTop = top
  }, [activeGroupId, route])

  // Only scroll to known sections, including links opened directly or after reload.
  const requestedSection = route.params.section
  const loaded = Boolean(settings)
  useEffect(() => {
    if (!loaded || !requestedSection || query) return
    const group = GROUPS.find((entry) => entry.id === activeGroupId)
    if (!group?.sections.some((entry) => entry.id === requestedSection)) return
    const frame = requestAnimationFrame(() => jumpTo(requestedSection, "auto"))
    return () => cancelAnimationFrame(frame)
  }, [activeGroupId, requestedSection, jumpTo, loaded, query])

  const openSection = (id: string) => {
    if (route.page === "settings" && route.params.section !== id) {
      navigate(buildHash("settings", { ...route.params, section: id }), { replace: true })
    } else {
      jumpTo(id)
    }
  }

  useEffect(() => {
    if (!pendingJump) return
    const target = pendingJump
    const frame = requestAnimationFrame(() => {
      jumpTo(target, "auto")
      setFlashSection(target)
      setPendingJump(null)
    })
    return () => cancelAnimationFrame(frame)
  }, [jumpTo, pendingJump])

  useEffect(() => {
    if (!flashSection) return
    // Sections above it may still be loading (account status, platform options) and grow.
    const settle = window.setTimeout(() => {
      if (selectedAnchor.current?.groupId === activeGroupId && selectedAnchor.current.sectionId === flashSection) {
        jumpTo(flashSection, "auto")
      }
    }, 800)
    const timer = window.setTimeout(() => setFlashSection(null), 1600)
    return () => {
      window.clearTimeout(settle)
      window.clearTimeout(timer)
    }
  }, [activeGroupId, flashSection, jumpTo])

  const updateTheme = (value: string) => {
    setThemePreference(value as ThemePreference)
  }

  if (platform.isNative && !online) {
    return (
      <div className="h-full min-h-0 mx-auto w-full max-w-[55rem] space-y-4 overflow-y-auto pr-1">
        <NativeConnectionSettings />
        <OfflineSyncStatus />
        <Card>
          <CardHeader className="pb-3"><CardTitle className="text-base">外观</CardTitle></CardHeader>
          <CardContent>
            <RadioGroup value={themePreference} onValueChange={updateTheme} className="grid grid-cols-3 gap-2">
              <Label className="flex min-h-11 items-center gap-2 rounded-md border px-3"><RadioGroupItem value="system" />跟随系统</Label>
              <Label className="flex min-h-11 items-center gap-2 rounded-md border px-3"><RadioGroupItem value="light" />浅色</Label>
              <Label className="flex min-h-11 items-center gap-2 rounded-md border px-3"><RadioGroupItem value="dark" />深色</Label>
            </RadioGroup>
          </CardContent>
        </Card>
      </div>
    )
  }

  if (!settings && !loadError) {
    return <p role="status" className="p-6 text-sm text-muted-foreground">{online ? "正在加载设置…" : "连接后端后可查看设置。"}</p>
  }

  if (!settings) {
    return (
      <div className="flex min-h-[320px] items-center justify-center px-4">
        <Card className="w-full max-w-md">
          <CardHeader className="pb-3">
            <CardTitle className="text-base">API Token</CardTitle>
          </CardHeader>
          <CardContent>
            <form className="space-y-3" onSubmit={unlockSettings}>
              {loadError && (
                <p className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                  {loadError}
                </p>
              )}
              <div className="space-y-2">
                <Label htmlFor="settings-api-token">访问令牌</Label>
                <Input
                  id="settings-api-token"
                  type="password"
                  value={apiTokenInput}
                  onChange={(event) => setApiTokenInput(event.target.value)}
                  autoComplete="current-password"
                  placeholder="输入服务器 API Token…"
                />
              </div>
              <Button type="button" variant="outline" className="w-full" onClick={() => void loadSettings()}>重新加载</Button>
              <Button type="submit" className="w-full" disabled={authenticating}>
                {authenticating ? "验证中..." : "进入设置"}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    )
  }

  const detectLocalUvr = async () => {
    setUvrDetecting(true)
    try {
      const result = await api.settings.detectLocalUvr()
      if (result.found && result.path) {
        await updateSetting("uvr_model_dir", result.path)
        if (result.models.length > 0 && !result.models.includes(String(settings?.uvr_model ?? ""))) {
          await updateSetting("uvr_model", result.models[0])
        }
        setUvrDetection(`已找到：${result.path}`)
      } else {
        setUvrDetection("未找到本机 UVR 模型目录")
      }
    } catch (e) {
      setUvrDetection(e instanceof Error ? e.message : String(e))
    } finally {
      setUvrDetecting(false)
    }
  }

  const reloadAfterBackendRestart = () => {
    window.setTimeout(() => {
      let attempts = 0
      const timer = window.setInterval(() => {
        attempts += 1
        fetch("/health", { cache: "no-store" })
          .then((response) => {
            if (!response.ok) return
            window.clearInterval(timer)
            window.location.reload()
          })
          .catch(() => {})
        if (attempts >= 30) window.clearInterval(timer)
      }, 1000)
    }, 2500)
  }

  const upgradeYtdlp = async () => {
    setYtdlpUpdating(true)
    setYtdlpMessage(null)
    try {
      const result = await api.settings.upgradeYtdlp()
      if (!result.ok) {
        setYtdlpMessage(result.output || "yt-dlp 更新失败")
        return
      }
      const restartingNow = Boolean(result.restart_scheduled) && !result.restart_after_tasks
      const after = !result.restart_scheduled
        ? "，当前环境已更新"
        : restartingNow
          ? "，后端正在重启"
          : "。还有任务在处理，后端会在它们结束后自动重启"
      setYtdlpMessage(`yt-dlp ${result.old ?? "unknown"} -> ${result.new ?? "unknown"}${after}`)
      setYtdlpStatus((status) => (
        status ? { ...status, installed: result.new, latest: result.new, is_stale: false, check_error: null } : status
      ))
      // A restart that waits for tasks may be hours away; reloading now would only drop this message.
      if (restartingNow) reloadAfterBackendRestart()
    } catch (error) {
      setYtdlpMessage(error instanceof Error ? error.message : String(error))
    } finally {
      setYtdlpUpdating(false)
    }
  }

  const visibleLlmProvider = ["local", "deepseek", "custom", "anthropic", "openai"].includes(settings.llm_provider)
    ? settings.llm_provider
    : "deepseek"

  const localModelProps = {
    settings,
    updateSetting,
    saving,
    saved,
    detectLocalUvr,
    uvrDetecting,
    uvrDetection,
  }
  const youtubeKey = JSON.stringify([settings.youtube_cookies_browser, settings.youtube_cookies_file, settings.youtube_proxy, settings.network_proxy])
  const youtubeStatus = youtubeCheck?.key === youtubeKey ? youtubeCheck.result : null
  const sourceProps = { settings, updateSetting, saving, saved }
  const providers = getProviders(settings)
  const embedding = getRuntimeModelBindings(settings).embedding
  const independentEmbedding = !embedding?.provider_id || embedding.provider_id === "custom-embedding-default"
  const embeddingProvider = providers.find((provider) => provider.id === embedding?.provider_id)
  const embeddingModel = embeddingProvider && getProviderModels(embeddingProvider)
    .find((model) => model.model_id === embedding?.model_id)

  const sectionContent = (id: string): ReactNode => {
    switch (id) {
      case "software-updates":
        return <SoftwareUpdates mobile={onlyMobile} />
      case "multi-device":
        return <MultiDeviceSettings {...sourceProps} mobile={onlyMobile} />
      case "appearance":
        return (
          <>
            <h3 className="mb-0 border-b pb-2.5 text-base font-semibold">外观与启动</h3>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b py-3">
              <span id="theme-label" className="text-sm font-medium">主题</span>
              <RadioGroup value={themePreference} onValueChange={updateTheme} aria-labelledby="theme-label"
                className="flex w-fit gap-0 rounded-md border">
                {([
                  ["system", "跟随系统", ComputerIcon],
                  ["light", "浅色", Sun01Icon],
                  ["dark", "深色", Moon02Icon],
                ] as const).map(([value, label, icon]) => (
                  <Label key={value}
                    className="relative flex min-h-10 cursor-pointer items-center justify-center gap-2 border-l px-2.5 text-sm first:rounded-l-md first:border-l-0 last:rounded-r-md hover:bg-muted has-[:focus-visible]:z-10 has-[:focus-visible]:ring-2 has-[[data-state=checked]]:bg-primary/10 has-[[data-state=checked]]:text-primary has-[[data-state=checked]]:ring-1 has-[[data-state=checked]]:ring-primary/50 md:min-h-8 md:min-w-24 md:px-4">
                    <RadioGroupItem value={value} className="sr-only" />
                    <HugeiconsIcon icon={icon} className="size-4" />
                    {label}
                  </Label>
                ))}
              </RadioGroup>
            </div>
          </>
        )
      case "startup":
        return (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b py-3">
            <Label htmlFor="startup-page">启动页面</Label>
            <Select value={prefs.startupPage} onValueChange={(value) => updatePrefs({ startupPage: value as "files" | "last" })}>
              <SelectTrigger id="startup-page" className="h-10 w-48 md:h-8 md:w-64"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="files">文件列表</SelectItem>
                <SelectItem value="last">上次打开的归档</SelectItem>
              </SelectContent>
            </Select>
          </div>
        )
      case "playback":
        return (
          <>
            <h3 className="mt-7 border-b pb-2.5 text-base font-semibold">播放与通知</h3>
            <div className="flex items-center justify-between gap-4 border-b py-3.5">
              <div>
                <Label htmlFor="video-loop">循环播放</Label>
                <p className="mt-1 text-[13px] text-muted-foreground">在详情页自动循环播放音视频。</p>
              </div>
              <Switch id="video-loop" checked={Boolean(prefs.videoLoop)} onCheckedChange={(value) => updatePrefs({ videoLoop: value })} />
            </div>
          </>
        )
      case "intake":
        return (
          <>
            <div className="flex items-center justify-between gap-4 border-b py-3.5">
              <div>
                <Label htmlFor="clipboard-detect">识别剪贴板里的链接</Label>
                <p className="mt-1 text-[13px] text-muted-foreground">切回 MPP 时，提示处理新链接。浏览器会请求剪贴板权限。</p>
              </div>
              <Switch id="clipboard-detect" checked={prefs.clipboardDetect !== false}
                onCheckedChange={(value) => updatePrefs({ clipboardDetect: value })} />
            </div>
            <div className="flex items-center justify-between gap-4 border-b py-3.5">
              <div>
                <Label htmlFor="task-notifications">完成或失败时通知</Label>
                <p className="mt-1 text-[13px] text-muted-foreground">
                  {notificationPermission === "denied" ? "仅在 MPP 内提示。可在浏览器的网站设置中允许系统通知。"
                    : notificationPermission === "unsupported" ? "在 MPP 内提示任务结果。" : "在后台处理时发送系统通知。"}
                </p>
              </div>
              <Switch id="task-notifications" checked={prefs.taskNotifications !== false}
                onCheckedChange={(value) => {
                  updatePrefs({ taskNotifications: value })
                  if (value && notificationPermission === "default") {
                    void Notification.requestPermission().then(setNotificationPermission)
                  }
                }} />
            </div>
          </>
        )
      case "workflow":
        return <Card>
          <CardHeader>
            <CardTitle>默认流程</CardTitle>
            <p className="text-sm text-muted-foreground">仅影响之后提交的任务。已排队的任务保留提交时的流程。</p>
          </CardHeader>
          <CardContent>
            <WorkflowControls value={workflowDefaults(settings)} mode={subtitleMode(settings)} version={workflowVersion}
              disabled={saving.pipeline_workflow || saving.force_asr || saving.subtitle_text_only}
              onModeChange={(mode) => { void updateSettings(() => ({
                force_asr: mode === "asr", ...(workflowVersion === 1 ? {} : { subtitle_text_only: mode === "text" }),
              })) }}
              onChange={(value) => { void updateSetting("pipeline_workflow", value) }} />
            {saveErrors.force_asr && <p role="alert" className="mt-2 text-sm text-destructive">{saveErrors.force_asr}</p>}
            {saveErrors.pipeline_workflow && <p role="alert" className="mt-2 text-sm text-destructive">{saveErrors.pipeline_workflow}</p>}
          </CardContent>
        </Card>
      case "audio-flow":
        return <LocalModelSection id="audio-flow" {...localModelProps} />
      case "uvr":
        return <LocalModelSection id="uvr" {...localModelProps} />
      case "asr":
        return <LocalModelSection id="sherpa-asr" {...localModelProps} />
      case "models":
        return <PurposeModelBindings settings={settings} updateSetting={updateSetting} updateSettings={updateSettings} />
      case "local-llm":
        return <LocalModelSection id="local-llm" {...localModelProps} />
      case "inference":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">推理模式</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <Label>半重叠推理</Label>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    开启：下载与 GPU 步骤并行（更快）。关闭：串行执行（显存更省）。
                    建议 32 GB+ 显存开启，16 GB 及以下关闭。
                  </p>
                </div>
                <Switch
                  checked={Boolean(settings.pipeline_overlap ?? true)}
                  onCheckedChange={(v) => updateSetting("pipeline_overlap", v)}
                />
              </div>
            </CardContent>
          </Card>
        )
      case "knowledge":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">知识库索引</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-xs text-muted-foreground">任务完成后自动索引字幕和摘要。</p>
              <div className="flex items-center justify-between gap-4">
                <Label htmlFor="kb-enabled">自动索引</Label>
                <Switch
                  id="kb-enabled"
                  checked={Boolean(settings.kb_enabled ?? true)}
                  onCheckedChange={(value) => updateSetting("kb_enabled", value)}
                />
              </div>
              <SettingRow
                label="向量维度"
                settingKey="kb_embedding_dim"
                value={String(settings.kb_embedding_dim ?? 1024)}
                onSave={updateSetting}
                saving={saving}
                saved={saved}
                short
              />
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2">
                <p className="min-w-0 wrap-anywhere text-sm">
                  <span className="text-muted-foreground">知识库向量：</span>
                  {independentEmbedding
                    ? `独立嵌入 API · ${String(settings.kb_embedding_model || "qwen3-embedding-0.6b")}`
                    : `${embeddingProvider?.name || embedding?.provider_id} · ${embeddingModel?.display_name || embedding?.model_id}`}
                </p>
                <div className="flex flex-wrap gap-1">
                  <Button type="button" size="sm" variant="ghost" onClick={() => setPendingJump("models")}>查看模型绑定</Button>
                  {!independentEmbedding && (
                    <Button type="button" size="sm" variant="outline"
                      onClick={() => navigate(buildHash("settings", { group: "providers", provider: embedding?.provider_id }))}>
                      打开模型服务商
                    </Button>
                  )}
                </div>
              </div>
              {independentEmbedding && (
                <details className="rounded-md border px-3 py-2">
                  <summary className="cursor-pointer text-sm font-medium">独立嵌入 API 覆盖配置</summary>
                  <div className="mt-3 space-y-3">
                    <p className="text-xs text-muted-foreground">知识库向量使用默认独立连接时，索引读取这里的 OpenAI 兼容 API 配置。绑定服务商模型后，索引使用该服务商的连接。</p>
                    <SettingRow
                      label="API 地址"
                      settingKey="kb_embedding_api_base"
                      value={String(settings.kb_embedding_api_base ?? "")}
                      onSave={updateSetting}
                      saving={saving}
                      saved={saved}
                      placeholder="http://localhost:8080/v1"
                    />
                    <SettingRow
                      label="API Key"
                      settingKey="kb_embedding_api_key"
                      value={String(settings.kb_embedding_api_key ?? "")}
                      onSave={updateSetting}
                      saving={saving}
                      saved={saved}
                      masked
                    />
                    <SettingRow
                      label="模型"
                      settingKey="kb_embedding_model"
                      value={String(settings.kb_embedding_model ?? "qwen3-embedding-0.6b")}
                      onSave={updateSetting}
                      saving={saving}
                      saved={saved}
                    />
                  </div>
                </details>
              )}
            </CardContent>
          </Card>
        )
      case "bilibili":
        return <BilibiliCard {...sourceProps} onAuthChange={setBiliStatus} />
      case "youtube":
        return <YoutubeCard {...sourceProps} updateSettings={updateSettings} result={youtubeStatus}
          setResult={(result) => setYoutubeCheck({ key: youtubeKey, result })} />
      case "twitter":
        return <TwitterCard {...sourceProps} onStatusChange={setTwitterStatus} />
      case "lexfridman":
        return (
          <PlaceholderSection
            title="Lex Fridman Podcast"
            description="粘贴 lexfridman.com 的单集或逐字稿链接。直接读取官方逐字稿，保留章节、说话人和时间戳。无需登录或下载音视频。"
            comingSoon={false}
          />
        )
      case "xiaoyuzhou":
        return (
          <PlaceholderSection
            title="小宇宙"
            description="已支持公开单集页面：提取页面元数据、下载 m4a，并转为本地 ASR 使用的 wav。"
            comingSoon={false}
          />
        )
      case "xiaohongshu":
        return <XiaohongshuCard {...sourceProps} onStatusChange={setXiaohongshuStatus} />
      case "zhihu":
        return <ZhihuCard {...sourceProps} />
      case "library":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">资料库位置</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <LibraryLocation value={String(settings.data_root ?? "")} onSwitch={switchLibrary} />
              <div className="flex items-center gap-3">
                <Label htmlFor="media-retention-policy" className="settings-label">媒体保留</Label>
                <OptionSelect
                  id="media-retention-policy"
                  value={String(settings.media_retention_policy ?? "all")}
                  disabled={saving.media_retention_policy}
                  onValueChange={(value) => void updateSetting("media_retention_policy", value)}
                >
                  {Object.entries(mediaPolicies).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </OptionSelect>
              </div>
              <p className="text-xs text-muted-foreground">用于下次媒体清理预览。文件页右键归档可预览并执行。</p>
            </CardContent>
          </Card>
        )
      case "network":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">网络</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <ProxySetting
                label="代理"
                settingKey="network_proxy"
                value={String(settings.network_proxy ?? "")}
                onSave={updateSetting}
                saving={saving}
                saved={saved}
              />
              <p className="settings-indent text-xs text-muted-foreground">
                {String(settings.youtube_proxy ?? "").trim()
                  ? `YouTube 单独设置了代理（${describeProxy(String(settings.youtube_proxy))}），不跟随这里；可以在「来源与账号 › YouTube」里改回跟随全局。`
                  : "YouTube 默认也用这里的代理，可以在「来源与账号 › YouTube」里单独设置。"}
              </p>
            </CardContent>
          </Card>
        )
      case "queue":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">队列</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex items-center gap-3">
                <Label className="settings-label">并行下载数</Label>
                <OptionSelect
                  aria-label="并行下载数"
                  value={String(settings.max_download_concurrency ?? 2)}
                  onValueChange={(value) => updateSetting("max_download_concurrency", Number(value))}
                >
                  {[1, 2, 3, 4].map((n) => (
                    <option key={n} value={n}>{n}</option>
                  ))}
                </OptionSelect>
                {saved.max_download_concurrency && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>
              <div className="flex items-center gap-3">
                <Label className="settings-label">VLM 并发</Label>
                <OptionSelect
                  aria-label="VLM 并发"
                  value={String(settings.vlm_concurrency ?? 1)}
                  onValueChange={(value) => updateSetting("vlm_concurrency", Number(value))}
                >
                  {[1, 2, 3, 4].map((n) => (
                    <option key={n} value={n}>{n}</option>
                  ))}
                </OptionSelect>
                {saved.vlm_concurrency && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>
              <SettingRow
                label="VLM 超时"
                settingKey="vlm_timeout_sec"
                value={String(settings.vlm_timeout_sec ?? 180)}
                onSave={(key, value) => updateSetting(key, Math.max(30, Number(value) || 180))}
                saving={saving}
                saved={saved}
                placeholder="180"
                unit="秒"
              />
            </CardContent>
          </Card>
        )
      case "ytdlp":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">yt-dlp</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <Label>启动时自动更新</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">每次启动按清华源 → 中科大源 → 系统默认源检查，有新稳定版本时更新。</p>
                </div>
                <Switch
                  checked={Boolean(settings.ytdlp_auto_update ?? true)}
                  onCheckedChange={(v) => updateSetting("ytdlp_auto_update", v)}
                />
              </div>
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <span>当前 {ytdlpStatus?.installed ?? "unknown"}</span>
                <span>最新 {ytdlpStatus?.latest ?? "unknown"}</span>
                {ytdlpStatus?.is_stale && <span className="text-amber-600">可更新</span>}
                {saved.ytdlp_auto_update && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>
              <div className="space-y-1">
                <Button type="button" variant="outline" onClick={upgradeYtdlp} disabled={ytdlpUpdating}>
                  {ytdlpUpdating && <HugeiconsIcon icon={Loading03Icon} className="mr-2 h-4 w-4 animate-spin" />}
                  更新到最新
                </Button>
                <p className="text-xs text-muted-foreground">更新后要重启后端才生效；有任务在处理时，会等它们结束再自动重启。</p>
              </div>
              {ytdlpStatus?.source && <p className="text-xs text-muted-foreground">检查来源：{ytdlpStatus.source}</p>}
              {ytdlpStatus?.check_error && <p className="text-xs text-muted-foreground">{ytdlpStatus.check_error}</p>}
              {ytdlpMessage && <p className="text-xs text-muted-foreground">{ytdlpMessage}</p>}
            </CardContent>
          </Card>
        )
      case "scraping":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">网页抓取</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-xs leading-5 text-muted-foreground">
                网页抓取的兜底服务。通用网页先使用本地 Defuddle，失败后调用 Jina Reader 返回 Markdown。
              </p>
              <div className="flex items-center justify-between">
                <div>
                  <Label>启用 Defuddle</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">本地抽取通用网页正文与元数据。</p>
                </div>
                <Switch
                  checked={Boolean(settings.defuddle_enabled ?? true)}
                  onCheckedChange={(v) => updateSetting("defuddle_enabled", v)}
                />
              </div>
              <div className="flex items-center justify-between">
                <div>
                  <Label>启用 Playwright</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">处理需要浏览器渲染的 X 等动态页面。</p>
                </div>
                <Switch
                  checked={Boolean(settings.playwright_enabled ?? true)}
                  onCheckedChange={(v) => updateSetting("playwright_enabled", v)}
                />
              </div>
              <div className="flex items-center justify-between">
                <div>
                  <Label>启用 Jina Reader</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">用于 Defuddle 抽取失败后的网页正文解析。</p>
                </div>
                <Switch
                  checked={Boolean(settings.jina_reader_enabled ?? true)}
                  onCheckedChange={(v) => updateSetting("jina_reader_enabled", v)}
                />
              </div>
              <SettingRow
                label="API 地址"
                settingKey="jina_reader_api_base"
                value={String(settings.jina_reader_api_base ?? "https://r.jina.ai")}
                onSave={updateSetting}
                saving={saving}
                saved={saved}
                placeholder="https://r.jina.ai"
              />
              <SettingRow
                label="API Key"
                settingKey="jina_reader_api_key"
                value={String(settings.jina_reader_api_key ?? "")}
                onSave={updateSetting}
                saving={saving}
                saved={saved}
                masked
                placeholder="可选 Bearer Token"
              />
              <SettingRow
                label="超时秒数"
                settingKey="web_scrape_timeout_sec"
                value={String(settings.web_scrape_timeout_sec ?? 30)}
                onSave={(key, value) => updateSetting(key, Number(value) || 30)}
                saving={saving}
                saved={saved}
                placeholder="30"
                unit="秒"
              />
              <div className="flex items-center justify-between">
                <div>
                  <Label>绕过缓存</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">需要实时刷新网页时打开。</p>
                </div>
                <Switch
                  checked={Boolean(settings.jina_reader_bypass_cache ?? false)}
                  onCheckedChange={(v) => updateSetting("jina_reader_bypass_cache", v)}
                />
              </div>
            </CardContent>
          </Card>
        )
      case "access":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">访问控制</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <SettingRow
                label="API Token"
                settingKey="api_token"
                value={String(settings.api_token ?? "")}
                onSave={updateSetting}
                saving={saving}
                saved={saved}
                masked
                placeholder="留空则不启用"
              />
              <div className="flex items-center justify-between gap-4">
                <div>
                  <Label>远程文件系统</Label>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    允许远程浏览服务器目录、提交本地路径并打开系统文件夹。
                  </p>
                </div>
                <Switch
                  checked={Boolean(settings.allow_remote_filesystem)}
                  onCheckedChange={(value) => updateSetting("allow_remote_filesystem", value)}
                />
              </div>
            </CardContent>
          </Card>
        )
      case "logs":
        return (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">日志</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex items-center justify-between gap-4">
                <p className="text-sm text-muted-foreground">后端的完整日志和最近的错误在「后端」页查看。</p>
                <Button type="button" variant="outline" size="sm" onClick={() => navigate("#/backend?tab=logs")}>
                  打开日志
                </Button>
              </div>
            </CardContent>
          </Card>
        )
      default:
        return null
    }
  }

  // Phones and the Android app change only what makes sense there; the rest they can read.
  const readOnly = (section: SectionDef) => onlyMobile && !section.mobile
  const groups = GROUPS
  const activeGroup = groups.find((group) => group.id === activeGroupId) ?? groups[0]
  const sections = activeGroup.sections
  const needle = query.trim().toLowerCase()
  // A phone opens settings on the list of groups, and a group on a page of its own.
  const phoneList = narrow && !isGroupId(route.params.group) && !needle

  const selectGroup = (id: GroupId) => {
    setQuery("")
    if (activeGroup.id !== id) setFlashSection(null)
    navigate(buildHash("settings", { group: narrow || id !== "general" ? id : null }), { replace: !narrow || isGroupId(route.params.group) })
  }

  const backToList = () => {
    setQuery("")
    setFlashSection(null)
    navigate("#/settings", { replace: true })
  }

  const providerNames = providers.flatMap((provider) => [
    provider.name,
    provider.id,
    ...getProviderModels(provider).flatMap((model) => [model.display_name, model.model_id]),
  ]).join(" ")
  const terms = needle.split(/\s+/)
  const results = needle
    ? groups.flatMap((group) => group.sections
      .filter((section) => {
        const text = [group.label, section.title, section.keywords, section.id === "providers" ? providerNames : ""].join(" ").toLowerCase()
        return terms.every((term) => text.includes(term))
      })
      .map((section) => ({ group, section })))
    : []

  const openResult = (groupId: GroupId, sectionId: string) => {
    setQuery("")
    if (groupId === "providers") {
      selectGroup(groupId)
      return
    }
    navigate(buildHash("settings", { group: groupId, section: sectionId }), { replace: !narrow || isGroupId(route.params.group) })
    setPendingJump(sectionId)
  }

  const releaseAnchor = () => {
    selectedAnchor.current = null
  }

  const followScroll = () => {
    const container = scrollRef.current
    if (!container || selectedAnchor.current?.groupId === activeGroupId) return
    const maxScroll = container.scrollHeight - container.clientHeight
    const atEnd = maxScroll > 8 && container.scrollTop >= maxScroll - 8
    const reached = container.getBoundingClientRect().top + (stickyRef.current?.offsetHeight ?? 0) + 24
    const section = atEnd ? sections.at(-1) : sections.findLast((entry) => {
      const element = container.querySelector("#settings-" + entry.id)
      return element && element.getBoundingClientRect().top <= reached
    })
    setSectionLocation({ route, sectionId: section?.id ?? sections[0].id })
  }

  const searchBox = (id: string) => (
    <div className="relative min-w-0 flex-1">
      <HugeiconsIcon icon={Search01Icon} className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <Input
        id={id}
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") setQuery("")
          if (event.key === "Enter" && results[0]) openResult(results[0].group.id, results[0].section.id)
        }}
        placeholder="搜索设置…"
        autoComplete="off"
        aria-label="搜索设置"
        className="h-10 pl-8 text-sm md:h-8"
      />
    </div>
  )

  return (
    <SettingsSaveErrors.Provider value={saveErrors}>
    <div className="h-full min-h-0 w-full">
      <div className="flex h-full min-h-0 flex-col gap-2 md:gap-3 lg:flex-row lg:gap-8">
        {narrow ? (
          <div className={phoneList ? "min-h-0 overflow-y-auto" : "shrink-0"}>
            <div className="flex items-center gap-2">
              {isGroupId(route.params.group) && (
                <Button type="button" variant="ghost" onClick={backToList} className="-ml-2 h-9 shrink-0 gap-1 px-2">
                  <HugeiconsIcon icon={ArrowLeft01Icon} className="size-4" />
                  全部设置
                </Button>
              )}
              {searchBox("settings-search-mobile")}
            </div>
            {phoneList && (
              <ul aria-label="设置分组" className="mt-3 divide-y rounded-lg border">
                {groups.map((group) => (
                  <li key={group.id}>
                    <button
                      type="button"
                      onClick={() => selectGroup(group.id)}
                      className="flex min-h-14 w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-muted"
                    >
                      <HugeiconsIcon icon={groupIcons[group.id]} className="size-5 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium">{group.label}</span>
                        <span className="block truncate text-xs text-muted-foreground">{group.description}</span>
                      </span>
                      {group.id === "sources" && <SourceStatusDot settings={settings} youtube={youtubeStatus} bilibili={biliStatus} twitter={twitterStatus} xiaohongshu={xiaohongshuStatus} />}
                      <HugeiconsIcon icon={ArrowRight01Icon} className="size-4 shrink-0 text-muted-foreground" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <div className="shrink-0 lg:hidden">
            {searchBox("settings-search-mobile")}
            <Label htmlFor="settings-category" className="mb-1.5 mt-3 block text-xs text-muted-foreground">
              设置分组
            </Label>
            <Select value={activeGroup.id} onValueChange={(value) => { if (isGroupId(value)) selectGroup(value) }}>
              <SelectTrigger id="settings-category" aria-label="设置分组" className="h-11! w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {groups.map((group) => (
                  <SelectItem key={group.id} value={group.id} className="min-h-11">
                    {group.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}

        <nav
          aria-label="设置分组"
          className="hidden min-h-0 w-[224px] shrink-0 overflow-y-auto border-r py-6 pr-3 lg:block"
        >
          <h1 className="mb-4 px-2 text-lg font-semibold">设置</h1>
          <div className="mb-4 px-1">{searchBox("settings-search")}</div>
          {groups.map((group) => {
            const isActive = activeGroup.id === group.id
            return (
              <button
                key={group.id}
                type="button"
                onClick={() => selectGroup(group.id)}
                aria-current={isActive ? "page" : undefined}
                className={[
                  "flex min-h-10 w-full items-center gap-3 rounded-md px-3 text-left text-sm transition-colors",
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-foreground hover:bg-muted",
                ].join(" ")}
              >
                <HugeiconsIcon icon={groupIcons[group.id]} className="size-[18px] shrink-0" />
                <span className="truncate flex-1">{group.label}</span>
                {group.id === "sources" && <SourceStatusDot settings={settings} youtube={youtubeStatus} bilibili={biliStatus} twitter={twitterStatus} xiaohongshu={xiaohongshuStatus} />}
              </button>
            )
          })}
        </nav>

        <div key={activeGroupId} hidden={phoneList} className="min-h-0 min-w-0 flex-1 overflow-hidden lg:pt-6 [&_[data-slot=card]]:rounded-none [&_[data-slot=card]]:bg-transparent [&_[data-slot=card]]:py-0 [&_[data-slot=card]]:ring-0 [&_[data-slot=card]]:border-b [&_[data-slot=card]]:border-border/70 [&_[data-slot=card]]:pb-4 [&_[data-slot=card-header]]:px-0 [&_[data-slot=card-header]]:pb-1.5 [&_[data-slot=card-content]]:px-0">
          {needle ? (
            <div className="h-full min-h-0 w-full overflow-y-auto px-1">
              <h2 className="text-lg font-semibold">搜索设置</h2>
              <p className="mt-0.5 text-sm text-muted-foreground">
                {results.length ? `「${query.trim()}」出现在 ${results.length} 处` : `没有和「${query.trim()}」有关的设置`}
              </p>
              <ul aria-label="设置搜索结果" className="mt-3 divide-y rounded-lg border">
                {results.map(({ group, section }) => (
                  <li key={`${group.id}-${section.id}`}>
                    <button
                      type="button"
                      onClick={() => openResult(group.id, section.id)}
                      className="flex w-full items-baseline gap-3 px-3 py-2.5 text-left hover:bg-muted"
                    >
                      <span className="text-sm font-medium">{section.title}</span>
                      {group.label !== section.title && <span className="text-xs text-muted-foreground">{group.label}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : activeGroup.id === "providers" && onlyMobile ? (
            <div className="h-full min-h-0 overflow-y-auto">
              <h2 className="text-lg font-semibold">{activeGroup.label}</h2>
              <p className="mb-3 mt-0.5 text-sm text-muted-foreground">在手机上只能查看，添加和修改服务商请用电脑打开设置。</p>
              <ProviderSummary settings={settings} />
            </div>
          ) : activeGroup.id === "providers" ? (
            <div className="flex h-full min-h-0 flex-col gap-2 overflow-hidden">
              <header className="shrink-0">
                <h2 className="text-lg font-semibold md:text-2xl">{activeGroup.label}</h2>
                <p className="text-sm text-muted-foreground">{activeGroup.description}</p>
              </header>
              <RegistrySettings
                key={route.params.provider}
                preferredProviderId={route.params.provider}
                onModelsSynced={(provider) => {
                  const current = latestSettings.current
                  if (!current) return
                  applySettings({
                    ...current,
                    providers: current.providers?.map((item) => item.id === provider.id ? provider : item),
                  })
                }}
                settings={settings}
                visibleLlmProvider={visibleLlmProvider}
                updateSetting={updateSetting}
                updateSettings={updateSettings}
                saving={saving}
                saved={saved}
              />
            </div>
          ) : (
            <div
              ref={scrollRef}
              onScroll={followScroll}
              onWheel={(event) => { if (event.deltaY && !event.shiftKey) releaseAnchor() }}
              onTouchMove={releaseAnchor}
              onPointerDown={(event) => { if (event.target === event.currentTarget) releaseAnchor() }}
              onKeyDown={(event) => {
                if (event.target instanceof HTMLElement && event.target.closest("input, textarea, select, [role=combobox]")) return
                if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "].includes(event.key)) releaseAnchor()
              }}
              className="h-full min-h-0 w-full overflow-y-auto px-1 pb-5 md:pr-4"
            >
              <div ref={stickyRef} className="sticky top-0 z-10 bg-background pb-1 md:pb-2">
                <h2 className="text-lg font-semibold leading-6 md:text-2xl md:leading-8">{activeGroup.label}</h2>
                {sections.length > 1 && activeGroup.id !== "general" && (
                  <nav ref={anchorNav} aria-label={`${activeGroup.label}的分区`} className="mt-2 flex flex-nowrap gap-1 overflow-x-auto overscroll-x-contain border-b [scrollbar-width:none]">
                    {sections.map((section) => (
                      <button
                        key={section.id}
                        type="button"
                        onClick={() => openSection(section.id)}
                        aria-current={(activeSection ?? sections[0].id) === section.id ? "location" : undefined}
                        className={[
                          "min-h-10 shrink-0 whitespace-nowrap border-b-2 px-2.5 py-1 text-[13px] transition-colors md:min-h-9",
                          (activeSection ?? sections[0].id) === section.id
                            ? "border-primary font-medium text-primary"
                            : "border-transparent text-muted-foreground hover:text-foreground",
                        ].join(" ")}
                      >
                        {section.title}
                      </button>
                    ))}
                  </nav>
                )}
              </div>
              <div className={activeGroup.id === "general" ? "pb-8" : "space-y-4 pb-8"}>
                <div className={activeGroup.id === "general" ? "pb-7" : "space-y-1 pb-1"}>
                  <p className="text-sm text-muted-foreground">{activeGroup.description}</p>
                  {sections.some(readOnly) && (
                    <p className="text-xs text-muted-foreground">
                      {sections.every(readOnly) ? "这一组" : "灰色的部分"}在手机上只能查看，修改请用电脑打开设置。
                    </p>
                  )}
                </div>
                {activeGroup.id === "general" && (
                  <>
                    <NativeConnectionSettings />
                    <OfflineSyncStatus />
                  </>
                )}
                {activeGroup.id === "sources" && (
                  <SourceOverview
                    settings={settings}
                    youtube={youtubeStatus}
                    bilibili={biliStatus}
                    twitter={twitterStatus}
                    xiaohongshu={xiaohongshuStatus}
                    onOpen={(sectionId) => setPendingJump(sectionId)}
                  />
                )}
                {sections.map((section) => (
                  <section
                    key={section.id}
                    id={`settings-${section.id}`}
                    aria-label={section.title}
                    className={[
                      "min-w-0",
                      readOnly(section) ? "opacity-70" : "",
                      flashSection === section.id ? "rounded-md ring-2 ring-primary/40 ring-offset-2 ring-offset-background transition-shadow" : "",
                    ].join(" ")}
                  >
                    <SettingsReadOnly.Provider value={readOnly(section)}>
                      {readOnly(section) && <span className="mb-1 inline-block rounded bg-muted px-1.5 text-xs text-muted-foreground">只读</span>}
                      {sectionContent(section.id)}
                    </SettingsReadOnly.Provider>
                  </section>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
    </SettingsSaveErrors.Provider>
  )
}
