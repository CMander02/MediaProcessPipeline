import { describe, expect, it } from "vitest"
import { archiveGridLayout } from "./archive-grid-layout"

describe("archiveGridLayout", () => {
  it.each([
    [1440, 960, 859, 5, 4],
    [1707, 912, 811, 7, 4],
    [1920, 960, 859, 7, 4],
    [1920, 1032, 931, 6, 4],
    [2048, 973, 872, 7, 4],
  ])("fits the expected desktop grid at %i × %i", (viewport, _height, gridHeight, columns, rows) => {
    const gridWidth = viewport - 32
    const infoHeight = 50.1875
    const layout = archiveGridLayout(gridWidth, gridHeight, infoHeight, viewport)
    const cardWidth = (gridWidth - (columns - 1) * 20) / columns
    const usedHeight = rows * (cardWidth * 304 / 535 + infoHeight) + (rows - 1) * layout.rowGap
    expect(layout).toMatchObject({ columns, pageSize: columns * rows })
    expect(gridHeight - usedHeight).toBeLessThan(1)
  })

  it("preserves the browser's 7 by 4 baseline", () => {
    expect(archiveGridLayout(2016, 860, 48.1875, 2048)).toMatchObject({ columns: 7, pageSize: 28 })
  })

  it("keeps the baseline density when another column cannot add a row", () => {
    expect(archiveGridLayout(1685, 715, 48.1875, 1717).columns).toBe(6)
    expect(archiveGridLayout(3808, 2000, 48.1875, 3840).columns).toBe(13)
    expect(archiveGridLayout(928, 410, 48.1875, 960)).toMatchObject({ columns: 3, rowGap: 16 })
  })

  it.each([
    [1024, 768, 629, 3],
    [960, 630, 521, 3],
    [768, 1024, 885, 2],
    [430, 932, 652, 2],
    [390, 844, 532, 2],
  ])("keeps responsive column counts at %i × %i", (viewport, _height, gridHeight, columns) => {
    expect(archiveGridLayout(viewport - 32, gridHeight, 48.1875, viewport).columns).toBe(columns)
  })

  it("keeps tablet rows together instead of stretching the space between them", () => {
    expect(archiveGridLayout(992, 676, 48.1875, 1024)).toMatchObject({ columns: 3, rowGap: 16 })
    expect(archiveGridLayout(736, 932, 48.1875, 768).rowGap).toBe(16)
  })

  it("fits complete rows without overflow across resizing and font changes", () => {
    for (const width of [390, 768, 1024, 1373, 1717, 2048]) {
      for (const infoHeight of [48.1875, 65]) {
        for (let height = 300; height <= 1100; height += 17) {
          const gridWidth = width - 32
          const layout = archiveGridLayout(gridWidth, height, infoHeight, width)
          const rows = layout.pageSize / layout.columns
          const cardWidth = (gridWidth - (layout.columns - 1) * (width >= 640 ? 20 : 12)) / layout.columns
          const used = rows * (cardWidth * 304 / 535 + infoHeight) + (rows - 1) * layout.rowGap
          expect(used).toBeLessThanOrEqual(height + 0.01)
          expect(layout.rowGap).toBeLessThanOrEqual(rows <= 2 ? 32 : 64)
        }
      }
    }
  })
})
