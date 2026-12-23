// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { LibraryPage } from "./library-page"
import { libraryStateFromParams, rememberLibraryArchive, useLibraryControls } from "@/hooks/use-library-controls"
import { goLibraryHistory, libraryHash, navigate, parseHash, previousHash, useRoute } from "@/lib/router"
import type { LibraryFolder } from "@/lib/library-types"
import type { ArchiveItem } from "@/repositories/archive-types"

const mocks = vi.hoisted(() => ({
  resolve: vi.fn(),
  refresh: vi.fn(),
  scrollIntoView: vi.fn(),
  updatePreferences: vi.fn(),
  server: "http://localhost",
  hasMore: false,
  totalOverride: 0,
  loadMore: vi.fn(),
  intersect: () => {},
  platform: { kind: "web", isNative: false },
}))

const archives: ArchiveItem[] = ["a", "b"].map((id) => ({
  archive_id: id,
  content_key: `content-${id}`,
  path: `/archives/${id}`,
  task_id: `task-${id}`,
  folder_id: "course",
  title: `视频 ${id}`,
  created_at: "2026-10-01",
  date: "2026-10-01",
  metadata: {},
  has_video: true,
  has_audio: false,
  has_image: false,
  has_thumbnail: false,
  has_transcript: true,
  has_summary: true,
  has_mindmap: false,
  media_file: null,
  duration_seconds: 10,
  analysis: {},
}))
const folders: LibraryFolder[] = [{
  id: "course", name: "课程", count: 2, source_collection_key: null,
  created_at: "2026-10-01", updated_at: "2026-10-01",
}]
const emptyArchives: ArchiveItem[] = []
const folderEntries = [{ kind: "folder", id: "course" }]

vi.mock("@/hooks/use-archive-page", () => ({
  useArchivePage: (query: { unclassified?: boolean; include_folders?: boolean }) => {
    const pageArchives = query.unclassified ? emptyArchives : archives
    return {
      archives: pageArchives,
      // Archive-only API responses may omit folders entirely.
      ...(query.include_folders ? { folders, entries: folderEntries } : {}),
      total: mocks.totalOverride || pageArchives.length + (query.include_folders ? folders.length : 0), loading: false,
      hasMore: mocks.hasMore, loadingMore: false, loadMore: mocks.loadMore,
      refresh: mocks.refresh, removeArchive: vi.fn(), lastReconciledAt: new Date().toISOString(),
    }
  },
}))
vi.mock("@/hooks/use-library-directory", () => ({
  useLibraryDirectory: () => ({ folders }),
  libraryDirectorySnapshot: () => ({ folders }),
  libraryChanged: vi.fn(),
}))
vi.mock("@/hooks/use-active-tasks", () => ({ useActiveTasks: () => ({ tasks: [] }), refreshActiveTasks: vi.fn() }))
vi.mock("@/hooks/use-app-access-context", () => ({
  useAppAccess: () => ({ online: true, capabilities: { archive_mutation: false } }),
}))
vi.mock("@/platform/use-platform", () => ({ usePlatform: () => mocks.platform }))
vi.mock("@/hooks/use-preferences", () => ({ usePreferences: () => ({ update: mocks.updatePreferences }) }))
vi.mock("@/lib/api", () => ({
  getApiClientConfig: () => ({ baseUrl: mocks.server }),
  api: { library: { resolve: mocks.resolve }, archives: { thumbnailUrl: () => "/thumbnail.jpg" }, tasks: {} },
}))
vi.mock("./result-page-complete", () => ({
  ResultPageComplete: ({ archivePath, onTarget }: {
    archivePath: string
    onTarget: (path: string, taskId: string) => void
  }) => <section aria-label="内容详情">
    <p>{archivePath}</p>
    <button onClick={() => onTarget("/archives/a-reprocessed", "task-a-reprocessed")}>切换处理版本</button>
  </section>,
}))
vi.mock("./result-page-live", () => ({ ResultPageLive: () => <section aria-label="处理中的内容" /> }))

// Keep LibraryPage, FilesPage, ArchiveCard, library controls and the router real.
// This shell follows the same route boundary as the app so a grid click must
// leave the library to display a standalone result.
function RoutedLibrary() {
  const route = useRoute()
  const library = useLibraryControls()
  if (route.page === "result") return <main aria-label="独立内容详情">{route.resultId}</main>
  if (route.page === "settings") return <main aria-label="设置页面" />
  return <LibraryPage filters={library} page={library.page} onPageChange={library.setPage} />
}

function viewport(width: number) {
  vi.stubGlobal("matchMedia", vi.fn((query: string) => ({
    matches: width < Number(query.match(/width < (\d+)px/)?.[1] ?? 0) || width <= Number(query.match(/max-width:\s*(\d+)px/)?.[1] ?? 0),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })))
}

function openLibrary(hash: string) {
  act(() => navigate(hash))
  return render(<RoutedLibrary />)
}

let observerRoot: Element | null = null
let session = 0
beforeEach(() => {
  vi.clearAllMocks()
  mocks.platform = { kind: "web", isNative: false }
  mocks.server = `http://localhost/session-${++session}`
  viewport(1440)
  HTMLElement.prototype.scrollIntoView = mocks.scrollIntoView
  mocks.hasMore = false
  mocks.totalOverride = 0
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} })
  mocks.resolve.mockImplementation(async (key: string) => ({
    archive: archives.find((archive) => archive.content_key === key) ?? null,
    task_id: archives.find((archive) => archive.content_key === key)?.task_id ?? null,
  }))
  act(() => navigate("#/settings"))
})

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe("library view navigation", () => {
  it("opens the latest Android result from the server before the offline cache exists", async () => {
    mocks.platform = { kind: "android", isNative: true }
    viewport(390)
    openLibrary("#/files?view=split&scope=all")
    fireEvent.click(screen.getByRole("button", { name: /视频 b/ }))
    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/b")
    expect(mocks.resolve).toHaveBeenCalledWith("content-b")
  })

  it("opens a grid card as a standalone result and preserves the grid location", async () => {
    const gridLocation = "#/files?q=video&folder=course"
    openLibrary(gridLocation)

    fireEvent.click(screen.getByText("视频 a").closest("button")!)

    expect(await screen.findByRole("main", { name: "独立内容详情" })).toBeTruthy()
    expect(parseHash(window.location.hash)).toMatchObject({
      page: "result", resultType: "archive", resultId: "/archives/a", taskId: "task-a",
    })
    expect(libraryHash()).toBe(gridLocation)
    expect(screen.queryByRole("complementary", { name: "文件列表" })).toBeNull()
    expect(mocks.resolve).not.toHaveBeenCalled()
    expect(mocks.updatePreferences).toHaveBeenCalledWith({ lastArchivePath: "/archives/a" })
  })

  it.each([390, 1024])("uses list → detail → list navigation at %i px without automatically opening an item", async (width) => {
    viewport(width)
    openLibrary("#/files?view=split&scope=all")

    expect(screen.getByRole("complementary", { name: "文件列表" })).toBeTruthy()
    expect(parseHash(window.location.hash).params.item).toBeUndefined()
    expect(mocks.resolve).not.toHaveBeenCalled()
    expect(screen.queryByRole("region", { name: "内容详情" })).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: /视频 b/ }))

    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/b")
    expect(parseHash(window.location.hash).params.item).toBe("content-b")
    expect(screen.queryByRole("complementary", { name: "文件列表" })).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))

    await waitFor(() => expect(parseHash(window.location.hash).params.item).toBeUndefined())
    expect(screen.getByRole("complementary", { name: "文件列表" })).toBeTruthy()
    expect(screen.queryByRole("region", { name: "内容详情" })).toBeNull()
    expect(screen.queryByRole("button", { name: "返回列表" })).toBeNull()
    expect(mocks.resolve).toHaveBeenCalledTimes(1)
  })

  it("renders an archive-only API response without folders and automatically opens the first item on desktop", async () => {
    openLibrary("#/files?view=split&scope=all")

    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/a")
    expect(screen.getByRole("complementary", { name: "文件列表" })).toBeTruthy()
    expect(screen.getByRole("button", { name: /视频 a/ }).getAttribute("aria-current")).toBe("true")
    expect(parseHash(window.location.hash).params.item).toBe("content-a")
    expect(screen.queryByRole("button", { name: "返回列表" })).toBeNull()
  })

  it.each(["split", "browse"])("returns from an expanded folder to the original %s root list without leaving the closed detail behind in Back history", async (view) => {
    viewport(390)
    const rootLocation = `#/files?view=${view}&q=course`
    openLibrary(rootLocation)
    fireEvent.click(screen.getByRole("button", { name: /课程/ }))
    fireEvent.click(screen.getByRole("button", { name: /视频 a/ }))

    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/a")
    expect(parseHash(window.location.hash).params).toMatchObject({ folder: "course", item: "content-a" })
    expect(previousHash()).toBe(rootLocation)

    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))

    await waitFor(() => expect(window.location.hash).toBe(rootLocation))
    expect(screen.getByRole("button", { name: /课程/ }).getAttribute("aria-expanded")).toBe("true")
    expect(screen.getByRole("button", { name: /视频 a/ })).toBeTruthy()
    expect(previousHash()).toBe("#/settings")

    act(() => goLibraryHistory("back"))
    expect(await screen.findByRole("main", { name: "设置页面" })).toBeTruthy()
    expect(window.location.hash).toBe("#/settings")
    expect(screen.queryByRole("region", { name: "内容详情" })).toBeNull()
  })

  it("keeps the original mobile list directly behind a detail after switching its processing version", async () => {
    viewport(390)
    const listLocation = "#/files?view=split&scope=all"
    openLibrary(listLocation)
    fireEvent.click(screen.getByRole("button", { name: /视频 a/ }))
    await screen.findByRole("region", { name: "内容详情" })
    expect(previousHash()).toBe(listLocation)

    fireEvent.click(screen.getByRole("button", { name: "切换处理版本" }))

    await waitFor(() => expect(screen.getByRole("region", { name: "内容详情" }).textContent).toContain("/archives/a-reprocessed"))
    expect(previousHash()).toBe(listLocation)
    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))

    await waitFor(() => expect(window.location.hash).toBe(listLocation))
    expect(screen.getByRole("complementary", { name: "文件列表" })).toBeTruthy()
    expect(screen.queryByRole("region", { name: "内容详情" })).toBeNull()
    expect(previousHash()).toBe("#/settings")
  })

  it("keeps the split list scroll position when opening an archive in an expanded folder", async () => {
    openLibrary("#/files?view=split")
    fireEvent.click(screen.getByRole("button", { name: /课程/ }))
    const list = document.querySelector<HTMLElement>("[data-split-scroll]")!
    fireEvent.scroll(list, { target: { scrollTop: 900 } })
    fireEvent.click(screen.getByRole("button", { name: /视频 b/ }))
    await screen.findByRole("region", { name: "内容详情" })
    expect(list.scrollTop).toBe(900)
  })

  it("loads from a sentinel rooted in the split scroll container and retains a fallback button", () => {
    mocks.hasMore = true
    vi.stubGlobal("IntersectionObserver", class {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void, options: { root: Element | null }) {
        observerRoot = options.root
        mocks.intersect = () => callback([{ isIntersecting: true }])
      }
      observe() {}
      disconnect() {}
    })
    openLibrary("#/files?view=split&scope=all")
    expect(observerRoot).toBe(document.querySelector("[data-split-scroll]"))
    act(() => mocks.intersect())
    expect(mocks.loadMore).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole("button", { name: "加载更多" }))
    expect(mocks.loadMore).toHaveBeenCalledTimes(2)
  })

  it("shows three numbered pages on phones and updates the active page", () => {
    viewport(390)
    mocks.totalOverride = 30
    openLibrary("#/files?scope=all")

    expect(screen.getAllByRole("link", { name: /第 \d+ 页/ }).map((link) => link.textContent)).toEqual(["1", "2", "3"])
    fireEvent.click(screen.getByRole("link", { name: "第 2 页" }))
    expect(screen.getByRole("link", { name: "第 2 页" }).getAttribute("aria-current")).toBe("page")
    expect(parseHash(window.location.hash).params.page).toBe("2")
  })

  it("restores the split list position and expanded folders after remount", () => {
    const first = openLibrary("#/files?view=split")
    fireEvent.click(screen.getByRole("button", { name: /课程/ }))
    fireEvent.scroll(document.querySelector("[data-split-scroll]")!, { target: { scrollTop: 810 } })
    first.unmount()
    render(<RoutedLibrary />)
    expect(document.querySelector("[data-split-scroll]")?.scrollTop).toBe(810)
    expect(screen.getByRole("button", { name: /课程/ }).getAttribute("aria-expanded")).toBe("true")
    expect(screen.getByRole("button", { name: /视频 b/ })).toBeTruthy()
  })

  it("navigates visible archives with arrow keys and j/k without moving past the ends", async () => {
    openLibrary("#/files?view=split&scope=all")
    await screen.findByRole("region", { name: "内容详情" })
    for (const key of ["ArrowDown", "j"]) {
      fireEvent.keyDown(window, { key })
      await waitFor(() => expect(parseHash(window.location.hash).params.item).toBe("content-b"))
    }
    fireEvent.keyDown(window, { key: "ArrowUp" })
    await waitFor(() => expect(parseHash(window.location.hash).params.item).toBe("content-a"))
    fireEvent.keyDown(window, { key: "k" })
    expect(parseHash(window.location.hash).params.item).toBe("content-a")
    expect(mocks.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" })
  })

  it.each(["input", "textarea", "select", "contenteditable", "menu", "dialog"])("does not navigate when %s is active", async (kind) => {
    openLibrary("#/files?view=split&scope=all")
    await screen.findByRole("region", { name: "内容详情" })
    const element = document.createElement(["input", "textarea", "select"].includes(kind) ? kind : "div")
    if (kind === "contenteditable") element.setAttribute("contenteditable", "true")
    if (kind === "menu" || kind === "dialog") element.setAttribute("role", kind)
    document.body.append(element)
    try {
      element.focus()
      fireEvent.keyDown(element, { key: "ArrowDown" })
      fireEvent.keyDown(element, { key: "j" })
      expect(parseHash(window.location.hash).params.item).toBe("content-a")
      expect(mocks.scrollIntoView).not.toHaveBeenCalled()
    } finally { element.remove() }
  })

  it("preserves folder, filters and the focused archive across view switches", async () => {
    function ViewButtons() {
      const library = useLibraryControls()
      return <><button onClick={() => library.setView("grid")}>Grid</button><button onClick={() => library.setView("split")}>Split</button></>
    }
    act(() => navigate("#/files?view=split&folder=course&q=video&media=video&item=content-b"))
    render(<><ViewButtons /><RoutedLibrary /></>)
    await screen.findByRole("region", { name: "内容详情" })
    fireEvent.click(screen.getByText("Grid"))
    await screen.findByTestId("archive-grid")
    expect(parseHash(window.location.hash).params).toMatchObject({ folder: "course", q: "video", media: "video" })
    expect(parseHash(window.location.hash).params.item).toBeUndefined()
    fireEvent.focus(document.querySelector('[data-archive-path="/archives/b"]')!)
    fireEvent.click(screen.getByText("Split"))
    await waitFor(() => expect(parseHash(window.location.hash).params.item).toBe("content-b"))
    expect(screen.getByRole("button", { name: /视频 b/ }).getAttribute("aria-current")).toBe("true")
  })

  it("opens the grid page containing the focused split archive", async () => {
    mocks.totalOverride = 100
    const hash = "#/files?folder=course"
    act(() => navigate(hash))
    rememberLibraryArchive(libraryStateFromParams(parseHash(hash).params), archives[1], 30)
    render(<RoutedLibrary />)
    await waitFor(() => expect(parseHash(window.location.hash).params.page).toBe("2"))
    expect(document.activeElement?.getAttribute("data-archive-path")).toBe("/archives/b")
  })

  it("opens a mobile detail link directly and clears its selected version when returning to the list", async () => {
    viewport(390)
    openLibrary("#/files?view=split&scope=all&item=content-a&attempt=%2Farchives%2Fa-older&viewerTask=task-old&generation=1")

    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/a-older")
    expect(screen.queryByRole("complementary", { name: "文件列表" })).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))

    await waitFor(() => expect(screen.getByRole("complementary", { name: "文件列表" })).toBeTruthy())
    expect(parseHash(window.location.hash).params).toEqual({ view: "split", scope: "all" })
    expect(screen.queryByRole("region", { name: "内容详情" })).toBeNull()
  })

  it("keeps processing-version navigation working when entered through an old browse link", async () => {
    openLibrary("#/files?view=browse&scope=all&item=content-a")

    expect((await screen.findByRole("region", { name: "内容详情" })).textContent).toContain("/archives/a")
    fireEvent.click(screen.getByRole("button", { name: "切换处理版本" }))

    await waitFor(() => expect(screen.getByRole("region", { name: "内容详情" }).textContent).toContain("/archives/a-reprocessed"))
    expect(parseHash(window.location.hash).params).toMatchObject({
      item: "content-a", attempt: "/archives/a-reprocessed", viewerTask: "task-a-reprocessed",
    })
    expect(parseHash(window.location.hash).params.generation).toBeTruthy()
  })
})
