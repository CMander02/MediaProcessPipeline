import { useCallback, useRef, useState } from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, ArrowRight01Icon, Cancel01Icon } from "@hugeicons/core-free-icons"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { cn } from "@/lib/utils"

export interface LightboxImage {
  src: string
  alt?: string
}

interface ImageLightboxProps {
  images: LightboxImage[]
  index: number
  open: boolean
  onIndexChange: (index: number) => void
  onOpenChange: (open: boolean) => void
}

const MIN_SCALE = 0.5
const MAX_SCALE = 6

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value))
}

export function ImageLightbox({
  images,
  index,
  open,
  onIndexChange,
  onOpenChange,
}: ImageLightboxProps) {
  const [scale, setScale] = useState(1)
  const [offset, setOffset] = useState({ x: 0, y: 0 })
  const [dragging, setDragging] = useState(false)
  const dragRef = useRef({ x: 0, y: 0, offsetX: 0, offsetY: 0 })
  const opener = useRef<HTMLElement | null>(null)
  const current = images[index]

  const resetView = useCallback(() => {
    setScale(1)
    setOffset({ x: 0, y: 0 })
    setDragging(false)
  }, [])

  const close = useCallback(() => {
    resetView()
    onOpenChange(false)
  }, [onOpenChange, resetView])

  const go = useCallback((delta: number) => {
    if (images.length <= 1) return
    const next = (index + delta + images.length) % images.length
    onIndexChange(next)
    resetView()
  }, [images.length, index, onIndexChange, resetView])

  if (!current) return null

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) close() }}>
      <DialogContent
        showCloseButton={false}
        aria-describedby={undefined}
        aria-modal="true"
        className="inset-0 flex h-dvh max-w-none translate-x-0 translate-y-0 items-center justify-center overflow-hidden overscroll-none rounded-none bg-black/90 p-0 sm:max-w-none"
        onOpenAutoFocus={() => { opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null }}
        onCloseAutoFocus={(event) => {
          if (opener.current?.isConnected) {
            event.preventDefault()
            opener.current.focus()
          }
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault()
            go(event.key === "ArrowLeft" ? -1 : 1)
          }
        }}
        onClick={(event) => { if (event.target === event.currentTarget) close() }}
      >
        <DialogTitle className="sr-only">图片预览</DialogTitle>
        <button
          type="button"
          className="absolute right-4 top-4 z-10 flex h-11 w-11 items-center justify-center rounded-full bg-background/90 text-foreground shadow-sm hover:bg-background"
          onClick={close}
          title="关闭"
          aria-label="关闭图片预览"
        >
          <HugeiconsIcon icon={Cancel01Icon} className="h-5 w-5" />
        </button>

        {images.length > 1 && (
          <>
            <button
              type="button"
              className="absolute left-4 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-background/90 text-foreground shadow-sm hover:bg-background"
              onClick={() => go(-1)}
              title="上一张"
              aria-label="上一张"
            >
              <HugeiconsIcon icon={ArrowLeft01Icon} className="h-5 w-5" />
            </button>
            <button
              type="button"
              className="absolute right-4 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-background/90 text-foreground shadow-sm hover:bg-background"
              onClick={() => go(1)}
              title="下一张"
              aria-label="下一张"
            >
              <HugeiconsIcon icon={ArrowRight01Icon} className="h-5 w-5" />
            </button>
          </>
        )}

        <div
          className={cn(
            "max-h-[85dvh] max-w-[92vw] touch-none select-none",
            dragging ? "cursor-grabbing" : "cursor-grab",
          )}
          onWheel={(event) => {
            const next = clamp(scale + (event.deltaY < 0 ? 0.18 : -0.18), MIN_SCALE, MAX_SCALE)
            setScale(next)
          }}
          onPointerDown={(event) => {
            if (event.button !== 0) return
            event.preventDefault()
            event.currentTarget.setPointerCapture(event.pointerId)
            dragRef.current = {
              x: event.clientX,
              y: event.clientY,
              offsetX: offset.x,
              offsetY: offset.y,
            }
            setDragging(true)
          }}
          onPointerMove={(event) => {
            if (!dragging) return
            const start = dragRef.current
            setOffset({
              x: start.offsetX + event.clientX - start.x,
              y: start.offsetY + event.clientY - start.y,
            })
          }}
          onPointerUp={() => setDragging(false)}
          onLostPointerCapture={() => setDragging(false)}
          onDoubleClick={resetView}
        >
          {current.src ? <img
            src={current.src}
            alt={current.alt ?? ""}
            className="max-h-[85dvh] max-w-[92vw] object-contain shadow-2xl"
            draggable={false}
            style={{
              transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})`,
              transition: dragging ? "none" : "transform 120ms ease-out",
            }}
          /> : <p role="status" className="text-white">图片不可用</p>}
        </div>

        <div role="toolbar" aria-label="图片缩放" className="absolute bottom-4 flex items-center gap-1 rounded-full bg-background/95 px-2 text-foreground shadow-sm">
          <button type="button" className="min-h-11 min-w-11" aria-label="缩小" disabled={scale <= MIN_SCALE} onClick={() => setScale((value) => clamp(value / 1.25, MIN_SCALE, MAX_SCALE))}>−</button>
          <button type="button" className="min-h-11 px-2 text-xs tabular-nums" aria-label="复位到 1:1" onClick={resetView}>{Math.round(scale * 100)}%</button>
          <button type="button" className="min-h-11 min-w-11" aria-label="放大" disabled={scale >= MAX_SCALE} onClick={() => setScale((value) => clamp(value * 1.25, MIN_SCALE, MAX_SCALE))}>+</button>
          {images.length > 1 && <span className="border-l px-2 text-xs tabular-nums">{index + 1} / {images.length}</span>}
        </div>
      </DialogContent>
    </Dialog>
  )
}
