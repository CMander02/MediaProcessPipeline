/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it } from "vitest"

import { MarkdownRenderer } from "./markdown-renderer"

afterEach(cleanup)

it("shows regular summaries immediately, including tables and custom links", () => {
  const source = "[资料](https://example.test)\n\n| 结果 |\n| --- |\n| 通过 |"
  render(<MarkdownRenderer highlight components={{ a: ({ children }) => <strong>{children}</strong> }}>{source}</MarkdownRenderer>)
  expect(screen.getByText("资料").tagName).toBe("STRONG")
  expect(screen.getByRole("table").textContent).toContain("通过")
})

it("loads equations and highlighted code only when needed and can switch back to plain text", async () => {
  const source = "数值 $a^2$\n\n~~~js\nconst count = 5\n~~~"
  const view = render(<MarkdownRenderer highlight>{source}</MarkdownRenderer>)
  await waitFor(() => expect(view.container.querySelector(".katex")).toBeTruthy(), { timeout: 5000 })
  expect(view.container.querySelector("code.hljs .hljs-keyword")?.textContent).toBe("const")
  view.rerender(<MarkdownRenderer>普通正文</MarkdownRenderer>)
  expect(view.container.textContent).toBe("普通正文")
})
