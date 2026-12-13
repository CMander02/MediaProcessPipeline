/** @vitest-environment jsdom */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { afterEach, expect, it, vi } from "vitest"
import { api, type SpeakerReviewPreview } from "@/lib/api"
import { SpeakerReviewDialog } from "./speaker-review-dialog"

vi.mock("@/lib/api", () => ({ api: { voiceprints: { speakerRepairPreview: vi.fn() } } }))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function props() {
  return {
    taskId: "task", hasPreview: false, disabled: false, onSeek: vi.fn(),
    onStart: vi.fn().mockResolvedValue(undefined), onApply: vi.fn().mockResolvedValue(undefined), onClose: vi.fn(),
  }
}

const preview: SpeakerReviewPreview = {
  run_id: "review-1", index_scope: "current_transcript",
  candidates: [4, 9].map((index) => ({
    index, timestamp: "00:00:04,250 --> 00:00:06,000",
    text: "[甲] 隔了多久？", old_speaker: "甲", proposed_speaker: "乙",
  })),
}

it("permits audio review only when the recording is available and validates the optional count", async () => {
  const handlers = props()
  render(<SpeakerReviewDialog {...handlers} mediaRef={{ current: document.createElement("audio") }} />)
  const count = screen.getByRole("spinbutton")
  fireEvent.change(count, { target: { value: 33 } })
  expect(screen.getByText("生成建议")).toBeDisabled()
  fireEvent.change(count, { target: { value: 2 } })
  fireEvent.click(screen.getByText("生成建议"))
  expect(handlers.onStart).toHaveBeenCalledWith("audio", 2)
  await waitFor(() => expect(handlers.onClose).toHaveBeenCalled())
})

it("supports text-only archives and surfaces setup failures without closing", async () => {
  const handlers = props()
  handlers.onStart.mockRejectedValue(new Error("请先配置润色模型"))
  render(<SpeakerReviewDialog {...handlers} />)
  expect(screen.queryByRole("spinbutton")).toBeNull()
  fireEvent.click(screen.getByText("生成建议"))
  expect(handlers.onStart).toHaveBeenCalledWith("all", undefined)
  expect(await screen.findByRole("alert")).toHaveTextContent("请先配置润色模型")
  expect(handlers.onClose).not.toHaveBeenCalled()
})

it("preselects nothing and submits only the edited row with its preview ID", async () => {
  vi.mocked(api.voiceprints.speakerRepairPreview).mockResolvedValue(preview)
  const handlers = props()
  render(<SpeakerReviewDialog {...handlers} hasPreview />)
  expect(await screen.findByText("应用所选（0）")).toBeDisabled()
  fireEvent.change(screen.getByLabelText("字幕 9 的说话人"), { target: { value: "  嘉宾  " } })
  expect(screen.getByLabelText("选择字幕 9")).toBeChecked()
  fireEvent.click(screen.getByText("应用所选（1）"))
  expect(handlers.onApply).toHaveBeenCalledWith({
    apply_preview: true, expected_run_id: "review-1", preview_indices: [9],
    assignments: [{ index: 9, speaker: "嘉宾" }],
  })
  await waitFor(() => expect(handlers.onClose).toHaveBeenCalled())
})

it("plays a cue on the existing player and stops at its end", async () => {
  vi.mocked(api.voiceprints.speakerRepairPreview).mockResolvedValue(preview)
  const handlers = props()
  const media = document.createElement("audio")
  media.play = vi.fn().mockResolvedValue(undefined)
  media.pause = vi.fn()
  render(<SpeakerReviewDialog {...handlers} hasPreview mediaRef={{ current: media }} />)
  fireEvent.click((await screen.findAllByText(/试听/))[0])
  expect(handlers.onSeek).toHaveBeenCalledWith(4250)
  expect(media.play).toHaveBeenCalled()
  media.currentTime = 6
  fireEvent.timeUpdate(media)
  expect(media.pause).toHaveBeenCalled()
  expect(screen.queryByText(/停止/)).toBeNull()
})

it("keeps selected cues across pages and does not silently accept a replaced preview", async () => {
  const candidates = Array.from({ length: 21 }, (_, i) => ({ ...preview.candidates[0], index: i + 1 }))
  vi.mocked(api.voiceprints.speakerRepairPreview).mockResolvedValue({ ...preview, candidates })
  const handlers = props()
  handlers.onApply.mockRejectedValue(new Error("复核候选已更新"))
  render(<SpeakerReviewDialog {...handlers} hasPreview />)
  fireEvent.click(await screen.findByLabelText("选择字幕 1"))
  fireEvent.click(screen.getByText("下一页"))
  fireEvent.click(screen.getByLabelText("选择字幕 21"))
  fireEvent.click(screen.getByText("应用所选（2）"))
  expect(await screen.findByRole("alert")).toHaveTextContent("复核候选已更新")
  expect(handlers.onApply.mock.calls[0][0].preview_indices).toEqual([1, 21])
  expect(handlers.onClose).not.toHaveBeenCalled()
})
