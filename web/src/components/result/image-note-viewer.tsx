import { useState, useCallback } from "react"
import { Button } from "@/components/ui/button"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, ArrowRight01Icon, Loading03Icon } from "@hugeicons/core-free-icons"
import { api } from "@/lib/api"
import { ImageLightbox, type LightboxImage } from "./image-lightbox"

export interface ImageDescription {
  index: number
  image_path: string
  kind: string
  text: string
}

function imageSource(path: string): string {
  return /^(?:https?:|data:|blob:)/i.test(path) ? path : api.filesystem.mediaUrl(path)
}

interface Props {
  descriptions: ImageDescription[]
  activeIndex?: number
  onImageIndexChange?: (index: number) => void
  isProcessing?: boolean
}

export function ImageNoteViewer({ descriptions, activeIndex, onImageIndexChange, isProcessing }: Props) {
  const [selectedIdx, setSelectedIdx] = useState(0)
  const [failedImagePaths, setFailedImagePaths] = useState<ReadonlySet<string>>(() => new Set())
  const [lightboxOpen, setLightboxOpen] = useState(false)

  const total = descriptions.length
  const activeDescriptionIndex = typeof activeIndex === "number"
    ? descriptions.findIndex((item) => item.index === activeIndex)
    : -1
  const controlledIdx = activeDescriptionIndex >= 0 ? activeDescriptionIndex : activeIndex
  const currentIdx = typeof controlledIdx === "number" && controlledIdx >= 0 && controlledIdx < total
    ? controlledIdx
    : Math.max(0, Math.min(total - 1, selectedIdx))
  const current = descriptions[currentIdx]
  const imgError = Boolean(current?.image_path && failedImagePaths.has(current.image_path))

  const setImageIndex = useCallback((nextIndex: number) => {
    const next = Math.max(0, Math.min(total - 1, nextIndex))
    setSelectedIdx(next)
    onImageIndexChange?.(descriptions[next]?.index ?? next)
  }, [descriptions, total, onImageIndexChange])

  const go = useCallback((delta: number) => {
    setImageIndex(currentIdx + delta)
  }, [currentIdx, setImageIndex])

  if (isProcessing && total === 0) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <HugeiconsIcon icon={Loading03Icon} className="h-6 w-6 animate-spin mr-2" />
        <span className="text-sm">正在分析图片...</span>
      </div>
    )
  }

  if (total === 0) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground text-sm">
        无图片数据
      </div>
    )
  }

  const imgUrl = current?.image_path ? imageSource(current.image_path) : null
  const lightboxImages: LightboxImage[] = descriptions
    .map((item) => ({
      src: item.image_path ? imageSource(item.image_path) : "",
      alt: `图片 ${item.index + 1}`,
    }))

  return (
    <div className="flex h-full flex-col">
      {/* Image display */}
      <div className="relative flex min-h-36 flex-1 items-center justify-center overflow-hidden rounded-lg bg-muted/30 max-md:aspect-video">
        {imgUrl && !imgError ? (
          <button
            type="button"
            className="flex h-full w-full items-center justify-center"
            onClick={() => setLightboxOpen(true)}
            title="查看大图"
          >
            <img
              src={imgUrl}
              alt={`图片 ${currentIdx + 1}`}
              className="max-h-full max-w-full object-contain"
              onError={() => setFailedImagePaths((paths) => new Set(paths).add(current.image_path))}
            />
          </button>
        ) : (
          <div role="status" className="px-4 py-6 text-center text-sm text-muted-foreground">
            <p className="font-medium text-foreground">图片加载失败</p>
            <p className="mt-1">图片文件可能已移动，或暂时无法读取。</p>
          </div>
        )}
      </div>

      {/* Navigation bar */}
      {total > 1 && (
        <div className="shrink-0 flex items-center justify-between gap-2 px-3 py-2 border-t bg-background">
          <Button
            variant="ghost"
            size="sm"
            className="min-h-11 min-w-11"
            aria-label="上一张"
            title="上一张"
            onClick={() => go(-1)}
            disabled={currentIdx === 0}
          >
            <HugeiconsIcon icon={ArrowLeft01Icon} className="h-4 w-4" />
          </Button>
          <span className="text-xs text-muted-foreground tabular-nums">
            {currentIdx + 1} / {total}
          </span>
          <Button
            variant="ghost"
            size="sm"
            className="min-h-11 min-w-11"
            aria-label="下一张"
            title="下一张"
            onClick={() => go(1)}
            disabled={currentIdx === total - 1}
          >
            <HugeiconsIcon icon={ArrowRight01Icon} className="h-4 w-4" />
          </Button>
        </div>
      )}
      <ImageLightbox
        images={lightboxImages}
        index={currentIdx}
        open={lightboxOpen}
        onIndexChange={setImageIndex}
        onOpenChange={setLightboxOpen}
      />
    </div>
  )
}
