/** @vitest-environment jsdom */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { afterEach, describe, expect, it, vi } from "vitest"

import { AppAccessContext, type AppAccessValue } from "@/hooks/use-app-access-context"
import { api } from "@/lib/api"
import { SettingsReadOnly } from "./read-only"
import { SettingsSaveErrors } from "./save-errors"
import { PathPickerRow, ProxySetting, SettingRow } from "./setting-controls"

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

// Radix selects open from the keyboard in jsdom and render their options only while open.
function choose(trigger: HTMLElement, option: string) {
  Element.prototype.scrollIntoView ??= () => {}
  fireEvent.keyDown(trigger, { key: "ArrowDown" })
  fireEvent.click(screen.getByRole("option", { name: option }))
}

describe("PathPickerRow", () => {
  const picker = (onSave: (key: string, value: unknown) => Promise<void>, pickerLabel: string, value = "") => (
    <PathPickerRow label="模型路径" settingKey="model_path" value={value} onSave={onSave}
      saving={{}} saved={{}} title="选择模型路径" pickerLabel={pickerLabel} />
  )

  it("browses drives, folders and files before saving the selection", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const drives = vi.spyOn(api.filesystem, "drives").mockResolvedValue({
      success: true, drives: [{ name: "C:", path: "C:/", is_dir: true }],
    })
    const browse = vi.spyOn(api.filesystem, "browse").mockImplementation(async (path) => ({
      success: true, path, items: path === "C:/"
        ? [{ name: "Models", path: "C:/Models", is_dir: true, size: null }]
        : [{ name: "qwen.gguf", path: "C:/Models/qwen.gguf", is_dir: false, size: 100 }],
    }))
    render(picker(onSave, "选择文件"))
    fireEvent.click(screen.getByRole("button", { name: "选择文件" }))
    expect(await screen.findByRole("dialog", { name: "选择模型路径" })).toBeInTheDocument()
    fireEvent.click(await screen.findByRole("button", { name: "C:" }))
    fireEvent.click(await screen.findByRole("button", { name: "Models" }))
    fireEvent.click(await screen.findByRole("button", { name: "qwen.gguf" }))
    expect(drives).toHaveBeenCalledOnce()
    expect(browse).toHaveBeenLastCalledWith("C:/Models", "all")
    expect(onSave).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "使用此路径" }))
    expect(onSave).toHaveBeenCalledWith("model_path", "C:/Models/qwen.gguf")
    expect(screen.getByLabelText("模型路径")).toHaveAttribute("title", "C:/Models/qwen.gguf")
  })

  it("offers manual entry when the server disables filesystem browsing", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const drives = vi.spyOn(api.filesystem, "drives")
    const access = { capabilities: { filesystem_browse: false } } as AppAccessValue
    render(<AppAccessContext.Provider value={access}>{picker(onSave, "选择文件夹")}</AppAccessContext.Provider>)
    fireEvent.click(screen.getByRole("button", { name: "选择文件夹" }))
    fireEvent.change(screen.getByRole("textbox", { name: "路径" }), { target: { value: "/long/server/path" } })
    fireEvent.click(screen.getByRole("button", { name: "使用此路径" }))
    expect(drives).not.toHaveBeenCalled()
    expect(onSave).toHaveBeenCalledWith("model_path", "/long/server/path")
  })

  it("shows the entire value while read-only", () => {
    const value = "/long/server/path/for/reading/the/full/path/qwen.gguf"
    const onSave = vi.fn()
    render(<SettingsReadOnly.Provider value>{picker(onSave, "选择文件", value)}</SettingsReadOnly.Provider>)
    expect(screen.getByText(value)).toHaveAttribute("title", value)
    expect(screen.queryByRole("button", { name: "选择文件" })).not.toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
  })
})

describe("ProxySetting", () => {
  it("maps system, none, and custom modes to the existing proxy setting", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const { rerender } = render(
      <ProxySetting
        label="代理"
        settingKey="network_proxy"
        value=""
        onSave={onSave}
        saving={{}}
        saved={{}}
      />,
    )

    const mode = screen.getByRole("combobox", { name: "代理模式" })
    expect(mode).toHaveTextContent("系统代理")

    choose(mode, "无代理")
    await waitFor(() => expect(onSave).toHaveBeenLastCalledWith("network_proxy", "direct"))

    rerender(
      <ProxySetting
        label="代理"
        settingKey="network_proxy"
        value="direct"
        onSave={onSave}
        saving={{}}
        saved={{}}
      />,
    )
    choose(screen.getByRole("combobox", { name: "代理模式" }), "自定义")
    const address = screen.getByRole("textbox", { name: "代理地址" })
    fireEvent.change(address, { target: { value: "http://localhost:7897" } })
    fireEvent.blur(address)

    await waitFor(() =>
      expect(onSave).toHaveBeenLastCalledWith("network_proxy", "http://localhost:7897"),
    )
  })

  it("says an empty value follows the global proxy, and what that is, when it inherits", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const { rerender } = render(
      <ProxySetting
        label="代理"
        settingKey="youtube_proxy"
        value=""
        inheritFrom={{ where: "存储与网络 › 网络", value: "http://user:secret@127.0.0.1:7897" }}
        onSave={onSave}
        saving={{}}
        saved={{}}
      />,
    )

    const mode = screen.getByRole("combobox", { name: "代理模式" })
    expect(mode).toHaveTextContent("跟随全局（http://127.0.0.1:7897）")
    expect(mode).not.toHaveTextContent("secret")
    expect(screen.getByText(/全局代理在「存储与网络 › 网络」里设置/)).toBeInTheDocument()

    choose(mode, "无代理")
    await waitFor(() => expect(onSave).toHaveBeenLastCalledWith("youtube_proxy", "direct"))

    rerender(
      <ProxySetting
        label="代理"
        settingKey="youtube_proxy"
        value="direct"
        inheritFrom={{ where: "存储与网络 › 网络", value: "" }}
        onSave={onSave}
        saving={{}}
        saved={{}}
      />,
    )
    choose(screen.getByRole("combobox", { name: "代理模式" }), "跟随全局（系统代理）")
    await waitFor(() => expect(onSave).toHaveBeenLastCalledWith("youtube_proxy", ""))
  })
})

describe("SettingRow", () => {
  const row = (onSave: (key: string, value: unknown) => Promise<void>, value = "30", masked = false) => (
    <SettingRow label="超时" settingKey="web_scrape_timeout" value={value} onSave={onSave} saving={{}} saved={{}} masked={masked} />
  )

  it("saves a change on blur or Enter, and only once", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(row(onSave))
    const field = screen.getByRole("textbox", { name: "超时" })

    fireEvent.blur(field)
    expect(onSave).not.toHaveBeenCalled()

    fireEvent.change(field, { target: { value: "45" } })
    fireEvent.keyDown(field, { key: "Enter" })
    fireEvent.blur(field)
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("web_scrape_timeout", "45"))
    expect(onSave).toHaveBeenCalledTimes(1)
  })

  it("can retry the same value when the server did not accept a save", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(row(onSave))
    const field = screen.getByRole("textbox", { name: "超时" })
    fireEvent.change(field, { target: { value: "45" } })
    fireEvent.blur(field)
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    fireEvent.keyDown(field, { key: "Enter" })
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(2))
  })

  it("puts the saved value back on Escape", () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(row(onSave))
    const field = screen.getByRole("textbox", { name: "超时" })

    fireEvent.change(field, { target: { value: "45" } })
    fireEvent.keyDown(field, { key: "Escape" })
    expect(field).toHaveValue("30")
    fireEvent.blur(field)
    expect(onSave).not.toHaveBeenCalled()
  })

  it("says 已保存 next to the field and undoes back to the old value", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const { rerender } = render(row(onSave))
    const field = screen.getByRole("textbox", { name: "超时" })

    fireEvent.change(field, { target: { value: "45" } })
    fireEvent.blur(field)
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("web_scrape_timeout", "45"))
    rerender(row(onSave, "45"))

    expect(await screen.findByRole("status")).toHaveTextContent("已保存")
    fireEvent.click(screen.getByRole("button", { name: "撤销" }))
    expect(onSave).toHaveBeenLastCalledWith("web_scrape_timeout", "30")
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("offers no undo for a masked secret", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const { container } = render(row(onSave, "sk-****", true))
    const field = container.querySelector("input") as HTMLInputElement

    fireEvent.change(field, { target: { value: "sk-new" } })
    fireEvent.blur(field)
    expect(await screen.findByRole("status")).toHaveTextContent("已保存")
    expect(screen.queryByRole("button", { name: "撤销" })).not.toBeInTheDocument()
  })

  it("shows why a save failed under the field instead of 已保存", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(
      <SettingsSaveErrors.Provider value={{ web_scrape_timeout: "超时必须是正整数" }}>
        {row(onSave)}
      </SettingsSaveErrors.Provider>,
    )
    const field = screen.getByRole("textbox", { name: "超时" })

    fireEvent.change(field, { target: { value: "-1" } })
    fireEvent.blur(field)
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(screen.getByText("没保存上：超时必须是正整数")).toBeInTheDocument()
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
    expect(field).toHaveValue("-1")
  })
})
