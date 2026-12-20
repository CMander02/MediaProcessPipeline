import { Capacitor } from "@capacitor/core"

import { api } from "@/lib/api"
import type { PlatformAdapter, OfflineArchiveFile, OfflineArchiveRecord } from "@/platform"
import type { ArchiveItem, ArchivePage, ArchiveQuery, OfflineFileDescriptor } from "@/repositories/archive-types"
import { queryLocalArchives } from "@/lib/archive-query"
import { archiveCacheScope } from "@/lib/archive-cache-scope"
import { libraryDirectorySnapshot } from "@/hooks/use-library-directory"

const OFFLINE_PREFIX = "offline://"
const COVER_NAMES = ["thumbnail.jpg", "thumbnail.webp", "thumbnail.png", "cover.jpg", "cover.webp", "cover.png"]
const activeSyncs = new Map<string, Promise<void>>()
const offlineFileCache = new Map<string, Map<string, string>>()

export interface ArchiveRepository {
  list(lite?: boolean): Promise<ArchiveItem[]>
  listPage(query: ArchiveQuery, localOnly?: boolean): Promise<ArchivePage>
  get(path: string): Promise<ArchiveItem | null>
  readFile(path: string): Promise<string>
  listFiles(archive: ArchiveItem, directory: string): OfflineFileDescriptor[]
  fileUrl(archive: ArchiveItem, relativePath: string): string | null
  thumbnailUrl(archive: ArchiveItem): string
  triggerSync(): void
}

export function isOfflineArchivePath(path: string): boolean {
  return path.startsWith(OFFLINE_PREFIX)
}

export function resolveOfflineFileUrl(archivePath: string, relativePath: string): string | null {
  const parsed = parseOfflinePath(archivePath)
  if (!parsed) return null
  return offlineFileCache.get(`${archiveCacheScope()}:${parsed.archiveId}`)?.get(normalizeRelativePath(relativePath)) ?? null
}

export function createArchiveRepository(platform: PlatformAdapter): ArchiveRepository {
  if (!platform.isNative) return createWebArchiveRepository()

  const normalize = (record: OfflineArchiveRecord, previewOnly = false): ArchiveItem => {
    const directory = libraryDirectorySnapshot()
    const contentKey = directory.archive_keys?.[String(record.archive_id)] ?? (record as unknown as ArchiveItem).content_key
    const offlineFiles = (record.offline_files ?? []).map((file) => ({
      relativePath: file.relative_path,
      url: Capacitor.convertFileSrc(file.uri),
      size: file.size,
      mime: file.mime,
    }))
    if (!previewOnly) {
      offlineFileCache.set(
        `${archiveCacheScope()}:${record.archive_id}`,
        new Map(offlineFiles.map((file) => [file.relativePath, file.url])),
      )
    }
    const thumbnailUrl = COVER_NAMES
      .map((candidate) => offlineFiles.find((file) => file.relativePath === candidate)?.url)
      .find(Boolean)
    return {
      ...(record as unknown as ArchiveItem),
      path: String(record.path),
      archive_id: String(record.archive_id),
      content_key: contentKey,
      folder_id: contentKey ? directory.members?.[contentKey] ?? null : null,
      last_processed_at: contentKey ? directory.processed_at?.[contentKey] ?? (record as unknown as ArchiveItem).last_processed_at : undefined,
      server_path: typeof record.server_path === "string" ? record.server_path : undefined,
      offline: true,
      offlineFiles,
      has_thumbnail: Boolean(thumbnailUrl),
      thumbnail_url: thumbnailUrl,
    }
  }

  const triggerSync = () => {
    const scope = archiveCacheScope()
    if (activeSyncs.has(scope)) return
    const sync = platform.syncOfflineArchives()
      .then(() => undefined)
      .catch(() => undefined)
      .finally(() => {
        activeSyncs.delete(scope)
        window.dispatchEvent(new Event("mpp:offline-library-change"))
      })
    activeSyncs.set(scope, sync)
  }

  return {
    async list(lite = false) {
      return (await platform.listOfflineArchives(lite)).map((item) => normalize(item, lite))
    },
    async listPage(query, localOnly = false) {
      // The server includes queued/failed work and folder changes which are not
      // part of the downloaded archive cache. Use that catalog while connected.
      try {
        if (!localOnly && await platform.getNetworkStatus()) return await api.archives.page(query)
      } catch {
        // Preserve offline browsing when the server cannot be reached.
      }
      const scope = archiveCacheScope()
      const records = await platform.listOfflineArchives(true)
      const items = records.map((item) => normalize(item, true))
      const page = queryLocalArchives(items, query, libraryDirectorySnapshot().folders)
      const ids = page.archives.flatMap((item) => item.archive_id && !item.thumbnail_url ? [item.archive_id] : [])
      if (ids.length && platform.getOfflineCovers) {
        const covers: Record<string, OfflineArchiveFile[]> = await platform.getOfflineCovers(ids).catch(() => ({}))
        for (const item of page.archives) {
          const files = covers[item.archive_id ?? ""]
          if (!files?.length) continue
          const cover = COVER_NAMES.map((name) => files.find((file) => file.relative_path === name)).find(Boolean)
          if (cover) {
            item.thumbnail_url = Capacitor.convertFileSrc(cover.uri)
            item.has_thumbnail = true
          }
        }
      }
      if (scope !== archiveCacheScope()) throw new Error("离线资料库已切换")
      return { ...page, workspace_id: "offline", revision: 0,
        last_reconciled_at: null, indexing: false }
    },
    async get(path) {
      const parsed = parseOfflinePath(path)
      if (!parsed) {
        try {
          return (await api.archives.get(path)).archive as ArchiveItem
        } catch {
          return null
        }
      }
      const record = await platform.getOfflineArchive(parsed.archiveId)
      return record ? normalize(record) : null
    },
    async readFile(path) {
      const parsed = parseOfflinePath(path)
      if (!parsed) {
        try {
          return (await api.filesystem.read(path)).content ?? ""
        } catch {
          return ""
        }
      }
      if (!parsed.relativePath) return ""
      try {
        return await platform.readOfflineText(parsed.archiveId, parsed.relativePath)
      } catch {
        return ""
      }
    },
    listFiles(archive, directory) {
      const prefix = `${directory.replace(/^\/+|\/+$/g, "")}/`
      return (archive.offlineFiles ?? []).filter((file) => file.relativePath.startsWith(prefix))
    },
    fileUrl(archive, relativePath) {
      if (!archive.offline) return api.filesystem.mediaUrl(relativePath)
      const normalized = normalizeRelativePath(relativePath)
      return archive.offlineFiles?.find((file) => file.relativePath === normalized)?.url ?? null
    },
    thumbnailUrl(archive) {
      if (!archive.offline) return api.archives.thumbnailUrl(archive.path)
      return archive.thumbnail_url ?? ""
    },
    triggerSync,
  }
}

function createWebArchiveRepository(): ArchiveRepository {
  return {
    listPage: (query) => api.archives.page(query),
    async list(lite = true) {
      const data = await api.archives.list({ lite })
      return (data.archives ?? []) as ArchiveItem[]
    },
    async get(path) {
      const data = await api.archives.get(path)
      return data.archive as ArchiveItem
    },
    async readFile(path) {
      try {
        return (await api.filesystem.read(path)).content ?? ""
      } catch {
        return ""
      }
    },
    listFiles() { return [] },
    fileUrl(_archive, relativePath) {
      return api.filesystem.mediaUrl(relativePath)
    },
    thumbnailUrl(archive) {
      return api.archives.thumbnailUrl(archive.path)
    },
    triggerSync() {},
  }
}

function parseOfflinePath(path: string): { archiveId: string; relativePath: string } | null {
  if (!isOfflineArchivePath(path)) return null
  const rest = path.slice(OFFLINE_PREFIX.length)
  const separator = rest.indexOf("/")
  if (separator < 0) return { archiveId: rest, relativePath: "" }
  return {
    archiveId: rest.slice(0, separator),
    relativePath: normalizeRelativePath(rest.slice(separator + 1)),
  }
}

function normalizeRelativePath(path: string): string {
  return path.replace(/\\/g, "/").replace(/^\.\//, "").replace(/^\/+/, "")
}
