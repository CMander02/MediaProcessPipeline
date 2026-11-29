const COVER_RATIO = 304 / 535

export function archiveGridLayout(width: number, height: number, infoHeight: number, viewportWidth: number) {
  const columnGap = viewportWidth >= 640 ? 20 : 12
  const minRowGap = viewportWidth >= 640 ? 16 : 12
  const baseColumns = viewportWidth >= 768
    ? Math.max(2, Math.floor((width + columnGap) / (260 + columnGap)))
    : 2

  const measure = (columns: number) => {
    const cardWidth = (width - (columns - 1) * columnGap) / columns
    const cardHeight = Math.ceil((cardWidth * COVER_RATIO + infoHeight) * 64) / 64
    const rows = Math.max(1, Math.floor((height + minRowGap) / (cardHeight + minRowGap)))
    const remaining = Math.max(0, height - rows * cardHeight - (rows - 1) * minRowGap)
    return { columns, rows, cardWidth, cardHeight, remaining }
  }

  let layout = measure(baseColumns)
  const wide = viewportWidth >= 1280
  if (wide) {
    const denser = measure(baseColumns + 1)
    if (denser.cardWidth >= 220 && denser.rows > layout.rows && layout.remaining - denser.remaining > height * 0.08) {
      layout = denser
    }
  }

  const rowGap = wide && layout.rows > 1
    ? Math.min(layout.rows === 2 ? 32 : 64, minRowGap + layout.remaining / (layout.rows - 1))
    : minRowGap

  return { columns: layout.columns, pageSize: layout.columns * layout.rows, rowGap }
}
