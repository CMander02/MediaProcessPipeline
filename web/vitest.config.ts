import { availableParallelism } from "node:os"
import { defineConfig, mergeConfig } from "vitest/config"
import viteConfig from "./vite.config"

export default mergeConfig(viteConfig, defineConfig({
  test: {
    pool: "threads",
    maxWorkers: Math.min(4, availableParallelism()),
    // Use the package's production bundle instead of opening every icon in each DOM worker.
    alias: { "@hugeicons/core-free-icons": "@hugeicons/core-free-icons/index.min" },
  },
}))
