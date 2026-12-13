import { Suspense } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { Crown, Loader2, OctagonX, Wifi, WifiOff } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Tooltip } from '@/components/ui/tooltip'
import { useBoard } from '@/context/BoardContext'
import { cn } from '@/lib/utils'
import { ThemeToggle } from './ThemeToggle'
import { NAV_ITEMS, titleForPath } from './nav'

function Brand() {
  return (
    <div className="flex items-center gap-2 px-3 py-4">
      <span className="grid size-8 place-items-center rounded-lg bg-primary text-primary-foreground">
        <Crown className="size-4" />
      </span>
      <span className="leading-tight">
        <span className="block text-sm font-semibold">Smart Chessboard</span>
        <span className="block text-[11px] text-muted-foreground">CoreXY · ESP32-S3</span>
      </span>
    </div>
  )
}

/** Whether this browser can see the Pi, and whether the Pi can see the board. */
function LinkStatus() {
  const { status, device, game } = useBoard()
  const boardLive = !!device?.connected
  const machine = device?.state.state ?? 'offline'

  if (status !== 'live') {
    return (
      <Badge variant="destructive">
        {status === 'connecting' ? <Loader2 className="animate-spin" /> : <WifiOff />}
        {status === 'connecting' ? 'Reaching the Pi…' : 'Pi unreachable'}
      </Badge>
    )
  }
  return (
    <div className="flex items-center gap-1.5">
      <Tooltip content="This page's link to the Raspberry Pi">
        <Badge variant="success">
          <Wifi /> Pi
        </Badge>
      </Tooltip>
      <Tooltip content={boardLive ? `The Pi's link to the board (${machine})` : 'The Pi cannot reach the board'}>
        <Badge variant={boardLive ? (machine === 'error' ? 'destructive' : 'secondary') : 'destructive'}>
          {boardLive ? machine : 'no board'}
        </Badge>
      </Tooltip>
      {game?.dry_run && <Badge variant="warning">dry run</Badge>}
    </div>
  )
}

/**
 * Stop everything, from any page.
 *
 * Deliberately never disabled -- not while a move is running, not while the
 * dashboard thinks it is busy, not while the link is reconnecting. A stop
 * button you cannot press when something is going wrong is not a stop button,
 * and "busy" is exactly when it is needed. The board drops the magnet the
 * instant it arrives rather than decelerating with a piece in tow.
 */
function EmergencyStop({ className }: { className?: string }) {
  const { abort, device } = useBoard()
  return (
    <Tooltip content="Stop the gantry now and drop the magnet">
      <Button
        variant="destructive"
        size="sm"
        className={cn('gap-1.5 font-semibold', className)}
        aria-label="Emergency stop"
        disabled={!device?.connected}
        onClick={() => void abort()}
      >
        <OctagonX className="size-4" /> Emergency stop
      </Button>
    </Tooltip>
  )
}

export function AppLayout() {
  const { pathname } = useLocation()
  return (
    <div className="flex min-h-dvh">
      <aside className="sticky top-0 hidden h-dvh w-56 shrink-0 flex-col border-r bg-sidebar text-sidebar-foreground md:flex">
        <Brand />
        <nav className="flex flex-col gap-0.5 px-2">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-sidebar-accent text-foreground'
                    : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-foreground',
                )
              }
            >
              <item.icon className="size-4" />
              {item.label}
            </NavLink>
          ))}
          <EmergencyStop className="mt-2 w-full justify-start gap-2.5 px-3 py-2" />
        </nav>
        <div className="mt-auto border-t border-sidebar-border p-3 text-[11px] text-muted-foreground">
          The Pi keeps the position. The board reports whether each piece
          actually moved.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-background/85 px-4 backdrop-blur">
          <h1 className="text-sm font-semibold md:text-base">{titleForPath(pathname)}</h1>
          <nav className="flex gap-1 md:hidden">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  cn(
                    'grid size-9 place-items-center rounded-lg',
                    isActive ? 'bg-accent text-foreground' : 'text-muted-foreground',
                  )
                }
                aria-label={item.label}
              >
                <item.icon className="size-4" />
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <LinkStatus />
            <EmergencyStop className="[&>svg]:size-4 md:hidden" />
            <ThemeToggle />
          </div>
        </header>
        <main className="min-w-0 flex-1">
          <Suspense
            fallback={
              <div className="grid h-64 place-items-center">
                <Loader2 className="size-6 animate-spin text-muted-foreground" />
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
