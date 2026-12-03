import { lazy } from 'react'
import { Route, Routes } from 'react-router-dom'
import { Toaster } from 'sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { AppLayout } from '@/components/layout/AppLayout'
import { BoardProvider } from '@/context/BoardContext'
import { SettingsProvider, useSettings } from '@/context/SettingsContext'

const Play = lazy(() => import('@/pages/Play'))
const Board = lazy(() => import('@/pages/Board'))
const Sandbox = lazy(() => import('@/pages/Sandbox'))
const SettingsPage = lazy(() => import('@/pages/Settings'))
const NotFound = lazy(() => import('@/pages/NotFound'))

function ThemedToaster() {
  const { resolvedTheme } = useSettings()
  return <Toaster theme={resolvedTheme} richColors closeButton position="bottom-right" />
}

export default function App() {
  return (
    <SettingsProvider>
      <BoardProvider>
        <TooltipProvider delayDuration={300}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<Play />} />
              <Route path="board" element={<Board />} />
              <Route path="sandbox" element={<Sandbox />} />
              <Route path="settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
          <ThemedToaster />
        </TooltipProvider>
      </BoardProvider>
    </SettingsProvider>
  )
}
