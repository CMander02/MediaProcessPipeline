import { FolderOpenIcon, Search01Icon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { FacetFilter, FilterOption } from "@/components/library/facet-filter"
import { PlatformIcon } from "@/components/platform-icon"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import type { LibraryControls } from "@/hooks/use-library-controls"
import { MEDIA_TYPE_OPTIONS, SORT_OPTIONS, SOURCE_KEY_OPTIONS, STATUS_OPTIONS } from "@/lib/archive-filters"
import type { ArchiveFacets } from "@/repositories/archive-types"

type FilterLibrary = Pick<LibraryControls,
  "statuses" | "media" | "sources" | "duplicates" | "sort"
  | "search" | "setSearch" | "setStatuses" | "setMedia" | "setSources" | "setDuplicates" | "setSort" | "resetFilters">

interface FilterProps {
  onOpenChange: (open: boolean) => void
  library: FilterLibrary
  facets?: ArchiveFacets | null
}

/** One live filter form for the desktop popover and the phone sheet. */
export function LibraryFilterForm({ onOpenChange, library, facets }: FilterProps) {
  return (
    <>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4">
        <div className="relative">
          <HugeiconsIcon icon={Search01Icon} className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input type="search" value={library.search} onChange={(event) => library.setSearch(event.target.value)}
            placeholder="按标题筛选" aria-label="按标题筛选" autoComplete="off" className="h-10 pl-9 md:h-9"
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.nativeEvent.isComposing) onOpenChange(false)
            }} />
        </div>
        <FacetFilter title="状态" options={STATUS_OPTIONS} selected={library.statuses}
          counts={facets?.status} onChange={library.setStatuses} />
        <FacetFilter title="类型" options={MEDIA_TYPE_OPTIONS} selected={library.media}
          counts={facets?.media} onChange={library.setMedia} />
        <FacetFilter title="来源" options={SOURCE_KEY_OPTIONS} selected={library.sources}
          counts={facets?.source} onChange={library.setSources}
          renderIcon={(source) => source === "local"
            ? <HugeiconsIcon icon={FolderOpenIcon} className="size-3.5 shrink-0" />
            : source === "other" ? null : <PlatformIcon platform={source} className="size-3.5 shrink-0" iconOnly />} />
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <FilterOption label="只看处理过多次的来源" count={facets?.status.duplicates}
            active={library.duplicates} onClick={() => library.setDuplicates(!library.duplicates)} />
        </div>
        <fieldset>
          <legend className="mb-2 text-xs font-medium text-muted-foreground">排序</legend>
          <div className="grid grid-cols-2 gap-1.5 md:grid-cols-5">
            {SORT_OPTIONS.map(({ value, label }) => (
              <FilterOption key={value} active={library.sort === value} label={label} onClick={() => library.setSort(value)} />
            ))}
          </div>
        </fieldset>
      </div>
      <div className="flex shrink-0 items-center justify-between gap-2 border-t px-4 pb-[max(0.75rem,var(--mpp-safe-bottom))] pt-3">
        <Button variant="ghost" className="h-11 md:h-9" onClick={() => {
          library.resetFilters()
          library.setSort("processed_desc")
        }}>恢复默认</Button>
        <Button className="h-11 min-w-24 md:h-9" onClick={() => onOpenChange(false)}>完成</Button>
      </div>
    </>
  )
}

export function MobileFilterSheet({ open, ...props }: FilterProps & { open: boolean }) {
  return (
    <Dialog open={open} onOpenChange={props.onOpenChange}>
      <DialogContent
        className="bottom-0 left-0 top-auto flex max-h-[88dvh] w-full max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-b-none rounded-t-2xl p-0 sm:max-w-none"
        showCloseButton={false}
        onOpenAutoFocus={(event) => event.preventDefault()}
      >
        <div className="shrink-0 px-4 pt-4">
          <DialogTitle>筛选文件</DialogTitle>
          <DialogDescription className="mt-1">同组可多选，不同组需同时满足。</DialogDescription>
        </div>
        <LibraryFilterForm {...props} />
      </DialogContent>
    </Dialog>
  )
}
