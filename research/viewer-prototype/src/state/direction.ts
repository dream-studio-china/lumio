export type Direction = 'a' | 'b'

/** The comparison lives in the URL prefix (/a/ or /b/), never in the viewer interface. */
export function readDirection(pathname: string): Direction | null {
  const seg = pathname.split('/')[1]
  return seg === 'a' || seg === 'b' ? seg : null
}

export const direction: Direction =
  typeof location === 'undefined' ? 'a' : (readDirection(location.pathname) ?? 'a')
