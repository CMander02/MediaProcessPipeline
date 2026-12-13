import type { ReactNode } from "react"
import { Tick02Icon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { cn } from "@/lib/utils"

export function FilterOption({ active, label, count, onClick, icon, hint }: {
  active: boolean
  label: string
  count?: number
  onClick: () => void
  icon?: ReactNode
  hint?: string
}) {
  return (
    <button
      type="button"
      title={hint}
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "flex min-h-11 w-full min-w-0 items-center gap-1.5 rounded-lg border px-2.5 text-left text-sm transition-colors md:min-h-9 md:text-[13px]",
        active
          ? "border-primary/50 bg-primary/10 font-medium text-primary"
          : "border-transparent bg-muted/60 text-foreground hover:bg-muted",
      )}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {typeof count === "number" && <span className="text-xs tabular-nums text-muted-foreground">{count}</span>}
      {active && <HugeiconsIcon icon={Tick02Icon} className="size-3.5 shrink-0" />}
    </button>
  )
}

/** OR within a group, AND across groups. Keep the URL stable regardless of click order. */
export function FacetFilter<T extends string>({ title, options, selected, onChange, counts, renderIcon, children }: {
  title: string
  options: ReadonlyArray<{ value: T; label: string; hint?: string }>
  selected: T[]
  onChange: (next: T[]) => void
  counts?: Partial<Record<T, number>>
  renderIcon?: (value: T) => ReactNode
  children?: ReactNode
}) {
  function toggle(value: T) {
    const next = options.map((option) => option.value).filter((key) => selected.includes(key) !== (key === value))
    onChange(next)
  }
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-xs font-medium text-muted-foreground">{title}</legend>
      <div className="grid grid-cols-2 gap-1.5 md:grid-cols-4">
        {options.map(({ value, label, hint }) => (
          <FilterOption key={value} label={label} hint={hint} active={selected.includes(value)}
            count={counts ? counts[value] ?? 0 : undefined} icon={renderIcon?.(value)} onClick={() => toggle(value)} />
        ))}
        {children}
      </div>
    </fieldset>
  )
}
