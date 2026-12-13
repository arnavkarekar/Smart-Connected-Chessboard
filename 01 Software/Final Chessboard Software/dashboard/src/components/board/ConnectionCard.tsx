/** Point the Pi at a board -- a real one over WiFi, or the built-in virtual one. */
import { useEffect, useState } from 'react'
import { Cpu, Link2, Link2Off, MonitorPlay, Wifi } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useBoard } from '@/context/BoardContext'

export function ConnectionCard() {
  const { snapshot, device, connectBoard, disconnectBoard, busy } = useBoard()
  const connection = snapshot?.connection
  const [host, setHost] = useState('chessboard.local')
  const [port, setPort] = useState('3232')
  const [simulate, setSimulate] = useState(true)

  useEffect(() => {
    if (!connection) return
    setHost(connection.host)
    setPort(String(connection.port))
    setSimulate(connection.simulate)
  }, [connection?.host, connection?.port, connection?.simulate])

  const live = !!device?.connected
  const firmware = typeof device?.info?.fw === 'string' ? device.info.fw : null

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2 pb-3">
        <CardTitle className="flex items-center gap-2">
          <Cpu className="size-4" /> Board connection
        </CardTitle>
        {live ? (
          <Badge variant="success">
            <Link2 /> Connected
          </Badge>
        ) : (
          <Badge variant="destructive">
            <Link2Off /> Not connected
          </Badge>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-start justify-between gap-4 rounded-lg border p-3">
          <div className="space-y-0.5">
            <Label htmlFor="simulate" className="flex items-center gap-1.5">
              <MonitorPlay className="size-4" /> Virtual board
            </Label>
            <p className="text-xs text-muted-foreground">
              A software board that speaks the same protocol, moves at the same
              millimetres per second, and reports the same events. Use it with
              no hardware attached.
            </p>
          </div>
          <Switch id="simulate" checked={simulate} onCheckedChange={setSimulate} />
        </div>

        <div className={simulate ? 'pointer-events-none opacity-50' : undefined}>
          <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
            <div className="space-y-1.5">
              <Label htmlFor="host">Board address</Label>
              <Input
                id="host"
                value={host}
                onChange={(event) => setHost(event.target.value)}
                placeholder="chessboard.local or 192.168.1.50"
                autoComplete="off"
                spellCheck={false}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="port">Port</Label>
              <Input
                id="port"
                value={port}
                onChange={(event) => setPort(event.target.value.replace(/\D/g, ''))}
                inputMode="numeric"
                className="tabular"
              />
            </div>
          </div>
          <p className="mt-1.5 text-xs text-muted-foreground">
            The ESP32-S3 advertises itself over mDNS, so <code>chessboard.local</code>{' '}
            usually works. If it does not, use the IP it prints on the serial console.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button
            disabled={busy}
            onClick={() =>
              void connectBoard({
                host,
                port: Number(port) || 3232,
                simulate,
              })
            }
          >
            <Wifi /> {live ? 'Reconnect' : 'Connect'}
          </Button>
          <Button variant="outline" disabled={!live || busy} onClick={() => void disconnectBoard()}>
            <Link2Off /> Disconnect
          </Button>
        </div>

        {firmware && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 border-t pt-3 text-xs">
            <dt className="text-muted-foreground">Firmware</dt>
            <dd className="font-mono">{firmware}</dd>
            {typeof device?.info?.ip === 'string' && (
              <>
                <dt className="text-muted-foreground">Board IP</dt>
                <dd className="font-mono">{device.info.ip}</dd>
              </>
            )}
            <dt className="text-muted-foreground">Transport</dt>
            <dd className="font-mono">{device?.transport ?? '—'}</dd>
            <dt className="text-muted-foreground">Homing</dt>
            <dd>{device?.info?.homing === false ? 'disabled in firmware' : 'available'}</dd>
          </dl>
        )}

        {device?.last_error && !live && (
          <p className="rounded-lg bg-destructive/10 p-2 text-xs text-destructive">
            {device.last_error}
          </p>
        )}
      </CardContent>
    </Card>
  )
}
