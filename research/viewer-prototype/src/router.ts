import { createRouter, createWebHistory } from 'vue-router'
import type { Direction } from './state/direction'
import { prefersImmersiveHome } from './state/viewport'

/**
 * The viewport at entry picks the default home: portrait phones open the feed, everything
 * else opens the catalog. Direct title, channel and episode links always win, and the
 * route never changes on rotation.
 */
export function createViewerRouter(direction: Direction) {
  return createRouter({
    history: createWebHistory(`${import.meta.env.BASE_URL}${direction}/`),
    scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
    routes: [
      { path: '/', name: 'home', redirect: () => (prefersImmersiveHome() ? { name: 'feed' } : { name: 'browse' }) },
      { path: '/browse', name: 'browse', component: () => import('./pages/BrowsePage.vue') },
      { path: '/feed/:videoId?', name: 'feed', component: () => import('./pages/FeedPage.vue') },
      { path: '/watch/:videoId', name: 'watch', component: () => import('./pages/WatchPage.vue') },
      { path: '/channel/:creatorId', name: 'channel', component: () => import('./pages/ChannelPage.vue') },
      { path: '/:rest(.*)*', redirect: { name: 'home' } },
    ],
  })
}
