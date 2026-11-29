export function parentOf(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, "")
  const cut = Math.max(trimmed.lastIndexOf("\\"), trimmed.lastIndexOf("/"))
  if (cut < 0) return ""
  if (cut === 0) return trimmed[0]
  const parent = trimmed.slice(0, cut)
  return /^[A-Za-z]:$/.test(parent) ? parent + path[cut] : parent
}
