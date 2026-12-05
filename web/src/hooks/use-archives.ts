import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { createArchiveRepository } from "@/repositories/archive-repository"
import type { ArchiveItem } from "@/repositories/archive-types"
import { usePlatform } from "@/platform/use-platform"
import { api } from "@/lib/api"
import type { LibraryFolder } from "@/lib/library-types"
import { archiveCacheScope, archiveServerKey, rememberArchiveWorkspace } from "@/lib/archive-cache-scope"

export type { ArchiveItem } from "@/repositories/archive-types"

const archiveCache = new Map<string, ArchiveItem[]>()
const archiveRequests = new Map<string, Promise<ArchiveItem[]>>()
const preloadedThumbnails = new Set<string>()
const MAX_PRELOADED_THUMBNAILS = 2000
const THUMBNAIL_PRELOAD_LIMIT = 40

export function preloadThumbnails(
  archives: ArchiveItem[],
  folders?: readonly LibraryFolder[],
  immediate = false,
) {
  if (typeof window === "undefined") return
  const archiveUrls = archives
    .slice(0, THUMBNAIL_PRELOAD_LIMIT)
    .filter((archive) => archive.has_thumbnail !== false)
    .map((archive) => archive.thumbnail_url ?? api.archives.thumbnailUrl(archive.path))
  const folderUrls = (folders ?? [])
    .map((folder) => folder.previews?.[0]?.path)
    .filter((path): path is string => Boolean(path))
    .map((path) => api.archives.thumbnailUrl(path))
  const urls = [...archiveUrls, ...folderUrls].filter((url) => url && !preloadedThumbnails.has(url))
  if (!urls.length) return

  if (preloadedThumbnails.size + urls.length > MAX_PRELOADED_THUMBNAILS) {
    preloadedThumbnails.clear()
  }
  urls.forEach((url) => preloadedThumbnails.add(url))
  const preload = () => {
    urls.forEach((url) => {
      const image = new Image()
      image.decoding = "async"
      image.src = url
    })
  }
  if (immediate) {
    preload()
    return
  }
  const requestIdle = (window as unknown as {
    requestIdleCallback?: (callback: IdleRequestCallback, options?: IdleRequestOptions) => number
  }).requestIdleCallback
  if (requestIdle) {
    requestIdle(preload, { timeout: 200 })
  } else {
    globalThis.setTimeout(preload, 0)
  }
}

export function useArchives(lite = true, enabled = true) {
  const platform = usePlatform()
  const [, updateIdentity] = useState(0)
  const repository = useMemo(() => createArchiveRepository(platform), [platform])
  const cacheKey = `${archiveCacheScope()}:${platform.kind}:${lite ? "lite" : "full"}`
  const activeKey = useRef(cacheKey)
  activeKey.current = cacheKey
  const initialCache = archiveCache.get(cacheKey)
  const [archives, setArchives] = useState<ArchiveItem[]>(initialCache ?? [])
  const [loading, setLoading] = useState(initialCache === undefined)
  const [error, setError] = useState<string | null>(null)
  const loadedRef = useRef(initialCache !== undefined)

  const refresh = useCallback(async (silent = false) => {
    if (!enabled) return
    const showInitialLoader = !silent && !loadedRef.current
    try {
      if (showInitialLoader) setLoading(true)
      let request = archiveRequests.get(cacheKey)
      if (!request) {
        request = repository.list(lite)
        archiveRequests.set(cacheKey, request)
        const clearRequest = () => {
          if (archiveRequests.get(cacheKey) === request) archiveRequests.delete(cacheKey)
        }
        void request.then(clearRequest, clearRequest)
      }
      const items = await request
      archiveCache.set(cacheKey, items)
      if (activeKey.current !== cacheKey) return
      setArchives(items)
      preloadThumbnails(items)
      setError(null)
      if (platform.isNative && !silent) repository.triggerSync()
    } catch (e) {
      setError(String(e))
    } finally {
      if (activeKey.current === cacheKey) {
        loadedRef.current = true
        if (showInitialLoader) setLoading(false)
      }
    }
  }, [cacheKey, lite, enabled, platform.isNative, repository])

  const removeArchive = useCallback((path: string) => {
    setArchives((current) => {
      const next = current.filter((archive) => archive.path !== path)
      archiveCache.set(cacheKey, next)
      return next
    })
  }, [cacheKey])

  useEffect(() => {
    refresh()
  }, [refresh])

  useEffect(() => {
    const changed = (event: Event) => {
      const workspace = (event as CustomEvent<{ workspace_id?: string }>).detail?.workspace_id
      if (workspace) rememberArchiveWorkspace(archiveServerKey(), workspace)
      loadedRef.current = false
      setArchives([])
      setLoading(true)
      updateIdentity((value) => value + 1)
    }
    window.addEventListener("mpp:workspace-change", changed)
    window.addEventListener("mpp:connection-change", changed)
    window.addEventListener("mpp:offline-scope-change", changed)
    return () => {
      window.removeEventListener("mpp:workspace-change", changed)
      window.removeEventListener("mpp:connection-change", changed)
      window.removeEventListener("mpp:offline-scope-change", changed)
    }
  }, [])

  useEffect(() => {
    const reload = () => void refresh(true)
    window.addEventListener("mpp:library-refresh", reload)
    return () => window.removeEventListener("mpp:library-refresh", reload)
  }, [refresh])

  useEffect(() => {
    if (!platform.isNative) return
    const reload = () => void refresh(true)
    const resume = () => {
      repository.triggerSync()
      void refresh(true)
    }
    window.addEventListener("mpp:offline-library-change", reload)
    window.addEventListener("mpp:app-resume", resume)
    return () => {
      window.removeEventListener("mpp:offline-library-change", reload)
      window.removeEventListener("mpp:app-resume", resume)
    }
  }, [platform.isNative, refresh, repository])

  return { archives, loading, error, refresh, removeArchive }
}
