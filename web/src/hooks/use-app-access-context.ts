import { createContext, useContext } from "react"

import type { AuthStatus, Capabilities } from "@/lib/api"

export interface AppAccessValue {
  auth: AuthStatus
  capabilities: Capabilities
  refresh: () => Promise<void>
  online: boolean
  authExpired: boolean
  checkingConnection?: boolean
  editConnection?: () => void
}

export const AppAccessContext = createContext<AppAccessValue | null>(null)

// Shared data hooks are also used without the access boundary in standalone views.
export function useOnline() {
  return useContext(AppAccessContext)?.online ?? true
}

export function useAppAccess(): AppAccessValue {
  const value = useContext(AppAccessContext)
  if (!value) throw new Error("useAppAccess must be used inside AppAccessBoundary")
  return value
}
