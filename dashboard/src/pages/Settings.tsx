import { useState } from 'react'
import { toast } from 'sonner'
import { RotateCcw, Save, Server } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { PageContainer } from '@/components/layout/PageContainer'
import { useBoard } from '@/context/BoardContext'
import { useSettings } from '@/context/SettingsContext'
import { BOARD_THEMES, PIECE_STYLES } from '@/lib/boardThemes'
import { api } from '@/services/api'
import type { BoardThemeId, PieceStyleId, ThemePreference } from '@/types/settings'

export default function Settings() {
  const { settings, update, reset } = useSettings()
  const { status, refresh, resync } = useBoard()
  const [apiBase, setApiBase] = useState(settings.apiBase)
  const [fen, setFen] = useState('')

  return (
    <PageContainer title="Settings" description="Where the Pi is, and how this page looks.">
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Server className="size-4" /> Raspberry Pi
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="apiBase">API address</Label>
              <div className="flex gap-2">
                <Input
                  id="apiBase"
                  value={apiBase}
                  onChange={(event) => setApiBase(event.target.value)}
                  placeholder="http://raspberrypi.local:8000"
                  spellCheck={false}
                  autoComplete="off"
                />
                <Button
                  onClick={() => {
                    update('apiBase', apiBase)
                    toast.success('Saved', { description: 'Reconnecting to the Pi…' })
                  }}
                >
                  <Save /> Save
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                Leave this empty when the dashboard is served by the Pi itself.
                Currently talking to <code>{api.origin}</code> — link is{' '}
                <strong>{status}</strong>.
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={() => void refresh()}>
              <RotateCcw /> Refresh now
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm">Appearance</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <Field label="Theme">
              <Select
                value={settings.theme}
                onValueChange={(value) => update('theme', value as ThemePreference)}
              >
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="system">System</SelectItem>
                  <SelectItem value="light">Light</SelectItem>
                  <SelectItem value="dark">Dark</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Field label="Board colours">
              <Select
                value={settings.boardTheme}
                onValueChange={(value) => update('boardTheme', value as BoardThemeId)}
              >
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(BOARD_THEMES).map(([id, theme]) => (
                    <SelectItem key={id} value={id}>
                      {theme.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="Pieces">
              <Select
                value={settings.pieceStyle}
                onValueChange={(value) => update('pieceStyle', value as PieceStyleId)}
              >
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(PIECE_STYLES).map(([id, label]) => (
                    <SelectItem key={id} value={id}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="Orientation">
              <Select
                value={settings.defaultOrientation}
                onValueChange={(value) =>
                  update('defaultOrientation', value as 'auto' | 'white' | 'black')
                }
              >
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">Automatic</SelectItem>
                  <SelectItem value="white">White at the bottom</SelectItem>
                  <SelectItem value="black">Black at the bottom</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Toggle
              label="Animations"
              checked={settings.animations}
              onChange={(value) => update('animations', value)}
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm">Playing</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <Toggle
              label="Confirm every move"
              hint="A move makes motors turn and pieces slide. On by default."
              checked={settings.confirmMoves}
              onChange={(value) => update('confirmMoves', value)}
            />
            <Toggle
              label="Highlight legal moves"
              checked={settings.highlightLegalMoves}
              onChange={(value) => update('highlightLegalMoves', value)}
            />
            <Toggle
              label="Engine moves on its own"
              hint="When off, press the button to let it take its turn."
              checked={settings.autoEngine}
              onChange={(value) => update('autoEngine', value)}
            />
            <Toggle
              label="Draw the planned route"
              hint="Shows the path a carried piece will take on the gantry view."
              checked={settings.showPlannedPath}
              onChange={(value) => update('showPlannedPath', value)}
            />
            <Button variant="outline" size="sm" onClick={reset}>
              <RotateCcw /> Reset these settings
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm">Fix a mismatch</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              The board has no sensors, so if a piece gets knocked over or moved
              by hand, the Pi will not know. Put the pieces where you want them,
              then tell the Pi what it is looking at.
            </p>
            <div className="space-y-1.5">
              <Label htmlFor="fen">Position (FEN)</Label>
              <Input
                id="fen"
                value={fen}
                onChange={(event) => setFen(event.target.value)}
                placeholder="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
                className="font-mono text-xs"
                spellCheck={false}
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={!fen.trim()}
                onClick={() => void resync(fen.trim())}
              >
                Replace the position
              </Button>
              <Button variant="outline" size="sm" onClick={() => void resync()}>
                It matches — carry on
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Replacing the position clears the move list, because the game that
              led to it no longer applies.
            </p>
          </CardContent>
        </Card>
      </div>
    </PageContainer>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <Label>{label}</Label>
      {children}
    </div>
  )
}

function Toggle({
  label, hint, checked, onChange,
}: {
  label: string
  hint?: string
  checked: boolean
  onChange: (value: boolean) => void
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="space-y-0.5">
        <Label>{label}</Label>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
      <Switch checked={checked} onCheckedChange={onChange} />
    </div>
  )
}
