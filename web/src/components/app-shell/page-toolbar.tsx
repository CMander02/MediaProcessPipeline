import { useState } from "react"
import { Popover } from "radix-ui"
import { Cancel01Icon, FilterIcon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { LibraryFilterForm, MobileFilterSheet } from "@/components/app-shell/mobile-filter-sheet"
import { toolbarControlClass } from "@/components/app-shell/navigation"
import type { LibraryControls } from "@/hooks/use-library-controls"
import { useMediaQuery } from "@/hooks/use-media-query"
import { useLibraryFacets } from "@/lib/library-facets"
import { MEDIA_TYPE_OPTIONS, SORT_OPTIONS, SOURCE_KEY_OPTIONS, STATUS_OPTIONS, hasActiveFilters } from "@/lib/archive-filters"
import { cn } from "@/lib/utils"

function selectedLabels(library: LibraryControls) {
  return [
    library.search.trim(),
    ...STATUS_OPTIONS.filter(({ value }) => library.statuses.includes(value)).map(({ label }) => label),
    ...MEDIA_TYPE_OPTIONS.filter(({ value }) => library.media.includes(value)).map(({ label }) => label),
    ...SOURCE_KEY_OPTIONS.filter(({ value }) => library.sources.includes(value)).map(({ label }) => label),
    library.duplicates && "重复来源",
    library.sort !== "processed_desc" && SORT_OPTIONS.find(({ value }) => value === library.sort)?.label,
  ].filter(Boolean)
}

export function PageToolbar({ library }: { library: LibraryControls }) {
  const [open, setOpen] = useState(false)
  const desktop = useMediaQuery("(min-width: 768px)")
  const facets = useLibraryFacets()
  const labels = selectedLabels(library)
  const active = labels.length > 0
  const filterProps = { library, facets, onOpenChange: setOpen }
  const trigger = (
    <button
      type="button"
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-label={active ? `筛选与排序，已启用 ${labels.length} 项，${labels.join("、")}` : "筛选与排序"}
      title={active ? labels.join(" · ") : "筛选与排序"}
      className={cn(toolbarControlClass(active), "relative size-11 justify-center md:size-8 @min-[880px]/bar:w-auto data-[state=open]:bg-muted")}
      onClick={desktop ? undefined : () => setOpen(true)}
    >
      <HugeiconsIcon icon={FilterIcon} className="size-4 shrink-0" />
      <span className="hidden max-w-24 truncate @min-[880px]/bar:inline">{labels.length === 1 ? labels[0] : "筛选"}</span>
      {active && <span className={cn("absolute right-0 top-0 rounded-full bg-primary px-1 text-[10px] text-primary-foreground @min-[880px]/bar:static", labels.length === 1 && "@min-[880px]/bar:hidden")}>{labels.length}</span>}
    </button>
  )

  return (
    <div className="flex shrink-0 items-center" role="search" aria-label="文件搜索与筛选">
      {desktop ? (
        <Popover.Root open={open} onOpenChange={setOpen}>
          <Popover.Trigger asChild>{trigger}</Popover.Trigger>
          <Popover.Portal>
            <Popover.Content sideOffset={8} collisionPadding={12} align="end" aria-label="筛选文件"
              className="z-50 flex max-h-(--radix-popover-content-available-height) w-[42rem] max-w-[calc(100vw-1.5rem)] flex-col overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-xl outline-none">
              <div className="flex shrink-0 items-baseline justify-between px-4 pt-4">
                <h2 className="text-sm font-semibold">筛选文件</h2>
                <span className="text-xs text-muted-foreground">同组可多选，不同组需同时满足</span>
              </div>
              <LibraryFilterForm {...filterProps} />
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      ) : <>
        {trigger}
        <MobileFilterSheet open={open} {...filterProps} />
      </>}
      {hasActiveFilters(library) && <button type="button" aria-label="清除筛选" title="清除筛选，保留排序" onClick={library.resetFilters}
        className="hidden size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground @min-[880px]/bar:flex">
        <HugeiconsIcon icon={Cancel01Icon} className="size-3.5" />
      </button>}
    </div>
  )
}
