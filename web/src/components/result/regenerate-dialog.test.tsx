/** @vitest-environment jsdom */

import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { afterEach, expect, it, vi } from "vitest"
import { RegenerateDialog } from "./regenerate-dialog"

afterEach(cleanup)

it("submits just the summary with a trimmed one-off focus", () => {
  const onConfirm = vi.fn()
  render(<RegenerateDialog stage="summary" onStageChange={vi.fn()} onConfirm={onConfirm} pending={false} disabled={false} hasSummary />)
  expect(screen.getByText(/生成成功后才会替换/)).toBeInTheDocument()
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "  写明前提  " } })
  fireEvent.click(screen.getByRole("button", { name: "重写摘要" }))
  expect(onConfirm).toHaveBeenCalledWith({ from_step: "summary", summary_focus: "写明前提" })
})

it("warns before clearing later steps and never carries focus into a speaker rerun", () => {
  const onConfirm = vi.fn()
  render(<RegenerateDialog stage="speaker_review" onStageChange={vi.fn()} onConfirm={onConfirm} pending={false} disabled={false} hasSummary />)
  expect(screen.getByText(/立即清除/)).toBeInTheDocument()
  expect(screen.queryByRole("textbox")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "清除并重新处理" }))
  expect(onConfirm).toHaveBeenCalledWith({ from_step: "speaker_review", workflow: { speaker_review: true } })
})

it.each(["mindmap", "detail"] as const)("requests only the missing %s", (stage) => {
  const onConfirm = vi.fn()
  render(<RegenerateDialog stage={stage} onStageChange={vi.fn()} onConfirm={onConfirm} pending={false} disabled={false} hasSummary singleOutput />)
  expect(screen.queryByText(/立即清除/)).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: stage === "mindmap" ? "生成思维导图" : "生成详情" }))
  expect(onConfirm).toHaveBeenCalledWith({ from_step: stage })
})
