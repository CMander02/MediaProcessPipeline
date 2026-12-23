// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { useArchivePage } from "@/hooks/use-archive-page"
import { preloadThumbnails } from "@/hooks/use-archives"
import type { ArchiveItem, ArchivePage, ArchiveQuery } from "@/repositories/archive-types"

const mocks = vi.hoisted(() => ({ listPage: vi.fn(), triggerSync: vi.fn(), server: "", online: true,
  platform: { kind: "web", isNative: false } }))
vi.mock("@/platform/use-platform", () => ({ usePlatform: () => mocks.platform }))
vi.mock("@/hooks/use-app-access-context", () => ({ useOnline: () => mocks.online }))
vi.mock("@/repositories/archive-repository", () => ({ createArchiveRepository: () => mocks }))
vi.mock("@/hooks/use-archives", () => ({ preloadThumbnails: vi.fn() }))
vi.mock("@/lib/api", () => ({ getApiClientConfig: () => ({ baseUrl: mocks.server }) }))

const query: ArchiveQuery = { page: 1, page_size: 28, search: "", media: "all", source: "all", sort: "created_desc" }
let serverNumber = 0
function result(page = 1, workspace = "root-a"): ArchivePage {
  return { archives: [{ path: `${workspace}/${page}`, title: `Page ${page}` } as ArchiveItem],
    total: 56, page, page_size: 28, workspace_id: workspace, indexing: false,
    last_reconciled_at: null, revision: 1 }
}
beforeEach(() => {
  vi.clearAllMocks()
  mocks.online = true
  mocks.platform = { kind: "web", isNative: false }
  mocks.server = `http://localhost:18000/test-${++serverNumber}`
})
afterEach(cleanup)

describe("archive pagination requests", () => {
  it("keeps the local page visible during verification and rejects an older remote response after disconnect", async () => {
    mocks.online = false
    mocks.platform = { kind: "android", isNative: true }
    let finish!: (value: ArchivePage) => void
    const pending = new Promise<ArchivePage>((resolve) => { finish = resolve })
    mocks.listPage.mockImplementation((_query: ArchiveQuery, offline?: boolean) => offline ? Promise.resolve(result(1, "offline")) : pending)
    const view = renderHook(() => useArchivePage(query))
    await waitFor(() => expect(view.result.current.archives[0]?.path).toBe("offline/1"))
    expect(mocks.listPage).toHaveBeenCalledWith(query, true)
    expect(mocks.triggerSync).not.toHaveBeenCalled()
    mocks.online = true
    view.rerender()
    expect(view.result.current.archives[0]?.path).toBe("offline/1")
    expect(view.result.current.loading).toBe(false)
    expect(mocks.listPage).toHaveBeenLastCalledWith(query)
    mocks.online = false
    view.rerender()
    await act(async () => finish(result(1, "remote")))
    expect(view.result.current.archives[0]?.path).toBe("offline/1")
  })

  it("keeps empty archive and folder references stable while a page is loading", async () => {
    let resolve!: (page: ArchivePage) => void
    mocks.listPage.mockReturnValue(new Promise<ArchivePage>((done) => { resolve = done }))
    const hook = renderHook(() => useArchivePage(query))
    const { archives, folders } = hook.result.current
    expect(hook.result.current.loading).toBe(true)
    expect(archives).toEqual([])
    expect(folders).toEqual([])

    hook.rerender()

    expect(hook.result.current.loading).toBe(true)
    expect(hook.result.current.archives).toBe(archives)
    expect(hook.result.current.folders).toBe(folders)
    await act(async () => resolve(result()))
    expect(hook.result.current.loading).toBe(false)
  })

  it("loads responses without folders and keeps the empty folder reference stable after rerender", async () => {
    const page = result()
    mocks.listPage.mockResolvedValue(page)
    const hook = renderHook(() => useArchivePage(query))
    await waitFor(() => expect(hook.result.current.loading).toBe(false))
    const folders = hook.result.current.folders
    expect(hook.result.current.archives).toBe(page.archives)
    expect(folders).toEqual([])

    hook.rerender()

    expect(hook.result.current.archives).toBe(page.archives)
    expect(hook.result.current.folders).toBe(folders)
    expect(hook.result.current.loading).toBe(false)
    expect(mocks.listPage).toHaveBeenCalledTimes(1)
  })

  it("shares an in-flight page request between subscribers", async () => {
    let resolve!: (page: ArchivePage) => void
    mocks.listPage.mockReturnValue(new Promise<ArchivePage>((done) => { resolve = done }))
    const first = renderHook(() => useArchivePage(query))
    const second = renderHook(() => useArchivePage(query))
    expect(mocks.listPage).toHaveBeenCalledTimes(1)
    await act(async () => resolve(result()))
    expect(first.result.current.archives[0].title).toBe("Page 1")
    expect(second.result.current.archives[0].title).toBe("Page 1")
  })

  it("ignores a late response after the user changes pages", async () => {
    let first!: (page: ArchivePage) => void
    mocks.listPage.mockImplementation((value: ArchiveQuery) => value.page === 1
      ? new Promise<ArchivePage>((resolve) => { first = resolve }) : Promise.resolve(result(2)))
    const hook = renderHook((value: ArchiveQuery) => useArchivePage(value), { initialProps: query })
    hook.rerender({ ...query, page: 2 })
    await waitFor(() => expect(hook.result.current.archives[0]?.title).toBe("Page 2"))
    await act(async () => first(result(1)))
    expect(hook.result.current.archives[0].title).toBe("Page 2")
  })

  it("separates workspace and page-size caches", async () => {
    mocks.listPage.mockResolvedValue(result())
    const hook = renderHook((value: ArchiveQuery) => useArchivePage(value), { initialProps: query })
    await waitFor(() => expect(hook.result.current.loading).toBe(false))
    hook.rerender({ ...query, page_size: 14 })
    await waitFor(() => expect(mocks.listPage).toHaveBeenCalledWith({ ...query, page_size: 14 }))
    mocks.listPage.mockResolvedValue(result(1, "root-b"))
    act(() => window.dispatchEvent(new CustomEvent("mpp:workspace-change", { detail: { workspace_id: "root-b" } })))
    await waitFor(() => expect(hook.result.current.archives[0]?.path).toBe("root-b/1"))
    expect(mocks.listPage).toHaveBeenCalledTimes(3)
  })

  it("refreshes totals and accepts a clamped page after deleting the last item", async () => {
    mocks.listPage.mockResolvedValue(result(2))
    const hook = renderHook(() => useArchivePage({ ...query, page: 2 }))
    await waitFor(() => expect(hook.result.current.loading).toBe(false))
    expect(hook.result.current.page).toBe(2)
    mocks.listPage.mockResolvedValue({ ...result(1), total: 28 })
    act(() => hook.result.current.removeArchive())
    await waitFor(() => expect(hook.result.current.page).toBe(1))
    expect(hook.result.current.total).toBe(28)
  })

  it("leaves adjacent pages and images to the native viewport while syncing", async () => {
    mocks.platform = { kind: "android", isNative: true }
    mocks.listPage.mockResolvedValue(result())
    const hook = renderHook(() => useArchivePage(query, undefined, { prefetchAdjacent: true }))
    await waitFor(() => expect(hook.result.current.archives[0]?.title).toBe("Page 1"))
    expect(preloadThumbnails).not.toHaveBeenCalled()
    expect(mocks.listPage).toHaveBeenCalledTimes(1)
  })

  it("prefetches adjacent pages when prefetchAdjacent is enabled", async () => {
    mocks.listPage.mockImplementation(async (value: ArchiveQuery) => result(value.page))
    const hook = renderHook(
      (value: ArchiveQuery) => useArchivePage(value, undefined, { prefetchAdjacent: true }),
      { initialProps: query },
    )
    await waitFor(() => expect(hook.result.current.loading).toBe(false))
    await waitFor(() => expect(mocks.listPage).toHaveBeenCalledWith({ ...query, page: 2 }))
    hook.rerender({ ...query, page: 2 })
    expect(hook.result.current.archives[0]?.title).toBe("Page 2")
  })
})
