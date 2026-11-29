import { useId, useRef, type ReactNode } from "react"
import { Label } from "@/components/ui/label"
import { SettingsSwitch as Switch } from "../read-only-controls"
import { OptionSelect, SettingRow } from "../setting-controls"
import { type ModelListItem, type SharedSettingsProps } from "./types"

export function CardLikeSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <h3 className="mb-3 text-base font-semibold">{title}</h3>
      {children}
    </div>
  )
}

export function ProviderFormRow({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  return (
    <div className={["space-y-1", className].filter(Boolean).join(" ")}>
      <Label className="text-xs text-muted-foreground">{label}</Label>
      {children}
    </div>
  )
}

export function ProviderTextInput({
  fieldKey,
  value,
  onCommit,
  type = "text",
  placeholder,
  className,
  ariaLabel,
}: {
  fieldKey: string
  value: string
  onCommit: (value: string) => void
  type?: "text" | "password" | "number"
  placeholder?: string
  className?: string
  ariaLabel?: string
}) {
  return (
    <input
      key={`${fieldKey}:${value}`}
      type={type}
      min={type === "number" ? 1 : undefined}
      step={type === "number" ? 1 : undefined}
      aria-label={ariaLabel}
      defaultValue={value}
      onBlur={(event) => {
        if (event.target.value !== value) onCommit(event.target.value)
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur()
        if (event.key === "Escape") event.currentTarget.value = value
      }}
      placeholder={placeholder}
      className={[
        "h-8 w-full rounded-md border border-input bg-background px-2 text-sm",
        className,
      ].filter(Boolean).join(" ")}
    />
  )
}

export function ProviderEmptyState({ hasProviders }: { hasProviders: boolean }) {
  return (
    <div className="flex h-full min-h-64 items-center justify-center rounded-md border border-dashed border-border text-sm text-muted-foreground">
      {hasProviders ? "没有符合搜索的服务商。" : "还没有服务商。"}
    </div>
  )
}

export function ModelListLayout({
  searchPlaceholder,
  searchLabel,
  query,
  onQueryChange,
  items,
  selectedId,
  onSelect,
  footer,
  children,
}: {
  searchPlaceholder: string
  searchLabel: string
  query: string
  onQueryChange: (value: string) => void
  items: ModelListItem[]
  selectedId: string
  onSelect: (id: string) => void
  footer?: ReactNode
  children: ReactNode
}) {
  const detail = useRef<HTMLElement>(null)
  const revealDetail = () => {
    if (window.matchMedia?.("(width < 1024px)").matches) {
      detail.current?.scrollIntoView({
        block: "start",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
      })
    } else if (detail.current) {
      detail.current.scrollTop = 0
    }
  }

  return (
    <div className="grid min-h-0 min-w-0 auto-rows-max grid-cols-[minmax(0,1fr)] gap-3 overflow-y-auto lg:flex-1 lg:auto-rows-fr lg:grid-cols-[240px_minmax(0,1fr)] lg:overflow-hidden xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="flex min-w-0 flex-col rounded-lg border bg-card/40 p-3 lg:min-h-0 lg:overflow-hidden">
        <input
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          type="search"
          aria-label={searchLabel}
          placeholder={searchPlaceholder}
          className="mb-3 h-9 rounded-full border border-input bg-background px-4 text-sm outline-none transition-colors placeholder:text-muted-foreground focus:border-primary"
        />
        <div className="space-y-1 pr-1 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
          {items.map((item) => {
            const active = item.id === selectedId
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelect(item.id)
                  revealDetail()
                }}
                aria-current={active ? "true" : undefined}
                className={[
                  "flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-left transition-colors",
                  active ? "bg-primary/10 text-foreground" : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
                ].join(" ")}
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-background text-xs font-semibold text-foreground ring-1 ring-border [&_svg]:h-5 [&_svg]:w-5">
                  {item.icon ?? item.badge}
                </span>
                <span className={item.disabled ? "min-w-0 flex-1 opacity-70" : "min-w-0 flex-1"}>
                  <span className="block truncate text-sm font-medium">{item.title}</span>
                  <span className="block truncate pb-0.5 text-xs leading-normal text-muted-foreground">{item.description}</span>
                </span>
                {item.status && (
                  <span className={[
                    "shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium",
                    item.disabled ? "bg-muted text-foreground/80"
                      : "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300",
                  ].join(" ")}>
                    {item.status}
                  </span>
                )}
              </button>
            )
          })}
        </div>
        {footer}
      </aside>

      <section ref={detail} className="min-w-0 rounded-lg border bg-background lg:min-h-0 lg:overflow-y-auto">
        <div className="min-w-0 space-y-5 p-3 sm:p-4 xl:p-5">{children}</div>
      </section>
    </div>
  )
}

export function DetailHeader({
  title,
  description,
  active,
  activeLabel = "默认 LLM",
  onActivate,
  actions,
}: {
  title: string
  description: string
  active?: boolean
  activeLabel?: string
  onActivate?: () => void | Promise<void>
  /** Shown at the right end of the header, e.g. a ⋯ menu */
  actions?: ReactNode
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border pb-4">
      <div className="min-w-0 space-y-1 wrap-anywhere">
        <h3 className="text-lg font-semibold text-foreground">{title}</h3>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {actions}
      {typeof active === "boolean" && (
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">{activeLabel}</span>
          <Switch
            checked={active}
            onCheckedChange={(checked) => {
              if (checked) void onActivate?.()
            }}
          />
        </div>
      )}
    </div>
  )
}

export function SelectSettingRow({
  label,
  value,
  onChange,
  children,
  disabled,
}: {
  label: string
  value: string
  disabled?: boolean
  onChange: (value: string) => void | Promise<void>
  children: ReactNode
}) {
  const id = useId()
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Label className="settings-label max-sm:w-full" htmlFor={id}>{label}</Label>
      <OptionSelect id={id} value={value} disabled={disabled} onValueChange={(next) => void onChange(next)}>
        {children}
      </OptionSelect>
    </div>
  )
}

export function SwitchSettingRow({
  label,
  checked,
  onChange,
}: {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void | Promise<void>
}) {
  return (
    <div className="flex items-center justify-between gap-3 max-sm:pr-3 sm:max-w-md">
      <Label className="text-sm text-muted-foreground" htmlFor={`switch-${label}`}>{label}</Label>
      <Switch id={`switch-${label}`} checked={checked} onCheckedChange={(value) => void onChange(value)} />
    </div>
  )
}

export function AdvancedSettings({ children, label = "高级设置" }: { children: ReactNode; label?: string }) {
  return (
    <details className="rounded-md border border-border/70 px-3 py-2">
      <summary className="cursor-pointer select-none text-sm text-muted-foreground">{label}</summary>
      <div className="mt-3 space-y-3">{children}</div>
    </details>
  )
}

export function NumberSettingRow({
  label,
  settingKey,
  fallback,
  settings,
  updateSetting,
  saving,
  saved,
}: SharedSettingsProps & { label: string; settingKey: string; fallback: number }) {
  return (
    <SettingRow
      label={label}
      settingKey={settingKey}
      value={String(settings[settingKey] ?? fallback)}
      onSave={(key, value) => updateSetting(key, Number(value))}
      saving={saving}
      saved={saved}
      short
    />
  )
}
