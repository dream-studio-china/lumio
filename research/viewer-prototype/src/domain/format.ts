export function clock(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

export function compact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1).replace(/\.0$/, '')}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1).replace(/\.0$/, '')}K`
  return String(n)
}

export function ago(days: number): string {
  if (days < 1) return 'Today'
  if (days < 2) return 'Yesterday'
  if (days < 7) return `${Math.floor(days)} days ago`
  if (days < 30) {
    const w = Math.floor(days / 7)
    return `${w} week${w > 1 ? 's' : ''} ago`
  }
  const m = Math.floor(days / 30)
  return `${m} month${m > 1 ? 's' : ''} ago`
}

export function remaining(totalSec: number, positionSec: number): string {
  const left = Math.max(0, totalSec - positionSec)
  if (left < 60) return `${Math.ceil(left)} sec left`
  return `${Math.ceil(left / 60)} min left`
}

export function points(n: number): string {
  return `${n.toLocaleString('en-US')} ${Math.abs(n) === 1 ? 'point' : 'points'}`
}

export function accessDuration(hours?: number): string {
  if (!hours) return 'Yours to keep'
  if (hours % 24 === 0) {
    const d = hours / 24
    return `${d} ${d === 1 ? 'day' : 'days'}`
  }
  return `${hours} hours`
}

export function dateTime(ms: number): string {
  return new Date(ms).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export function date(ms: number): string {
  return new Date(ms).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

export const categoryLabel: Record<string, string> = {
  drama: 'Drama',
  travel: 'Travel',
  cooking: 'Cooking',
  documentary: 'Documentary',
  independent: 'Independent',
}
