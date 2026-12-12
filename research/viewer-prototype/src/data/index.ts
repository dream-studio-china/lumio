import { createFixtureAdapter } from './fixtureAdapter'
import type { ViewerAdapter } from './adapter'

/**
 * Scenario switches for reviewers, read once at boot from the URL:
 *   ?fault=vid_tide_11          the next eligibility check for that title fails once
 *   ?fault=vid_tide_11:always   every check for that title fails
 *   ?reset=1                    restore all synthetic accounts
 */
function faultsFromUrl(): Record<string, 'once' | 'always'> | undefined {
  if (typeof location === 'undefined') return undefined
  const raw = new URLSearchParams(location.search).getAll('fault')
  if (!raw.length) return undefined
  return Object.fromEntries(raw.map((f) => {
    const [id, mode] = f.split(':')
    return [id, mode === 'always' ? 'always' : 'once'] as const
  }))
}

export const api: ViewerAdapter = createFixtureAdapter({ faults: faultsFromUrl() })

if (typeof location !== 'undefined' && new URLSearchParams(location.search).has('reset')) api.reset()
