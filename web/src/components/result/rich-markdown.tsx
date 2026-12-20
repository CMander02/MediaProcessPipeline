import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import remarkMath from "remark-math"
import rehypeKatex from "rehype-katex"
import rehypeHighlight from "rehype-highlight"
import "highlight.js/styles/github.css"
import "katex/dist/katex.min.css"

import type { MarkdownRendererProps } from "./markdown-renderer"

export default function RichMarkdown({ children, components, highlight }: MarkdownRendererProps) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={highlight ? [rehypeKatex, rehypeHighlight] : [rehypeKatex]}
      components={components}
    >
      {children}
    </ReactMarkdown>
  )
}
