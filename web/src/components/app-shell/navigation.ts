import {
  ServerStack01Icon,
  FolderOpenIcon,
  TaskAdd01Icon,
} from "@hugeicons/core-free-icons"

import { cn } from "@/lib/utils"

/** Primary navigation links in the 44px global title bar (all controls share 32px height). */
export function titleBarButtonClass(active: boolean): string {
  return cn(
    "flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[0.8125rem] font-medium transition-colors",
    active ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground",
  )
}

/** Compact library filters share the title bar with navigation. */
export function toolbarControlClass(active: boolean): string {
  return cn(
    "flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-[13px] font-medium transition-colors",
    active
      ? "bg-primary/10 text-primary"
      : "text-muted-foreground hover:bg-muted hover:text-foreground",
  )
}

export const PRIMARY_NAV_ITEMS = [
  { page: "files", icon: FolderOpenIcon, label: "文件" },
  { page: "submit", icon: TaskAdd01Icon, label: "处理" },
  { page: "backend", icon: ServerStack01Icon, label: "后端" },
] as const

export const LIBRARY_LIST_QUERY = "(width < 1100px)"

export type PrimaryPage = (typeof PRIMARY_NAV_ITEMS)[number]["page"]

export const PAGE_TITLES = {
  files: "文件",
  submit: "处理",
  backend: "后端",
  result: "任务结果",
  settings: "设置",
} as const
