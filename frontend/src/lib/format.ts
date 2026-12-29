// Shared constants and formatting for the season views (2026-10-11).

/** The seasons STRATAI supports (Kanav, 2026-10-11): the newest is the season being played or prepared. */
export const SUPPORTED_SEASONS = [2027, 2026, 2025, 2024, 2023] as const

/** How long ago, in words a person reads at a glance. */
export function ageText(ms: number): string {
  const minutes = Math.max(0, Math.floor(ms / 60_000))
  if (minutes < 1) return 'less than a minute ago'
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  return `${Math.floor(hours / 24)} days ago`
}

/** A season as the pickers show it. One whose calendar year has not started yet is still being prepared. */
export function seasonOption(season: number, now: Date = new Date()): string {
  return season > now.getUTCFullYear() ? `${season} (preparing)` : String(season)
}

/** A value as returned, readably: numbers trimmed, numeric strings to 2 places, lists joined. Never invents one. */
export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(3).replace(/\.?0+$/, '')
  if (typeof value === 'string' && /^-?\d+\.\d+$/.test(value)) return Number(value).toFixed(2)
  if (Array.isArray(value)) return value.join(', ')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}
