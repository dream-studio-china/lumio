export type Direction = 'a' | 'b'

/** GitHub Pages project sites serve everything below /<repo>/. BASE_URL always ends with a slash. */
const BASE = (import.meta.env.BASE_URL ?? '/').replace(/\/+$/, '')

function stripBase(pathname: string): string {
  return BASE && pathname.startsWith(`${BASE}/`) ? pathname.slice(BASE.length) : pathname
}

/** The comparison lives in the URL prefix (/a/ or /b/), never in the viewer interface. */
export function readDirection(pathname: string): Direction | null {
  const seg = stripBase(pathname).split('/')[1]
  return seg === 'a' || seg === 'b' ? seg : null
}

export const direction: Direction =
  typeof location === 'undefined' ? 'a' : (readDirection(location.pathname) ?? 'a')
