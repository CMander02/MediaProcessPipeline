import { LoadingState } from "@/components/ui/page-state"

export function LibraryLoading({ title = "正在加载文件" }: { title?: string }) {
  return (
    <>
      <div role="status" className="p-3 md:hidden">
        <span className="sr-only">{title}</span>
        <div aria-hidden className="grid grid-cols-2 gap-3 motion-safe:animate-pulse">
          {Array.from({ length: 6 }, (_, index) => (
            <div key={index} className="space-y-2">
              <div className="aspect-[535/304] rounded-md bg-muted" />
              <div className="h-3 w-4/5 rounded-sm bg-muted" />
              <div className="h-2.5 w-1/2 rounded-sm bg-muted" />
            </div>
          ))}
        </div>
      </div>
      <LoadingState title={title} className="hidden h-full md:flex" />
    </>
  )
}
