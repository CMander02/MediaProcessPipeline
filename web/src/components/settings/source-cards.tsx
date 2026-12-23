import { useCallback, useEffect, useState } from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowDown01Icon, ArrowUp01Icon, Loading03Icon, Tick02Icon } from "@hugeicons/core-free-icons"

import { Badge } from "@/components/ui/badge"
import { SettingsButton as Button } from "@/components/settings/read-only-controls"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { SettingsSwitch as Switch } from "@/components/settings/read-only-controls"
import { api, type YoutubeAccessCheck, type BilibiliAuthStatus, type Settings, type TwitterAuthStatus, type XiaohongshuAuthStatus } from "@/lib/api"
import { BilibiliLogin } from "./bilibili-login"
import { OptionSelect, ProxySetting, SettingRow } from "./setting-controls"

function ComingSoonBadge() {
  return (
    <Badge variant="outline" className="text-[10px] px-1.5 py-0">即将</Badge>
  )
}

interface PlaceholderSectionProps {
  title: string
  description: string
  comingSoon?: boolean
}

export function PlaceholderSection({
  title,
  description,
  comingSoon = true,
}: PlaceholderSectionProps) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base flex items-center gap-2">
          {title}
          {comingSoon ? (
            <ComingSoonBadge />
          ) : (
            <Badge variant="outline" className="text-[10px] px-1.5 py-0">已支持</Badge>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">{description}</p>
      </CardContent>
    </Card>
  )
}

interface ZhihuCardProps {
  settings: Settings
  updateSetting: (key: string, value: unknown) => Promise<void>
  saving: Record<string, boolean>
  saved: Record<string, boolean>
}

export function ZhihuCard({ settings, updateSetting, saving, saved }: ZhihuCardProps) {
  const mode = String(settings.zhihu_browser_mode ?? "background")

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base flex items-center gap-2">
          知乎
          <Badge variant="outline" className="text-[10px] px-1.5 py-0">已支持</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        <p className="text-sm text-muted-foreground">
          支持想法和回答链接。知乎反爬较重，优先使用无界面浏览器；回答页被拦截时会自动用真实浏览器兜底。
        </p>

        <div className="flex items-center gap-3">
          <Label className="settings-label">浏览器兜底</Label>
          <OptionSelect aria-label="浏览器兜底" value={mode} onValueChange={(value) => updateSetting("zhihu_browser_mode", value)}>
            <option value="background">后台最小化</option>
            <option value="foreground">前台可见</option>
          </OptionSelect>
          {saving.zhihu_browser_mode && <span className="text-xs text-muted-foreground">保存中</span>}
          {saved.zhihu_browser_mode && (
            <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
          )}
        </div>
      </CardContent>
    </Card>
  )
}

interface YoutubeCheckProps {
  result: YoutubeAccessCheck | null
  setResult: (result: YoutubeAccessCheck | null) => void
}

interface YoutubeCardProps extends YoutubeCheckProps {
  settings: Settings
  updateSettings: (change: (settings: Settings) => Record<string, unknown>) => Promise<boolean>
  updateSetting: (key: string, value: unknown) => Promise<void>
  saving: Record<string, boolean>
  saved: Record<string, boolean>
}

const YOUTUBE_COOKIE_BROWSERS = [
  "chrome",
  "firefox",
  "edge",
  "brave",
  "opera",
  "vivaldi",
  "safari",
]

interface YoutubeCaptions {
  prefer_subtitle: boolean
  allow_translated_subtitles: boolean
  subtitle_languages: string
}

function YoutubeSubtitleSettings() {
  const [config, setConfig] = useState<YoutubeCaptions | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  useEffect(() => {
    let active = true
    void api.platforms.list().then(({ platforms }) => {
      const youtube = platforms.find(({ id }) => id === "youtube")
      if (active) setConfig({
        prefer_subtitle: youtube?.prefer_subtitle ?? true,
        allow_translated_subtitles: youtube?.allow_translated_subtitles ?? true,
        subtitle_languages: youtube?.subtitle_languages ?? "zh,en",
      })
    }).catch(() => { if (active) setError("未能读取 YouTube 字幕设置。") })
    return () => { active = false }
  }, [])
  const save = async (patch: Partial<YoutubeCaptions>) => {
    setSaving(true)
    try {
      await api.platforms.update("youtube", patch)
      setConfig((current) => current ? { ...current, ...patch } : null)
      setError("")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "未能保存字幕设置。")
    } finally {
      setSaving(false)
    }
  }
  return (
    <div className="space-y-3 border-b pb-4">
      {config && <>
        <div className="flex items-center justify-between gap-3">
          <Label htmlFor="youtube-prefer-captions">优先使用 YouTube 字幕</Label>
          <Switch id="youtube-prefer-captions" checked={config.prefer_subtitle} disabled={saving}
            onCheckedChange={(value) => void save({ prefer_subtitle: value })} />
        </div>
        {config.prefer_subtitle && <>
          <div className="flex flex-wrap items-center gap-3">
            <Label className="settings-label">字幕语言顺序</Label>
            <OptionSelect aria-label="字幕语言顺序" value={config.subtitle_languages} disabled={saving}
              onValueChange={(value) => void save({ subtitle_languages: value })}>
              <option value="zh,en">中文优先，其次英文</option>
              <option value="zh">只使用中文</option>
              <option value="en,zh">英文优先，其次中文</option>
              <option value="en">只使用英文</option>
              {!(["zh,en", "zh", "en,zh", "en"].includes(config.subtitle_languages)) &&
                <option value={config.subtitle_languages}>{config.subtitle_languages}</option>}
            </OptionSelect>
          </div>
          <div className="flex items-center justify-between gap-3">
            <Label htmlFor="youtube-translate">接受 YouTube 自动翻译的字幕</Label>
            <Switch id="youtube-translate" checked={config.allow_translated_subtitles} disabled={saving}
              onCheckedChange={(value) => void save({ allow_translated_subtitles: value })} />
          </div>
          <p className="text-xs text-muted-foreground">先按语言选择，同一语言优先用人工字幕。字幕缺失或时间不完整时会改用语音识别。</p>
        </>}
      </>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </div>
  )
}

const YOUTUBE_STATUS = {
  anonymous: "匿名访问",
  recognized: "已识别登录信息",
  missing: "未发现 YouTube 登录信息",
  unreadable: "无法读取，请检查浏览器配置或文件权限",
  file_missing: "执行设备上找不到文件",
  ok: "可读取",
  not_checked: "未检测",
  rate_limited: "请求被限流（HTTP 429）",
  unreachable: "网络不可达或超时",
  verification: "需要在 YouTube 完成验证",
  forbidden: "请求被拒绝（HTTP 403）",
  failed: "读取失败",
  empty: "没有可用的字幕",
}

function YoutubeCheck({ disabled, result, setResult }: YoutubeCheckProps & { disabled: boolean }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const run = async () => {
    setBusy(true)
    setError("")
    setResult(null)
    try {
      setResult(await api.settings.checkYoutube())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "未能完成检测，请检查后端连接。")
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" disabled={disabled || busy} onClick={() => void run()}>
          {busy ? "正在检测…" : "检测 YouTube 访问"}
        </Button>
        <span className="text-xs text-muted-foreground">用公开视频测试一条字幕，不下载音视频。</span>
      </div>
      <div role="status" aria-live="polite" className="space-y-2 text-sm empty:hidden">
        {error && <p className="text-destructive">{error}</p>}
        {result && <>
          <p className="text-xs text-muted-foreground">{result.remote ? "当前服务器" : "本机后端"} · yt-dlp {result.version}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt>登录</dt><dd>{YOUTUBE_STATUS[result.login]}</dd>
            <dt>视频信息</dt><dd>{YOUTUBE_STATUS[result.video]}</dd>
            <dt>字幕下载</dt><dd>{YOUTUBE_STATUS[result.captions]}{result.language && ` · ${result.language}${result.translated ? "（自动翻译）" : ""}`}</dd>
          </dl>
          {(result.video === "verification" || result.captions === "verification") && (
            <div className="space-y-1 rounded-md bg-muted p-3 text-xs leading-5">
              <p>{result.login === "recognized" ? "已读到登录信息，但 YouTube 仍要求人机验证。重复上传同一份 Cookie 无法完成验证。" : "YouTube 要求在浏览器中完成验证。"}</p>
              <p>请在可正常播放的电脑上打开 <a className="underline" href="https://www.youtube.com/" target="_blank" rel="noreferrer">YouTube</a>，手动完成验证。回到该电脑的 MPP 再检测一次。</p>
              {result.remote && <p>服务器不会继承电脑的验证状态。新建任务时可选择已连接的电脑作为执行设备，或上传有权使用的字幕或媒体文件。</p>}
            </div>
          )}
          {(result.captions === "rate_limited" || result.video === "rate_limited") &&
            <p className="text-xs leading-5">请稍后再试。可直接上传已有的 SRT 或 VTT 字幕。若只有字幕受限，任务会尝试下载媒体并转写。</p>}
          {(result.login === "missing" || result.login === "unreadable") &&
            <p className="text-xs leading-5">在运行后端的系统账号下检查浏览器登录。浏览器锁定或加密可能阻止读取，可改选已登录的 Firefox。</p>}
        </>}
      </div>
    </div>
  )
}

export function YoutubeCard({ settings, updateSetting, updateSettings, saving, saved, result, setResult }: YoutubeCardProps) {
  const browser = String(settings.youtube_cookies_browser ?? "")
  const file = String(settings.youtube_cookies_file ?? "")
  const [editingFile, setEditingFile] = useState(false)
  const mode = file || editingFile ? "file" : browser || "anonymous"
  const savingAccess = saving.youtube_cookies_file || saving.youtube_cookies_browser || saving.youtube_proxy
  const saveAccess = async (nextBrowser: string, nextFile: string) => {
    const ok = await updateSettings(() => ({ youtube_cookies_browser: nextBrowser, youtube_cookies_file: nextFile }))
    if (ok) setEditingFile(false)
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">YouTube</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <YoutubeSubtitleSettings />
        <Separator />
        <div className="flex flex-wrap items-center gap-3">
          <Label htmlFor="youtube-login-source" className="settings-label">登录来源</Label>
          <OptionSelect id="youtube-login-source" aria-label="YouTube 登录来源" value={mode} disabled={savingAccess}
            onValueChange={(value) => {
              if (value === "file") setEditingFile(true)
              else void saveAccess(value === "anonymous" ? "" : value, "")
            }}>
            <option value="anonymous">匿名访问</option>
            {YOUTUBE_COOKIE_BROWSERS.map((item) => (
              <option key={item} value={item}>{`浏览器 · ${item[0].toUpperCase()}${item.slice(1)}`}</option>
            ))}
            <option value="file">执行设备上的 cookies.txt</option>
          </OptionSelect>
        </div>
        {mode === "file" && (
          <SettingRow label="Cookie 文件" settingKey="youtube_cookies_file" value={file}
            onSave={async (_, value) => saveAccess("", String(value).trim())} saving={saving} saved={saved}
            placeholder="执行设备上的 Netscape 格式文件路径" />
        )}
        <p className="text-xs leading-5 text-muted-foreground">
          读取的是执行下载的设备上的登录信息。远程服务器无法读取你电脑上的浏览器。
          可以在本机处理后同步归档，或把已有的 SRT、VTT 字幕拖到「新建处理」。
        </p>
        <ProxySetting
          label="代理"
          settingKey="youtube_proxy"
          value={String(settings.youtube_proxy ?? "")}
          inheritFrom={{ where: "存储与网络 › 网络", value: String(settings.network_proxy ?? "") }}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
        />
        <YoutubeCheck key={JSON.stringify([mode, file, settings.youtube_proxy, settings.network_proxy])}
          result={editingFile && !file ? null : result} setResult={setResult}
          disabled={Boolean(savingAccess || (mode === "file" && !file))} />
        <a href="#/settings?group=advanced&section=ytdlp" className="inline-block text-sm text-primary hover:underline">检查 yt-dlp 更新</a>
      </CardContent>
    </Card>
  )
}

interface XiaohongshuCardProps {
  settings: Settings
  updateSetting: (key: string, value: unknown) => Promise<void>
  saving: Record<string, boolean>
  saved: Record<string, boolean>
  /** Called with every status the card reads, for the overview above the cards */
  onStatusChange?: (status: XiaohongshuAuthStatus) => void
}

interface TwitterCardProps {
  settings: Settings
  updateSetting: (key: string, value: unknown) => Promise<void>
  saving: Record<string, boolean>
  saved: Record<string, boolean>
  onStatusChange?: (status: TwitterAuthStatus) => void
}

const XHS_IMAGE_STRATEGIES = [
  {
    id: "browser_interactive",
    label: "浏览器点击采集",
    description: "打开页面，滚动并切换图片后抓取资源",
  },
  {
    id: "browser_request",
    label: "浏览器会话请求",
    description: "使用登录态浏览器上下文请求图片",
  },
  {
    id: "cdn_fallback",
    label: "CDN 原图候选",
    description: "尝试多个小红书图片 CDN 原图地址",
  },
  {
    id: "raw_url",
    label: "页面原始 URL",
    description: "使用页面数据中直接给出的图片地址",
  },
] as const

type XhsImageStrategy = (typeof XHS_IMAGE_STRATEGIES)[number]["id"]

interface XiaohongshuPlatformConfig {
  image_strategy_order: XhsImageStrategy[]
  fail_on_missing_images: boolean
}

function normalizeXhsStrategyOrder(value: unknown): XhsImageStrategy[] {
  const valid = new Set<XhsImageStrategy>(XHS_IMAGE_STRATEGIES.map((item) => item.id))
  const source = Array.isArray(value) ? value : ["raw_url", "cdn_fallback", "browser_request"]
  const order: XhsImageStrategy[] = []
  source.forEach((item) => {
    const id = String(item) as XhsImageStrategy
    if (valid.has(id) && !order.includes(id)) order.push(id)
  })
  XHS_IMAGE_STRATEGIES.forEach((item) => {
    if (!order.includes(item.id)) order.push(item.id)
  })
  return order
}

export function XiaohongshuCard({ settings, updateSetting, saving, saved, onStatusChange }: XiaohongshuCardProps) {
  const [status, setStatusState] = useState<XiaohongshuAuthStatus | null>(null)
  const [platformConfig, setPlatformConfig] = useState<XiaohongshuPlatformConfig | null>(null)
  const [savingOrder, setSavingOrder] = useState(false)
  const [savedOrder, setSavedOrder] = useState(false)
  const [loggingIn, setLoggingIn] = useState(false)

  const setStatus = useCallback((next: XiaohongshuAuthStatus) => {
    setStatusState(next)
    onStatusChange?.(next)
  }, [onStatusChange])

  const refreshStatus = useCallback(() => {
    api.xiaohongshu.status()
      .then(setStatus)
      .catch((error) => {
        setStatus({
          configured_cookie: false,
          storage_state_path: "",
          storage_state_exists: false,
          cookie_count: 0,
          login_cookie: false,
          error: error instanceof Error ? error.message : String(error),
        })
      })
  }, [setStatus])

  useEffect(() => refreshStatus(), [refreshStatus])

  useEffect(() => {
    api.platforms.list()
      .then((result) => {
        const xhs = result.platforms.find((platform) => platform.id === "xiaohongshu")
        setPlatformConfig({
          image_strategy_order: normalizeXhsStrategyOrder(xhs?.image_strategy_order),
          fail_on_missing_images: Boolean(xhs?.fail_on_missing_images ?? true),
        })
      })
      .catch(() => {
        setPlatformConfig({
          image_strategy_order: normalizeXhsStrategyOrder(undefined),
          fail_on_missing_images: true,
        })
      })
  }, [])

  const handleLogin = async () => {
    if (loggingIn) return
    setLoggingIn(true)
    try {
      const next = await api.xiaohongshu.login(180)
      setStatus(next)
    } catch (error) {
      setStatus({
        configured_cookie: false,
        storage_state_path: "",
        storage_state_exists: false,
        cookie_count: 0,
        login_cookie: false,
        ...status,
        error: error instanceof Error ? error.message : String(error),
      })
    } finally {
      setLoggingIn(false)
    }
  }

  const statusLabel = status?.configured_cookie
    ? "Cookie"
    : status?.login_cookie
      ? "已登录"
      : status?.storage_state_exists && (status?.cookie_count ?? 0) > 0
        ? "有会话"
        : "未配置"

  const moveStrategy = async (index: number, delta: -1 | 1) => {
    if (!platformConfig || savingOrder) return
    const nextIndex = index + delta
    if (nextIndex < 0 || nextIndex >= platformConfig.image_strategy_order.length) return
    const nextOrder = [...platformConfig.image_strategy_order]
    const [item] = nextOrder.splice(index, 1)
    nextOrder.splice(nextIndex, 0, item)
    const previous = platformConfig
    setPlatformConfig({ ...platformConfig, image_strategy_order: nextOrder })
    setSavingOrder(true)
    try {
      await api.platforms.update("xiaohongshu", { image_strategy_order: nextOrder })
      setSavedOrder(true)
      setTimeout(() => setSavedOrder(false), 1500)
    } catch {
      setPlatformConfig(previous)
    } finally {
      setSavingOrder(false)
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base flex items-center gap-2">
          小红书
          <Badge variant="outline" className="text-[10px] px-1.5 py-0">{statusLabel}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <SettingRow
          label="Cookie"
          settingKey="xiaohongshu_cookie"
          value={String(settings.xiaohongshu_cookie ?? "")}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
          masked
          placeholder="web_session=...; a1=..."
        />
        <SettingRow
          label="登录态文件"
          settingKey="xiaohongshu_storage_state_path"
          value={String(settings.xiaohongshu_storage_state_path ?? "")}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
          placeholder="留空使用 data/auth/xiaohongshu_storage_state.json"
        />
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>Cookie 数：{status?.cookie_count ?? 0}</span>
          {status?.updated_at && <span>{new Date(status.updated_at).toLocaleString()}</span>}
          {status?.error && <span className="text-destructive">{status.error}</span>}
        </div>
        <div className="flex items-center gap-2">
          <Button type="button" size="sm" onClick={handleLogin} disabled={loggingIn}>
            {loggingIn && <HugeiconsIcon icon={Loading03Icon} className="h-4 w-4 animate-spin" />}
            打开登录
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={refreshStatus}>
            刷新状态
          </Button>
        </div>
        <Separator />
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-xs font-medium text-muted-foreground">图片获取优先级</p>
              <p className="mt-0.5 text-xs text-muted-foreground">从上到下依次尝试，缺图会直接失败。</p>
            </div>
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              {platformConfig?.fail_on_missing_images && (
                <Badge variant="outline" className="px-1.5 py-0 text-[10px]">缺图失败</Badge>
              )}
              {savingOrder && <span>保存中</span>}
              {savedOrder && <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />}
            </div>
          </div>
          <div className="space-y-2">
            {(platformConfig?.image_strategy_order ?? normalizeXhsStrategyOrder(undefined)).map((id, index, order) => {
              const item = XHS_IMAGE_STRATEGIES.find((strategy) => strategy.id === id)
              if (!item) return null
              return (
                <div
                  key={id}
                  className="flex items-center gap-2 rounded-md border border-border/70 bg-background px-2 py-2"
                >
                  <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-medium text-primary">
                    {index + 1}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">{item.label}</div>
                    <div className="truncate text-xs text-muted-foreground">{item.description}</div>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="size-9 md:size-7"
                      aria-label={`${item.label} 上移`}
                      disabled={index === 0 || savingOrder}
                      onClick={() => moveStrategy(index, -1)}
                    >
                      <HugeiconsIcon icon={ArrowUp01Icon} className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="size-9 md:size-7"
                      aria-label={`${item.label} 下移`}
                      disabled={index === order.length - 1 || savingOrder}
                      onClick={() => moveStrategy(index, 1)}
                    >
                      <HugeiconsIcon icon={ArrowDown01Icon} className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

const BILIBILI_QUALITY_OPTIONS = [
  { value: 16, label: "360P（无需登录）" },
  { value: 32, label: "480P" },
  { value: 64, label: "720P（推荐）" },
  { value: 80, label: "1080P" },
]

interface BilibiliCardProps {
  settings: Settings
  updateSetting: (key: string, value: unknown) => Promise<void>
  saving: Record<string, boolean>
  saved: Record<string, boolean>
  onAuthChange?: (status: BilibiliAuthStatus) => void
}

export function TwitterCard({ settings, updateSetting, saving, saved, onStatusChange }: TwitterCardProps) {
  const [status, setStatusState] = useState<TwitterAuthStatus | null>(null)
  const [loggingIn, setLoggingIn] = useState(false)

  const setStatus = useCallback((next: TwitterAuthStatus) => {
    setStatusState(next)
    onStatusChange?.(next)
  }, [onStatusChange])

  const refreshStatus = useCallback(() => {
    api.twitter.status().then(setStatus).catch((error) => setStatus({
      storage_state_path: "",
      storage_state_exists: false,
      cookie_count: 0,
      logged_in: false,
      error: error instanceof Error ? error.message : String(error),
    }))
  }, [setStatus])

  useEffect(() => refreshStatus(), [refreshStatus])

  const handleLogin = async () => {
    if (loggingIn) return
    setLoggingIn(true)
    try {
      setStatus(await api.twitter.login(180))
    } catch (error) {
      setStatus({
        storage_state_path: status?.storage_state_path ?? "",
        storage_state_exists: status?.storage_state_exists ?? false,
        cookie_count: status?.cookie_count ?? 0,
        logged_in: false,
        error: error instanceof Error ? error.message : String(error),
      })
    } finally {
      setLoggingIn(false)
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          X / Twitter
          <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
            {status?.logged_in ? "已登录" : "未登录"}
          </Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">
          X 长文（Article）的完整正文需要登录会话。登录一次后，处理流程会打开文章页并保存全文。
        </p>
        <SettingRow
          label="登录态文件"
          settingKey="twitter_storage_state_path"
          value={String(settings.twitter_storage_state_path ?? "")}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
          placeholder="留空使用 data/auth/twitter_storage_state.json"
        />
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>Cookie 数：{status?.cookie_count ?? 0}</span>
          {status?.updated_at && <span>{new Date(status.updated_at).toLocaleString()}</span>}
          {status?.error && <span className="text-destructive">{status.error}</span>}
        </div>
        <div className="flex items-center gap-2">
          <Button type="button" size="sm" onClick={handleLogin} disabled={loggingIn}>
            {loggingIn && <HugeiconsIcon icon={Loading03Icon} className="h-4 w-4 animate-spin" />}
            打开登录
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={refreshStatus}>刷新状态</Button>
        </div>
      </CardContent>
    </Card>
  )
}

interface BilibiliPlatformConfig {
  preferred_quality: number
  prefer_subtitle: boolean
  subtitle_engine: string
  subtitle_languages: string
  subtitle_strict_validation: boolean
  subtitle_min_coverage: number
  subtitle_allow_legacy_fallback: boolean
}

export function BilibiliCard({ settings, updateSetting, saving, saved, onAuthChange }: BilibiliCardProps) {
  const [status, setStatus] = useState<BilibiliAuthStatus | null>(null)
  const [platformConfig, setPlatformConfig] = useState<BilibiliPlatformConfig | null>(null)
  const [savedQuality, setSavedQuality] = useState(false)
  const [savedSubtitle, setSavedSubtitle] = useState(false)
  const [savingPlatform, setSavingPlatform] = useState<Record<string, boolean>>({})
  const [savedPlatform, setSavedPlatform] = useState<Record<string, boolean>>({})
  const [checkingAuth, setCheckingAuth] = useState(false)

  const refreshStatus = useCallback(async () => {
    setCheckingAuth(true)
    try {
      const nextStatus = await api.bilibili.status()
      setStatus(nextStatus)
      onAuthChange?.(nextStatus)
    } catch {
      const failed = { logged_in: false, message: "无法连接后端" }
      setStatus(failed)
      onAuthChange?.(failed)
    } finally {
      setCheckingAuth(false)
    }
  }, [onAuthChange])

  useEffect(() => {
    void refreshStatus()

    api.platforms.list().then((result) => {
      const bili = result.platforms.find((platform) => platform.id === "bilibili")
      if (bili) {
        setPlatformConfig({
          preferred_quality: Number(bili.preferred_quality ?? 64),
          prefer_subtitle: Boolean(bili.prefer_subtitle),
          subtitle_engine: String(bili.subtitle_engine ?? "native_wbi"),
          subtitle_languages: String(bili.subtitle_languages ?? "zh,en"),
          subtitle_strict_validation: Boolean(bili.subtitle_strict_validation ?? true),
          subtitle_min_coverage: Number(bili.subtitle_min_coverage ?? 0.6),
          subtitle_allow_legacy_fallback: Boolean(bili.subtitle_allow_legacy_fallback ?? false),
        })
      }
    }).catch(() => {
      setPlatformConfig(null)
    })
  }, [refreshStatus])

  const saveCredential = async (key: string, value: unknown) => {
    await updateSetting(key, value)
    await refreshStatus()
  }

  const handleQualityChange = async (value: number) => {
    if (!platformConfig) return
    setPlatformConfig((prev) => prev ? { ...prev, preferred_quality: value } : prev)
    try {
      await api.platforms.update("bilibili", { preferred_quality: value })
      setSavedQuality(true)
      setTimeout(() => setSavedQuality(false), 1500)
    } catch {
      setPlatformConfig(platformConfig)
    }
  }

  const handleSubtitleChange = async (checked: boolean) => {
    if (!platformConfig) return
    setPlatformConfig((prev) => prev ? { ...prev, prefer_subtitle: checked } : prev)
    try {
      await api.platforms.update("bilibili", { prefer_subtitle: checked })
      setSavedSubtitle(true)
      setTimeout(() => setSavedSubtitle(false), 1500)
    } catch {
      setPlatformConfig(platformConfig)
    }
  }

  const updatePlatformSetting = async (key: string, value: unknown) => {
    if (!platformConfig) return
    setPlatformConfig((prev) => prev ? { ...prev, [key]: value } : prev)
    setSavingPlatform((prev) => ({ ...prev, [key]: true }))
    try {
      await api.platforms.update("bilibili", { [key]: value })
      setSavedPlatform((prev) => ({ ...prev, [key]: true }))
      setTimeout(() => setSavedPlatform((prev) => ({ ...prev, [key]: false })), 1500)
    } catch {
      setPlatformConfig(platformConfig)
    } finally {
      setSavingPlatform((prev) => ({ ...prev, [key]: false }))
    }
  }

  const loggedIn = status?.logged_in ?? false

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">哔哩哔哩</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {status === null ? (
          <p className="text-sm text-muted-foreground">加载中...</p>
        ) : status.logged_in ? (
          <div className="space-y-1 text-sm">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              <span>已登录 (UID: {status.uid})</span>
            </div>
            <p className="text-muted-foreground">
              {status.expires
                ? `Cookie 有效期至 ${status.expires.split("T")[0]}（剩余 ${status.days_left} 天）`
                : "Cookie 已通过登录校验"}
            </p>
          </div>
        ) : (
          <div className="space-y-2 text-sm">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-red-500" />
              <span>未登录</span>
            </div>
            <p className="text-muted-foreground">字幕接口通常需要登录，可使用下方扫码登录。</p>
            {status.message && <p className="text-xs text-muted-foreground">检测结果：{status.message}</p>}
          </div>
        )}

        <Separator />
        <div className="space-y-3">
          <div className="space-y-1">
            <p className="text-xs font-medium text-muted-foreground">账号登录</p>
            <BilibiliLogin onSuccess={refreshStatus} />
          </div>

          <details className="space-y-3">
            <summary className="cursor-pointer text-xs text-muted-foreground">手动配置 Cookie（可选）</summary>
          <SettingRow
            label="SESSDATA"
            settingKey="bilibili_sessdata"
            value={String(settings.bilibili_sessdata ?? "")}
            onSave={saveCredential}
            saving={saving}
            saved={saved}
            masked
            placeholder="必填：仅填写 SESSDATA 的值"
          />
          <SettingRow
            label="bili_jct"
            settingKey="bilibili_bili_jct"
            value={String(settings.bilibili_bili_jct ?? "")}
            onSave={saveCredential}
            saving={saving}
            saved={saved}
            masked
            placeholder="可选"
          />
          <SettingRow
            label="DedeUserID"
            settingKey="bilibili_dede_user_id"
            value={String(settings.bilibili_dede_user_id ?? "")}
            onSave={saveCredential}
            saving={saving}
            saved={saved}
            masked
            placeholder="可选"
          />
          </details>
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-muted-foreground">登录失效后可重新扫码。</p>
            <Button type="button" size="sm" variant="outline" disabled={checkingAuth} onClick={() => void refreshStatus()}>
              {checkingAuth && <HugeiconsIcon icon={Loading03Icon} className="h-3.5 w-3.5 animate-spin" />}
              检测登录
            </Button>
          </div>
        </div>

        {platformConfig !== null && (
          <>
            <Separator />
            <div className="space-y-3">
              <p className="text-xs font-medium text-muted-foreground">下载设置</p>

              <div className="flex items-center gap-3">
                <Label className="settings-label">首选清晰度</Label>
                <OptionSelect
                  aria-label="首选清晰度"
                  value={String(loggedIn ? platformConfig.preferred_quality : 16)}
                  disabled={!loggedIn}
                  onValueChange={(value) => handleQualityChange(Number(value))}
                >
                  {BILIBILI_QUALITY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </OptionSelect>
                {savedQuality && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>
              {!loggedIn && (
                <p className="text-xs text-muted-foreground settings-indent">（未登录时固定 360P）</p>
              )}

              <div className="flex items-center justify-between">
                <Label className="text-sm text-muted-foreground">优先使用平台字幕</Label>
                <div className="flex items-center gap-2">
                  {savedSubtitle && (
                    <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                  )}
                  <Switch
                    checked={platformConfig.prefer_subtitle}
                    onCheckedChange={handleSubtitleChange}
                  />
                </div>
              </div>

              <Separator />
              <p className="text-xs font-medium text-muted-foreground">字幕下载与校验</p>

              <div className="flex items-center gap-3">
                <Label className="settings-label">字幕引擎</Label>
                <OptionSelect
                  aria-label="字幕引擎"
                  value={platformConfig.subtitle_engine}
                  onValueChange={(value) => updatePlatformSetting("subtitle_engine", value)}
                >
                  <option value="native_wbi">原生 WBI API（非 yt-dlp）</option>
                </OptionSelect>
                {savedPlatform.subtitle_engine && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>

              <SettingRow
                label="语言优先级"
                settingKey="subtitle_languages"
                value={platformConfig.subtitle_languages}
                onSave={updatePlatformSetting}
                saving={savingPlatform}
                saved={savedPlatform}
                placeholder="zh,en,ja"
              />

              <div className="flex items-center justify-between">
                <div>
                  <Label className="text-sm text-muted-foreground">严格防串字幕校验</Label>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    校验字幕 blob 文件名是否匹配当前视频 aid+cid，不匹配则跳过并回退 ASR。
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {savedPlatform.subtitle_strict_validation && (
                    <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                  )}
                  <Switch
                    checked={platformConfig.subtitle_strict_validation}
                    onCheckedChange={(value) =>
                      updatePlatformSetting("subtitle_strict_validation", Boolean(value))}
                  />
                </div>
              </div>

              <div className="flex items-center gap-3">
                <Label className="settings-label">最低覆盖率</Label>
                <OptionSelect
                  aria-label="最低覆盖率"
                  value={String(platformConfig.subtitle_min_coverage)}
                  onValueChange={(value) => updatePlatformSetting("subtitle_min_coverage", Number(value))}
                >
                  <option value="0.5">50%</option>
                  <option value="0.6">60%（推荐）</option>
                  <option value="0.7">70%</option>
                  <option value="0.8">80%</option>
                </OptionSelect>
                {savedPlatform.subtitle_min_coverage && (
                  <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                )}
              </div>

              <div className="flex items-center justify-between">
                <div>
                  <Label className="text-sm text-muted-foreground">允许旧接口回退</Label>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    仅在原生 WBI 模块不可用时启用；旧接口更容易出现串字幕，默认关闭。
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {savedPlatform.subtitle_allow_legacy_fallback && (
                    <HugeiconsIcon icon={Tick02Icon} className="h-3.5 w-3.5 text-emerald-500" />
                  )}
                  <Switch
                    checked={platformConfig.subtitle_allow_legacy_fallback}
                    onCheckedChange={(value) =>
                      updatePlatformSetting("subtitle_allow_legacy_fallback", Boolean(value))}
                  />
                </div>
              </div>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}
