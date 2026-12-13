import { CircuitBoard, FlaskConical, Settings, Swords, type LucideIcon } from 'lucide-react'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Play', icon: Swords },
  { to: '/board', label: 'Board', icon: CircuitBoard },
  { to: '/sandbox', label: 'Sandbox', icon: FlaskConical },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function titleForPath(pathname: string) {
  const match = NAV_ITEMS.find((item) =>
    item.to === '/' ? pathname === '/' : pathname.startsWith(item.to),
  )
  return match?.label ?? 'Not found'
}
