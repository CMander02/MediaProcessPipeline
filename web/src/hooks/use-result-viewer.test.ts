/** @vitest-environment jsdom */
import { act, cleanup, renderHook, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { useResultViewer } from "./use-result-viewer"

const mocks = vi.hoisted(() => {
  const archive = {
    path: "/library/fixture", title: "Fixture", task_id: null, processing: false,
    has_video: false, media_file: "/library/fixture/source.wav",
    metadata: { title: "Fixture", source_url: "https://example.com/source", extra: { subtitle_source: "asr", speaker_label_contract: 1 } },
  }
  return {
    archive,
    archives: [archive],
    adapter: { saveTextFile: vi.fn(), openExternal: vi.fn() },
    repository: { get: vi.fn(), readFile: vi.fn(), listFiles: vi.fn(() => []) },
    refresh: vi.fn(), updatePrefs: vi.fn(), prefs: {},
    saved: vi.fn(() => ({ activeTab: "summary", mediaTime: 12 })),
    updateMediaTime: vi.fn(), updateActiveTab: vi.fn(),
    write: vi.fn(), rename: vi.fn(),
    taskGet: vi.fn(), timeline: vi.fn(),
    renameSpeaker: vi.fn(),
    access: { online: true },
    sse: vi.fn(),
  }
})
vi.mock("@/platform/use-platform", () => ({ usePlatform: () => mocks.adapter }))
vi.mock("@/repositories/archive-repository", () => ({ createArchiveRepository: () => mocks.repository }))
vi.mock("@/hooks/use-app-access-context", () => ({ useAppAccess: () => ({ capabilities: { archive_mutation: true }, online: mocks.access.online }) }))
vi.mock("@/hooks/use-archives", () => ({ useArchives: () => ({ archives: mocks.archives, refresh: mocks.refresh }) }))
vi.mock("@/hooks/use-preferences", () => ({ usePreferences: () => ({ prefs: mocks.prefs, update: mocks.updatePrefs }) }))
vi.mock("@/hooks/use-view-position", () => ({ useViewPosition: () => ({ getSavedPosition: mocks.saved, updateMediaTime: mocks.updateMediaTime, updateActiveTab: mocks.updateActiveTab }) }))
vi.mock("@/hooks/use-task-sse", () => ({ useTaskSSE: (...args: unknown[]) => mocks.sse(...args) }))
vi.mock("@/lib/api", () => ({
  api: {
    filesystem: { mediaUrl: (value: string) => `media:${value}`, write: mocks.write },
    archives: { rename: mocks.rename },
    voiceprints: { renameTaskSpeaker: mocks.renameSpeaker },
    tasks: { get: mocks.taskGet, timeline: mocks.timeline },
  },
}))

const srt = "1\n00:00:00,000 --> 00:00:02,000\n[Speaker 1] Hello\n"

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
  mocks.repository.get.mockResolvedValue(mocks.archive)
  mocks.repository.readFile.mockImplementation(async (path: string) => {
    if (path.endsWith("summary.md")) return "# Summary"
    if (path.endsWith("mindmap.md")) return "# Map\n- First"
    if (path.endsWith("transcript.srt")) return srt
    return ""
  })
  mocks.rename.mockResolvedValue({ success: true })
  mocks.write.mockResolvedValue({ success: true })
  mocks.access.online = true
  mocks.renameSpeaker.mockReset()
  mocks.taskGet.mockResolvedValue({ id: "task-1", status: "completed", result: { output_dir: mocks.archive.path }, error: null })
  mocks.timeline.mockResolvedValue({ events: [] })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe("result viewer state", () => {
  it("keeps the previous summary and speaker review available after a rewrite failed", async () => {
    mocks.taskGet.mockResolvedValue({
      id: "task-1", status: "completed", error: null,
      result: { output_dir: mocks.archive.path, summary_rewrite: { status: "failed", error: "模型暂时不可用" } },
    })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.summaryRewriteError).toBe("模型暂时不可用"))
    await waitFor(() => expect(result.current.summary).toBe("# Summary"))
    await waitFor(() => expect(result.current.canReviewSpeakers).toBe(true))
    expect(result.current.taskError).toBeNull()
  })

  it("reloads task state when the workspace changes with the same task ID", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.taskStatus).toBe("completed"))
    mocks.taskGet.mockResolvedValue({ id: "task-1", status: "failed", result: { output_dir: mocks.archive.path }, error: "New workspace error" })

    act(() => window.dispatchEvent(new Event("mpp:offline-scope-change")))

    await waitFor(() => expect(result.current.taskStatus).toBe("failed"))
    expect(result.current.taskError).toBe("New workspace error")
  })

  it("ignores late generated files and SSE responses from the previous archive", async () => {
    let resolveOld!: (value: string) => void
    let resolveSse!: (value: string) => void
    const old = new Promise<string>((resolve) => { resolveOld = resolve })
    const sse = new Promise<string>((resolve) => { resolveSse = resolve })
    mocks.repository.get.mockImplementation(async (path: string) => ({ ...mocks.archive, path }))
    mocks.repository.readFile.mockImplementation((path: string) => path === "/A/summary.md" ? old
      : path === "/A/new-summary.md" ? sse : Promise.resolve(path === "/B/summary.md" ? "Summary B" : ""))
    const { result, rerender } = renderHook(({ path }) => useResultViewer({ archivePath: path, taskId: null }), { initialProps: { path: "/A" } })
    await waitFor(() => expect(result.current.archive?.path).toBe("/A"))
    act(() => {
      const handlers = mocks.sse.mock.calls.at(-1)?.[1] as { onFileReady: (event: unknown) => void }
      handlers.onFileReady({ file: "summary.md", path: "/A/new-summary.md" })
    })
    rerender({ path: "/B" })
    await waitFor(() => expect(result.current.summary).toBe("Summary B"))
    await act(async () => { resolveOld("Summary A"); resolveSse("Updated A") })
    expect(result.current.archive?.path).toBe("/B")
    expect(result.current.summary).toBe("Summary B")
  })

  it("keeps an unsaved draft when a newer transcript arrives over SSE", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    act(() => result.current.setSubtitles([{ ...result.current.subtitles[0], text: "My draft" }]))
    mocks.repository.readFile.mockResolvedValue(srt.replace("Hello", "Server version"))
    await act(async () => {
      const handlers = mocks.sse.mock.calls.at(-1)?.[1] as { onFileReady: (event: unknown) => void }
      handlers.onFileReady({ file: "transcript.srt", path: "/library/fixture/transcript.srt" })
    })
    expect(result.current.subtitles[0].text).toBe("My draft")
    expect(result.current.transcript).toBe(srt)
    expect(result.current.hasUnsavedTranscript).toBe(true)
  })

  it("preserves bracket annotations in an unpolished platform transcript", async () => {
    mocks.repository.get.mockResolvedValue({ ...mocks.archive, metadata: { extra: { subtitle_source: "platform", speaker_label_contract: 1 } } })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    expect(result.current.subtitles[0].speaker).toBeUndefined()
    expect(result.current.subtitles[0].text).toBe("[Speaker 1] Hello")
  })
  it.each([undefined, 5448.448])("keeps the media URL when archive edits change revision (duration %s)", async (duration) => {
    const archive = { ...mocks.archive, revision: 12, duration_seconds: duration }
    mocks.repository.get.mockResolvedValue(archive)
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    const expectedUrl = `media:/library/fixture/source.wav${duration === undefined ? "" : `?revision=${duration}`}`
    await waitFor(() => expect(result.current.mediaUrl).toBe(expectedUrl))
    mocks.repository.get.mockResolvedValue({
      ...archive,
      revision: 13,
      metadata: { ...archive.metadata, extra: { speaker_revision: 2 } },
    })
    await act(async () => {
      const handlers = mocks.sse.mock.calls.at(-1)?.[1] as { onFileReady: (event: unknown) => void }
      handlers.onFileReady({ file: "metadata.json" })
    })
    await waitFor(() => expect(result.current.archive?.revision).toBe(13))
    expect(result.current.mediaUrl).toBe(expectedUrl)
  })

  it("refreshes the media URL when its duration is corrected", async () => {
    mocks.repository.get.mockResolvedValue({ ...mocks.archive, revision: 12, duration_seconds: 5000 })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.mediaUrl).toBe("media:/library/fixture/source.wav?revision=5000"))
    mocks.repository.get.mockResolvedValue({ ...mocks.archive, revision: 13, duration_seconds: 5448.448 })
    await act(async () => {
      const handlers = mocks.sse.mock.calls.at(-1)?.[1] as { onFileReady: (event: unknown) => void }
      handlers.onFileReady({ file: "metadata.json" })
    })
    await waitFor(() => expect(result.current.mediaUrl).toBe("media:/library/fixture/source.wav?revision=5448.448"))
  })

  it("loads transcript, summary, mindmap and media through the archive repository", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.summary).toBe("# Summary"))
    expect(result.current.mindmap).toBe("# Map\n- First")
    expect(result.current.subtitles).toHaveLength(1)
    expect(result.current.mediaUrl).toBe("media:/library/fixture/source.wav")
    expect(result.current.activeTab).toBe("summary")
    expect(result.current.sourceHref).toBe("https://example.com/source")
  })

  it.each([
    ["https://www.youtube.com/watch?v=fixture&t=2s", "https://www.youtube.com/watch?v=fixture&t=95s"],
    ["https://youtu.be/fixture?si=shared", "https://youtu.be/fixture?si=shared&t=95s"],
    ["https://www.bilibili.com/video/BV1fixture?p=2", "https://www.bilibili.com/video/BV1fixture?p=2&t=95"],
    ["https://youtube.com.example.org/watch?v=fixture", "https://youtube.com.example.org/watch?v=fixture"],
  ])("opens %s on a timestamp click only when there is no local media", async (sourceUrl, expectedUrl) => {
    const timedSrt = "1\n00:01:35,500 --> 00:01:37,000\n[Speaker 1] Search result\n"
    const metadata = { ...mocks.archive.metadata, source_url: sourceUrl }
    mocks.repository.get.mockResolvedValue({ ...mocks.archive, media_file: null, metadata })
    mocks.repository.readFile.mockImplementation(async (path: string) => {
      if (path.endsWith("summary.md")) return "# Summary"
      if (path.endsWith("mindmap.md")) return "# Map\n- First"
      if (path.endsWith("transcript.srt")) return timedSrt
      return ""
    })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, startAt: 95.5 }))
    await waitFor(() => expect(result.current.transcript).toBe(timedSrt))
    expect(result.current.mediaUrl).toBeNull()
    expect(result.current.summary).toBe("# Summary")
    expect(result.current.mindmap).toBe("# Map\n- First")
    expect(result.current.activeTab).toBe("transcript")
    expect(result.current.currentSegmentIndex).toBe(0)
    expect(mocks.adapter.openExternal).not.toHaveBeenCalled()

    act(() => result.current.handleTimestampClick(95_500))

    expect(mocks.adapter.openExternal).toHaveBeenCalledExactlyOnceWith(expectedUrl)
  })

  it("keeps timestamp clicks in the viewer when the archive has media", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.mediaUrl).toBe("media:/library/fixture/source.wav"))
    const audio = document.createElement("audio")
    const unbind = result.current.bindMedia(audio)
    act(() => result.current.handleTimestampClick(1_500))
    expect(audio.currentTime).toBe(1.5)
    expect(mocks.adapter.openExternal).not.toHaveBeenCalled()
    vi.spyOn(audio, "pause").mockImplementation(() => {})
    unbind?.()
  })

  it("applies SSE file updates and saves an edited title", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path }))
    await waitFor(() => expect(result.current.displayTitle).toBe("Fixture"))
    mocks.repository.readFile.mockResolvedValue("# Updated summary")
    await act(async () => {
      const handlers = mocks.sse.mock.calls.at(-1)?.[1] as { onFileReady: (event: unknown) => void }
      handlers.onFileReady({ file: "summary.md", path: "/library/fixture/summary.md" })
    })
    await waitFor(() => expect(result.current.summary).toBe("# Updated summary"))
    act(() => result.current.setTitleDraft("Edited title"))
    await act(async () => { await result.current.commitTitle() })
    expect(mocks.rename).toHaveBeenCalledWith("/library/fixture", "Edited title")
    expect(result.current.displayTitle).toBe("Edited title")
  })

  it("waits for pending subtitle edits to be saved before renaming speakers", async () => {
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    act(() => result.current.setTranscriptEditing(true))
    await act(async () => { await result.current.handleRenameSpeaker("Speaker 1", "李华") })
    expect(mocks.renameSpeaker).not.toHaveBeenCalled()
    act(() => {
      result.current.setTranscriptEditing(false)
      result.current.setSubtitles([{ ...result.current.subtitles[0], text: "Edited draft" }])
    })
    await act(async () => { await result.current.handleRenameSpeaker("Speaker 1", "李华") })
    expect(result.current.hasUnsavedTranscript).toBe(true)
    expect(mocks.renameSpeaker).not.toHaveBeenCalled()
  })

  it("serializes manual renames until the server save finishes", async () => {
    let finishRename!: (value: unknown) => void
    mocks.renameSpeaker.mockImplementation(() => new Promise((resolve) => { finishRename = resolve }))
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    let pending!: Promise<void>
    act(() => { pending = result.current.handleRenameSpeaker("Speaker 1", "李华") })
    expect(result.current.renamingSpeaker).toBe(true)
    await act(async () => {
      await result.current.handleRenameSpeaker("Speaker 1", "张明")
    })
    expect(mocks.renameSpeaker).toHaveBeenCalledOnce()
    await act(async () => {
      finishRename({ status: "renamed", person_name: "李华" })
    })
    await act(async () => { await pending })
    expect(mocks.write).not.toHaveBeenCalled()
    expect(result.current.renamingSpeaker).toBe(false)
    expect(result.current.hasUnsavedTranscript).toBe(false)
    expect(result.current.subtitles[0].speaker).toBe("李华")
  })

  it("blocks additional renames while a name conflict is open and resolving", async () => {
    mocks.renameSpeaker.mockResolvedValueOnce({ status: "conflict", conflict_person_id: "person-2", conflict_person_name: "李华", conflict_sample_count: 2 })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    await act(async () => { await result.current.handleRenameSpeaker("Speaker 1", "李华") })
    expect(result.current.mergeInfo).not.toBeNull()
    await act(async () => { await result.current.handleRenameSpeaker("Speaker 1", "张明") })
    expect(mocks.renameSpeaker).toHaveBeenCalledOnce()
    let finishMerge!: (value: unknown) => void
    mocks.renameSpeaker.mockImplementationOnce(() => new Promise((resolve) => { finishMerge = resolve }))
    let pending!: Promise<void>
    act(() => { pending = result.current.resolveMerge("merge") })
    expect(result.current.renamingSpeaker).toBe(true)
    await act(async () => {
      await result.current.handleRenameSpeaker("Speaker 1", "张明")
      await result.current.resolveMerge("cancel")
    })
    expect(mocks.renameSpeaker).toHaveBeenCalledTimes(2)
    expect(result.current.mergeInfo).not.toBeNull()
    await act(async () => {
      finishMerge({ status: "merged", person_name: "李华" })
      await pending
    })
    expect(result.current.renamingSpeaker).toBe(false)
    expect(result.current.mergeInfo).toBeNull()
    expect(result.current.subtitles[0].speaker).toBe("李华")
  })

  it("keeps derived content fresh when speaker rename returns derived_content_stale false", async () => {
    mocks.renameSpeaker.mockResolvedValueOnce({
      status: "renamed",
      person_name: "李华",
      derived_content_stale: false,
      updated_files: ["transcript_polished.srt", "summary.md", "metadata.json"],
    })
    const { result } = renderHook(() => useResultViewer({ archivePath: mocks.archive.path, taskId: "task-1" }))
    await waitFor(() => expect(result.current.subtitles).toHaveLength(1))
    await act(async () => { await result.current.handleRenameSpeaker("Speaker 1", "李华") })
    expect(result.current.subtitles[0].speaker).toBe("李华")
    expect(result.current.derivedContentStale).toBe(false)
  })
})
