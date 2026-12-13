import { createContext } from "react"

/** A result owns its editor and actions, while the shell owns the single title row. */
export const ResultTitleTarget = createContext<HTMLDivElement | null | undefined>(undefined)
