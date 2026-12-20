// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { CommandSearch } from "@/components/search/command-search"
import { closeSearch, openSearch } from "@/lib/search-store"

const mocks = vi.hoisted(() => ({
  online: true,
  localPage: vi.fn(),
  page: vi.fn(),
  searchTranscripts: vi.fn(),
  navigate: vi.fn(),
  openComposer: vi.fn(),
}))
vi.mock("@/hooks/use-app-access-context", () => ({ useOnline: () => mocks.online }))
vi.mock("@/repositories/archive-repository", () => ({ createArchiveRepository: () => ({ listPage: mocks.localPage }) }))
vi.mock("@/lib/api", () => ({
  api: { archives: { page: mocks.page }, searchTranscripts: mocks.searchTranscripts },
}))
vi.mock("@/lib/router", () => ({ navigate: mocks.navigate, libraryHash: () => "#/files" }))
vi.mock("@/lib/composer-store", () => ({ openComposer: mocks.openComposer }))

const archivePath = "D:\\lib\\Building Anthropic"

beforeEach(() => {
  vi.clearAllMocks()
  mocks.online = true
  Element.prototype.scrollIntoView = vi.fn()
  mocks.page.mockResolvedValue({
    archives: [{ path: archivePath, title: "Building Anthropic", date: "2026-09-24", metadata: {} }],
  })
  mocks.searchTranscripts.mockResolvedValue({
    query: "anthropic",
    groups: [{
      path: archivePath, title: "Building Anthropic", count: 4,
      hits: [{ start_ms: 125_000, speaker: "Dario Amodei", text: "That's why we started Anthropic." }],
    }],
    speakers: [],
    indexing: false,
    progress: null,
  })
})
afterEach(() => {
  act(() => closeSearch())
  cleanup()
})

describe("global search", () => {
  it("searches local titles without transcript or server requests during startup", async () => {
    mocks.online = false
    mocks.localPage.mockResolvedValue({ archives: [{ path: "offline://demo", title: "雨水回用", date: "2026-11-20", metadata: {} }] })
    render(<CommandSearch />)
    act(() => openSearch())
    const input = await screen.findByPlaceholderText("搜索本机文件标题")
    fireEvent.change(input, { target: { value: "雨水" } })
    await screen.findByRole("group", { name: "标题" })
    expect(mocks.localPage).toHaveBeenCalledWith(expect.objectContaining({ search: "雨水" }), true)
    expect(mocks.page).not.toHaveBeenCalled()
    expect(mocks.searchTranscripts).not.toHaveBeenCalled()
    expect(screen.queryByText("新建处理")).toBeNull()
    fireEvent.keyDown(input, { key: "Enter" })
    expect(mocks.navigate).toHaveBeenCalledWith(expect.stringContaining(encodeURIComponent("offline://demo")))
  })

  it("opens with Ctrl+K and finds titles and transcript lines", async () => {
    render(<CommandSearch />)
    fireEvent.keyDown(window, { key: "k", ctrlKey: true })
    const input = await screen.findByRole("combobox", { name: "搜索" })

    fireEvent.change(input, { target: { value: "anthropic" } })

    await waitFor(() => expect(screen.getByText("4 处")).toBeTruthy())
    expect(mocks.searchTranscripts).toHaveBeenCalledWith("anthropic")
    expect(screen.getByRole("group", { name: "标题" })).toBeTruthy()
    expect(screen.getByText("2:05")).toBeTruthy()
  })

  it("opens a transcript line at its time with the keyboard", async () => {
    render(<CommandSearch />)
    act(() => openSearch())
    const input = await screen.findByRole("combobox", { name: "搜索" })
    fireEvent.change(input, { target: { value: "anthropic" } })
    await waitFor(() => expect(screen.getByText("4 处")).toBeTruthy())

    // No page matches, so the title comes first and the transcript line second.
    fireEvent.keyDown(input, { key: "ArrowDown" })
    fireEvent.keyDown(input, { key: "Enter" })

    expect(mocks.navigate).toHaveBeenCalledWith(`#/result/archive?path=${encodeURIComponent(archivePath)}&t=125`)
  })

  it("waits for two characters before searching transcripts", async () => {
    render(<CommandSearch />)
    act(() => openSearch())
    const input = await screen.findByRole("combobox", { name: "搜索" })
    fireEvent.change(input, { target: { value: "的" } })

    await waitFor(() => expect(mocks.page).toHaveBeenCalled())
    expect(mocks.searchTranscripts).not.toHaveBeenCalled()
    expect(screen.getByText("再输入一个字，同时搜索字幕内容")).toBeTruthy()
  })

  it("opens with Ctrl+F, keeps the input selected and respects local editing", async () => {
    render(<><textarea aria-label="编辑笔记" /><CommandSearch /></>)
    fireEvent.keyDown(screen.getByRole("textbox", { name: "编辑笔记" }), { key: "f", ctrlKey: true })
    expect(screen.queryByRole("dialog")).toBeNull()
    fireEvent.keyDown(window, { key: "f", ctrlKey: true })
    const input = await screen.findByRole<HTMLInputElement>("combobox", { name: "搜索" })
    fireEvent.change(input, { target: { value: "默认流程" } })
    fireEvent.keyDown(input, { key: "f", metaKey: true })
    expect(input.selectionStart).toBe(0)
    expect(input.selectionEnd).toBe(4)
    fireEvent.keyDown(input, { key: "Enter", isComposing: true })
    expect(mocks.navigate).not.toHaveBeenCalled()
    fireEvent.keyDown(input, { key: "Enter" })
    expect(mocks.navigate).toHaveBeenCalledWith("#/settings?group=pipeline&section=workflow")
  })

  it("runs scoped commands without searching the library or reporting a false empty result", async () => {
    render(<CommandSearch />)
    act(() => openSearch())
    fireEvent.click(await screen.findByRole("button", { name: "操作" }))
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "油管" } })
    await new Promise((resolve) => window.setTimeout(resolve, 250))
    expect(screen.getByRole("option", { name: "YouTube 字幕与登录" })).toBeTruthy()
    expect(screen.queryByText(/没有找到/)).toBeNull()
    expect(mocks.page).not.toHaveBeenCalled()
    expect(mocks.searchTranscripts).not.toHaveBeenCalled()
  })

  it("keeps title matches if subtitle search fails and searches across folders", async () => {
    mocks.searchTranscripts.mockRejectedValueOnce(new Error("timeout"))
    render(<CommandSearch />)
    act(() => openSearch())
    fireEvent.change(await screen.findByRole("combobox"), { target: { value: "Anthropic" } })
    await screen.findByRole("group", { name: "标题" })
    expect(screen.getByRole("status").textContent).toContain("字幕搜索暂时不可用")
    expect(mocks.page).toHaveBeenCalledWith(expect.objectContaining({ include_folders: false }))
    expect(screen.getByRole("combobox").getAttribute("aria-activedescendant")).toBe("command-result-0")
  })

  it("discards an outstanding result when the input is cleared", async () => {
    let reply!: (value: unknown) => void
    mocks.page.mockReturnValueOnce(new Promise((resolve) => { reply = resolve }))
    render(<CommandSearch />)
    act(() => openSearch())
    const input = await screen.findByRole("combobox")
    fireEvent.change(input, { target: { value: "课程" } })
    await waitFor(() => expect(mocks.page).toHaveBeenCalled())
    fireEvent.change(input, { target: { value: "" } })
    await act(async () => reply({ archives: [{ title: "旧结果", path: "old" }] }))
    expect(screen.queryByText("旧结果")).toBeNull()
    expect(screen.getByRole("listbox").getAttribute("aria-busy")).toBe("false")
  })

  it("runs page commands", async () => {
    render(<CommandSearch />)
    act(() => openSearch())
    const input = await screen.findByRole("combobox", { name: "搜索" })
    fireEvent.change(input, { target: { value: "新建" } })
    fireEvent.keyDown(input, { key: "Enter" })

    expect(mocks.openComposer).toHaveBeenCalled()
  })
})
