import { computed, reactive } from 'vue'

const size = reactive({ w: typeof window === 'undefined' ? 1440 : window.innerWidth, h: typeof window === 'undefined' ? 900 : window.innerHeight })

if (typeof window !== 'undefined') {
  const update = () => {
    size.w = window.innerWidth
    size.h = window.innerHeight
  }
  window.addEventListener('resize', update)
  window.addEventListener('orientationchange', update)
}

/** Portrait phone: the immersive one-item feed is the default home. */
export const isImmersive = computed(() => size.w < 640 && size.h > size.w)
/** Phone held sideways: full-bleed player, compact chrome. */
export const isCompactLandscape = computed(() => size.h < 520 && size.w > size.h)
export const isDesktop = computed(() => size.w >= 1100 && !isCompactLandscape.value)
export const viewport = size

export function prefersImmersiveHome(): boolean {
  return window.innerWidth < 640 && window.innerHeight > window.innerWidth
}
