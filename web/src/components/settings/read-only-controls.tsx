import { useContext, type ComponentProps } from "react"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { SettingsReadOnly } from "./read-only"

export function SettingsButton({ disabled, ...props }: ComponentProps<typeof Button>) {
  const readOnly = useContext(SettingsReadOnly)
  return <Button {...props} disabled={readOnly || disabled} />
}

export function SettingsSwitch({ disabled, ...props }: ComponentProps<typeof Switch>) {
  const readOnly = useContext(SettingsReadOnly)
  return <Switch {...props} disabled={readOnly || disabled} />
}
