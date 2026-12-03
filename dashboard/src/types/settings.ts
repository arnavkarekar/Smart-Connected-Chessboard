export type ThemePreference = 'light' | 'dark' | 'system'
export type BoardThemeId = 'emerald' | 'walnut' | 'ocean' | 'slate'
export type PieceStyleId = 'classic' | 'ivory' | 'glyph'
export type OrientationPreference = 'auto' | 'white' | 'black'

export interface Settings {
  theme: ThemePreference
  boardTheme: BoardThemeId
  pieceStyle: PieceStyleId
  animations: boolean

  /** Where the Raspberry Pi's API lives. Empty means "same origin as this page". */
  apiBase: string
  defaultOrientation: OrientationPreference
  highlightLegalMoves: boolean
  /** Ask before sending a move to the board. On by default: moves are physical. */
  confirmMoves: boolean
  /** Let the engine take its turn without being asked. */
  autoEngine: boolean
  /** Show the planned route on the gantry view before it runs. */
  showPlannedPath: boolean
}
