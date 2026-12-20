/** @vitest-environment jsdom */

import { afterEach, describe, expect, it, vi } from "vitest"

import { api } from "@/lib/api"
import { archiveServerKey, rememberArchiveWorkspace } from "@/lib/archive-cache-scope"
import type { PlatformAdapter } from "@/platform"
import { createArchiveRepository, resolveOfflineFileUrl } from "@/repositories/archive-repository"

function nativePlatform(): PlatformAdapter {
  return {
    kind: "android",
    isNative: true,
    initialize: vi.fn(),
    getConnection: vi.fn(),
    connect: vi.fn(),
    clearToken: vi.fn(),
    clearConnection: vi.fn(),
    applyCapabilities: vi.fn((value) => value),
    getNetworkStatus: vi.fn(),
    openExternal: vi.fn(),
    download: vi.fn(),
    saveTextFile: vi.fn(),
    consumeSharedText: vi.fn(() => null),
    syncTheme: vi.fn(),
    getOfflineSyncStatus: vi.fn(),
    listOfflineArchives: vi.fn(async () => [{
      archive_id: "8e4969ed-508d-4510-a7de-94dcd9bf70f2",
      path: "offline://8e4969ed-508d-4510-a7de-94dcd9bf70f2",
      server_path: "D:\\MPP\\demo",
      title: "离线归档",
      date: "2026-08-09",
      created_at: "2026-08-09T12:00:00+08:00",
      has_transcript: true,
      has_summary: true,
      has_mindmap: false,
      has_video: true,
      has_audio: false,
      has_image: true,
      media_file: "D:\\MPP\\demo\\video.mp4",
      metadata: { title: "离线归档" },
      analysis: {},
      duration_seconds: 60,
      offline_files: [
        { relative_path: "thumbnail.jpg", sha256: "a", size: 10, mime: "image/jpeg", uri: "file:///private/thumbnail.jpg" },
        { relative_path: "images/00.jpg", sha256: "b", size: 20, mime: "image/jpeg", uri: "file:///private/images/00.jpg" },
      ],
    }]),
    getOfflineArchive: vi.fn(async () => null),
    readOfflineText: vi.fn(async (_archiveId, relativePath) => relativePath === "summary.md" ? "# 摘要" : ""),
    syncOfflineArchives: vi.fn(),
    clearOfflineArchives: vi.fn(),
    rebuildOfflineIndex: vi.fn(),
  } as PlatformAdapter
}

afterEach(() => vi.restoreAllMocks())

describe("Android ArchiveRepository", () => {
  it("looks up covers only for the visible page and keeps details out of the list", async () => {
    const platform = nativePlatform()
    const record = (await platform.listOfflineArchives())[0]
    vi.mocked(platform.listOfflineArchives).mockResolvedValue(["a", "b", "c"].map((id) => ({
      ...record, archive_id: id, title: id, path: "offline://" + id, offline_files: [],
    })))
    platform.getOfflineCovers = vi.fn().mockResolvedValue({ b: [record.offline_files![0]] })
    const repository = createArchiveRepository(platform)
    const page = await repository.listPage({ page: 2, page_size: 1, search: "", media: "all", source: "all", sort: "title_asc" }, true)
    expect(platform.getOfflineCovers).toHaveBeenCalledExactlyOnceWith(["b"])
    expect(platform.getOfflineArchive).not.toHaveBeenCalled()
    expect(repository.thumbnailUrl(page.archives[0])).toContain("thumbnail.jpg")
    expect(page.archives[0].offlineFiles).toEqual([])
  })

  it("reads only downloaded records before authentication even when Wi-Fi is available", async () => {
    const platform = nativePlatform()
    vi.mocked(platform.getNetworkStatus).mockResolvedValue(true)
    const request = vi.spyOn(api.archives, "page")
    const query = { page: 1, page_size: 12, search: "", source: "all", media: "all", sort: "created_desc" as const }
    const page = await createArchiveRepository(platform).listPage(query, true)
    expect(page.workspace_id).toBe("offline")
    expect(page.archives[0].offline).toBe(true)
    expect(platform.listOfflineArchives).toHaveBeenCalledWith(true)
    expect(platform.getNetworkStatus).not.toHaveBeenCalled()
    expect(request).not.toHaveBeenCalled()
  })

  it("shows the live server catalog including work not downloaded to the phone", async () => {
    const platform = nativePlatform()
    vi.mocked(platform.getNetworkStatus).mockResolvedValue(true)
    const page = { archives: [{ title: "云端新任务", processing: true }], folders: [{ id: "new-folder" }], total: 1 }
    const request = vi.spyOn(api.archives, "page").mockResolvedValue(page as never)
    const query = { page: 1, page_size: 12, search: "", source: "all", media: "all", sort: "created_desc" as const }
    await expect(createArchiveRepository(platform).listPage(query)).resolves.toBe(page)
    expect(request).toHaveBeenCalledWith(query)
    expect(platform.listOfflineArchives).not.toHaveBeenCalled()
  })

  it("falls back to downloaded files when the network is up but the server is down", async () => {
    const platform = nativePlatform()
    vi.mocked(platform.getNetworkStatus).mockResolvedValue(true)
    vi.spyOn(api.archives, "page").mockRejectedValue(new Error("unreachable"))
    const result = await createArchiveRepository(platform).listPage({ page: 1, page_size: 12, search: "", source: "all", media: "all", sort: "created_desc" })
    expect(result.workspace_id).toBe("offline")
    expect(result.archives[0].title).toBe("离线归档")
  })
  it("does not reuse a file URL from another workspace with the same archive ID", async () => {
    const server = archiveServerKey()
    const repository = createArchiveRepository(nativePlatform())
    rememberArchiveWorkspace(server, "workspace-A")
    const [archive] = await repository.list()
    expect(resolveOfflineFileUrl(archive.path, "images/00.jpg")).toContain("images/00.jpg")
    rememberArchiveWorkspace(server, "workspace-B")
    expect(resolveOfflineFileUrl(archive.path, "images/00.jpg")).toBeNull()
    rememberArchiveWorkspace(server, "workspace-A")
    expect(resolveOfflineFileUrl(archive.path, "images/00.jpg")).toContain("images/00.jpg")
  })
  it("filters and clamps offline pages using native records", async () => {
    const platform = nativePlatform()
    const [record] = await platform.listOfflineArchives()
    vi.mocked(platform.listOfflineArchives).mockResolvedValue([
      { ...record, archive_id: "a", title: "Zulu", metadata: { platform: "yt" } },
      { ...record, archive_id: "b", title: "Alpha", metadata: { platform: "youtube" } },
      { ...record, archive_id: "c", title: "Other", metadata: { platform: "bili" } },
    ])
    const result = await createArchiveRepository(platform).listPage({
      page: 99, page_size: 1, search: "", source: "youtube", media: "video", sort: "title_asc",
    })
    expect(result).toMatchObject({ total: 2, page: 2, workspace_id: "offline" })
    expect(result.archives.map(item => item.title)).toEqual(["Zulu"])
    expect(platform.syncOfflineArchives).not.toHaveBeenCalled()
  })

  it("maps the native SQLite record into the shared archive model", async () => {
    const repository = createArchiveRepository(nativePlatform())

    const [archive] = await repository.list()

    expect(archive.offline).toBe(true)
    expect(archive.server_path).toBe("D:\\MPP\\demo")
    expect(archive.thumbnail_url).toContain("thumbnail.jpg")
    expect(repository.listFiles(archive, "images")).toHaveLength(1)
    expect(resolveOfflineFileUrl(archive.path, "images/00.jpg")).toContain("images/00.jpg")
    await repository.list(true)
    expect(resolveOfflineFileUrl(archive.path, "images/00.jpg")).toContain("images/00.jpg")
    await expect(repository.readFile(`${archive.path}/summary.md`)).resolves.toBe("# 摘要")
  })

  it("keeps online result paths available inside the Android shell", async () => {
    const repository = createArchiveRepository(nativePlatform())
    const archive = { path: "D:\\MPP\\online", title: "在线归档" }
    const getArchive = vi.spyOn(api.archives, "get").mockResolvedValue({ archive } as never)
    const readFile = vi.spyOn(api.filesystem, "read").mockResolvedValue({ success: true, content: "在线摘要" })

    await expect(repository.get(archive.path)).resolves.toMatchObject(archive)
    await expect(repository.readFile(`${archive.path}\\summary.md`)).resolves.toBe("在线摘要")
    expect(getArchive).toHaveBeenCalledWith(archive.path)
    expect(readFile).toHaveBeenCalled()
  })
})
