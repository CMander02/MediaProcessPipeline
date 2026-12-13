/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { AppShell } from "./app-shell"

const { openSearch } = vi.hoisted(() => ({ openSearch: vi.fn() }))

vi.mock("./desktop-header", () => ({ DesktopHeader: () => <div data-testid="desktop-header" /> }))
vi.mock("./history-buttons", () => ({ HistoryButtons: () => null }))
vi.mock("./mobile-bottom-nav", () => ({ MobileBottomNav: () => null }))
vi.mock("@/components/activity/activity-panel", () => ({ ActivityPanel: () => <button type="button">活动</button> }))
vi.mock("@/lib/search-store", () => ({ openSearch }))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe("mobile detail navigation", () => {
  it("keeps the full toolbar state when opening and closing it above a playing detail", () => {
    const back = vi.fn()
    render(<AppShell activePage="files" mobileDetail onMobileBack={back} mobileBackLabel="返回列表" runtimeControls={false} toolbar={<input aria-label="搜索文件" defaultValue="course" />}><div>播放内容</div></AppShell>)
    const input = screen.getByRole("textbox", { name: "搜索文件" })
    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))
    expect(back).toHaveBeenCalledOnce()
    fireEvent.click(screen.getByRole("button", { name: "展开顶部工具栏" }))
    expect(screen.queryByRole("navigation", { name: "内容导航" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "返回列表" }))
    expect(back).toHaveBeenCalledTimes(2)
    expect(screen.getByRole("textbox", { name: "搜索文件" })).toBe(input)
    fireEvent.click(screen.getByRole("button", { name: "收起顶部工具栏" }))
    expect(screen.getByRole("navigation", { name: "内容导航" })).toBeTruthy()
    expect(screen.getByRole("textbox", { name: "搜索文件" })).toBe(input)
    expect((input as HTMLInputElement).value).toBe("course")
  })
})

describe("single-row navigation", () => {
  it("keeps the location, filters, view and global search together", () => {
    const query = Object.assign(new EventTarget(), { matches: true })
    vi.stubGlobal("matchMedia", vi.fn(() => query))

    const { container } = render(
      <AppShell
        activePage="files"
        crumbs={<nav aria-label="文件位置" />}
        toolbar={<div role="search" aria-label="文件搜索与筛选" />}
        trailing={<div role="group" aria-label="文件视图" />}
      >
        <div>内容区</div>
      </AppShell>,
    )

    const topRow = container.querySelector("[data-title-bar-row]")
    expect(container.querySelectorAll("header > div")).toHaveLength(1)
    expect(topRow).toBeTruthy()
    expect(topRow?.contains(screen.getByTestId("desktop-header"))).toBe(true)

    const searchBtn = screen.getByRole("button", { name: "全局搜索" })
    expect(topRow?.contains(searchBtn)).toBe(true)
    fireEvent.click(searchBtn)
    expect(openSearch).toHaveBeenCalledOnce()

    expect(topRow?.contains(screen.getByRole("navigation", { name: "文件位置" }))).toBe(true)
    expect(topRow?.contains(screen.getByRole("search", { name: "文件搜索与筛选" }))).toBe(true)
    expect(topRow?.contains(screen.getByRole("group", { name: "文件视图" }))).toBe(true)
  })
})
