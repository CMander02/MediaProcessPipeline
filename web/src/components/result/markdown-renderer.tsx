import { lazy, Suspense } from "react"
import ReactMarkdown, { type Components } from "react-markdown"
import remarkGfm from "remark-gfm"

const RichMarkdown = lazy(() => import("./rich-markdown"))

export interface MarkdownRendererProps {
  children: string
  components?: Components
  highlight?: boolean
}

export function MarkdownRenderer({ children, components, highlight = false }: MarkdownRendererProps) {
  const plain = <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{children}</ReactMarkdown>
  const math = children.includes("$") || /(?:`{3,}|~{3,})\s*math\b/.test(children)
  const code = highlight && /\t| {4}|`{3}|~{3}/.test(children)
  if (!math && !code) return plain
  return (
    <Suspense fallback={plain}>
      <RichMarkdown components={components} highlight={highlight}>{children}</RichMarkdown>
    </Suspense>
  )
}
