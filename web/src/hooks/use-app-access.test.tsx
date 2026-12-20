/** @vitest-environment jsdom */
import { useState, type ReactNode } from "react"
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { AppAccessBoundary } from "@/hooks/use-app-access"
import { useAppAccess } from "@/hooks/use-app-access-context"

const m = vi.hoisted(() => ({
  status: vi.fn(),
  capabilities: vi.fn(),
  platform: {
    isNative: true,
    getConnection: vi.fn(),
    getNetworkStatus: vi.fn(),
    getOfflineSyncStatus: vi.fn(),
    applyCapabilities: (value: unknown) => value,
  },
}))
vi.mock("@/lib/api", () => ({ api: { auth: { status: m.status }, capabilities: m.capabilities } }))
vi.mock("@/platform/use-platform", () => ({ usePlatform: () => m.platform }))
vi.mock("@/lib/router", () => ({ useRoute: () => ({ page: "files" }) }))
vi.mock("@/components/app-shell/app-shell", () => ({ AppShell: ({ children }: { children: ReactNode }) => children }))
vi.mock("@/components/native-connection", () => ({
  NativeConnectionScreen: ({ onCancel }: { onCancel?: () => void }) => <button onClick={onCancel}>连接设置</button>,
}))

const valid = { mode: "remote", authenticated: true, required: true }

function Reader() {
  const { online, authExpired, checkingConnection, capabilities, editConnection } = useAppAccess()
  const [page, setPage] = useState(1)
  return <>
    <span>{online ? "online" : authExpired ? "expired" : checkingConnection ? "checking" : "offline"}</span>
    <button disabled={!capabilities.url_submission}>提交</button>
    <button onClick={() => setPage(page + 1)}>第{page}页</button>
    <button onClick={editConnection}>编辑</button>
  </>
}
function start() {
  render(<AppAccessBoundary><Reader /></AppAccessBoundary>)
}

beforeEach(() => {
  vi.resetAllMocks()
  m.platform.isNative = true
  m.platform.getConnection.mockResolvedValue({ configured: true, serverUrl: "https://example.test" })
  m.platform.getNetworkStatus.mockResolvedValue(true)
  m.platform.getOfflineSyncStatus.mockResolvedValue({ archiveCount: 4 })
  m.status.mockResolvedValue(valid)
  m.capabilities.mockResolvedValue({ authenticated: true, url_submission: true })
})
afterEach(() => { cleanup(); vi.useRealTimers() })

it("uses a single lightweight access request on current servers, including on resume", async () => {
  m.capabilities.mockResolvedValue({ ...valid, url_submission: true })
  start()
  await screen.findByText("online")
  expect(m.capabilities).toHaveBeenCalledWith(expect.any(AbortSignal), false)
  m.capabilities.mockResolvedValue({ ...valid, authenticated: false })
  await act(async () => { window.dispatchEvent(new Event("mpp:app-resume")) })
  expect(screen.getByText("expired")).toBeTruthy()
  expect(m.capabilities).toHaveBeenCalledTimes(2)
  expect(m.status).not.toHaveBeenCalled()
})

it("leaves the local reader active without polling while the phone has no network", async () => {
  vi.useFakeTimers()
  m.platform.getNetworkStatus.mockResolvedValue(false)
  await act(async () => start())
  expect(screen.getByText("offline")).toBeTruthy()
  await act(async () => vi.advanceTimersByTimeAsync(60000))
  expect(m.capabilities).not.toHaveBeenCalled()
  await act(async () => { window.dispatchEvent(new Event("online")) })
  expect(screen.getByText("online")).toBeTruthy()
  expect(m.capabilities).toHaveBeenCalledTimes(1)
})

it("releases a hung request at timeout even if the native transport ignores abort", async () => {
  vi.useFakeTimers()
  let finish!: (value: typeof valid) => void
  m.capabilities.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
  await act(async () => start())
  expect(screen.getByText("checking")).toBeTruthy()
  await act(async () => vi.advanceTimersByTimeAsync(12000))
  expect(m.capabilities.mock.calls[0][0].aborted).toBe(true)
  expect(screen.getByText("offline")).toBeTruthy()
  await act(async () => vi.advanceTimersByTimeAsync(1000))
  expect(screen.getByText("online")).toBeTruthy()
  await act(async () => finish({ ...valid, authenticated: false }))
  expect(screen.getByText("online")).toBeTruthy()
})

it("opens a read-only local library immediately, coalesces resume events and preserves the reader on success", async () => {
  let finish!: (value: typeof valid) => void
  m.status.mockReturnValue(new Promise((resolve) => { finish = resolve }))
  start()
  await screen.findByText("checking")
  expect(screen.getByText("提交").hasAttribute("disabled")).toBe(true)
  fireEvent.click(screen.getByText("第1页"))
  act(() => {
    window.dispatchEvent(new Event("online"))
    window.dispatchEvent(new Event("mpp:app-resume"))
  })
  expect(m.status).toHaveBeenCalledTimes(1)
  expect(m.capabilities).toHaveBeenCalledTimes(1)
  await act(async () => finish(valid))
  expect(screen.getByText("online")).toBeTruthy()
  expect(screen.getByText("第2页")).toBeTruthy()
  expect(screen.getByText("提交").hasAttribute("disabled")).toBe(false)
})

it("keeps expired credentials read-only, allows cancelling connection setup, and hides the old scope", async () => {
  m.status.mockRejectedValue({ status: 401 })
  start()
  await screen.findByText("expired")
  expect(screen.getByText("提交").hasAttribute("disabled")).toBe(true)
  fireEvent.click(screen.getByText("编辑"))
  fireEvent.click(screen.getByText("连接设置"))
  await screen.findByText("expired")
  m.platform.getOfflineSyncStatus.mockResolvedValue({ archiveCount: 0 })
  await act(async () => { window.dispatchEvent(new Event("mpp:offline-scope-change")) })
  expect(screen.getByText("连接设置")).toBeTruthy()
  expect(screen.queryByText("第1页")).toBeNull()
})

it.each([true, false])("treats an initial HTTP 401 as sign-in, never as loss of connectivity (native %s)", async (native) => {
  m.platform.isNative = native
  m.platform.getOfflineSyncStatus.mockResolvedValue({ archiveCount: 0 })
  m.capabilities.mockRejectedValue({ status: 401 })
  start()
  await screen.findByText(native ? "连接设置" : "输入访问令牌")
  expect(screen.queryByText("当前处于离线状态")).toBeNull()
  expect(screen.queryByText("第1页")).toBeNull()
})

it("drops late access results after a server change and after a 401 during revalidation", async () => {
  let finish!: (value: typeof valid) => void
  m.status.mockReturnValueOnce(new Promise((resolve) => { finish = resolve })).mockResolvedValueOnce({ ...valid, authenticated: false })
  start()
  await screen.findByText("checking")
  await act(async () => { window.dispatchEvent(new Event("mpp:connection-change")) })
  expect(m.status.mock.calls[0][0].aborted).toBe(true)
  await act(async () => finish(valid))
  expect(screen.getByText("expired")).toBeTruthy()
  await act(async () => { window.dispatchEvent(new Event("online")) })
  expect(screen.getByText("online")).toBeTruthy()
  m.status.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
  act(() => {
    window.dispatchEvent(new Event("mpp:app-resume"))
    window.dispatchEvent(new CustomEvent("mpp:api-error", { detail: { status: 401 } }))
  })
  await act(async () => finish(valid))
  expect(screen.getByText("expired")).toBeTruthy()
})

it("does not start a protected view without local files, and can recover after a network failure", async () => {
  m.platform.getOfflineSyncStatus.mockResolvedValue({ archiveCount: 0 })
  m.status.mockRejectedValueOnce({ status: 0 })
  start()
  await screen.findByText("当前处于离线状态")
  expect(screen.queryByText("第1页")).toBeNull()
  fireEvent.click(screen.getByText("重新连接"))
  await waitFor(() => expect(screen.getByText("online")).toBeTruthy())
})
