import { createRouter, type RouteRecordRaw, type RouterHistory } from 'vue-router'

const APP_TITLE = 'Paperless-NGX Cortex'

export const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/documents' },
  { path: '/documents', component: () => import('./views/DocumentsView.vue'), meta: { title: 'Documents' } },
  {
    path: '/documents/:id',
    component: () => import('./views/DocumentDetailView.vue'),
    props: true,
    meta: { title: 'Document' },
  },
  { path: '/dashboard', component: () => import('./views/DashboardView.vue'), meta: { title: 'Dashboard' } },
  { path: '/duplicates', component: () => import('./views/DuplicatesView.vue'), meta: { title: 'Duplicates' } },
  { path: '/search', component: () => import('./views/SearchView.vue'), meta: { title: 'Search' } },
  { path: '/queue', component: () => import('./views/QueueView.vue'), meta: { title: 'Queue' } },
  { path: '/logs', component: () => import('./views/LogInspectorView.vue'), meta: { title: 'Logs' } },
  {
    path: '/processing/continue',
    component: () => import('./views/ContinueProcessingView.vue'),
    meta: { title: 'Continue processing' },
  },
  { path: '/chat', component: () => import('./views/ChatView.vue'), meta: { title: 'Chat' } },
  { path: '/settings', component: () => import('./views/SettingsView.vue'), meta: { title: 'Settings' } },
  { path: '/operations', component: () => import('./views/MaintenanceView.vue'), meta: { title: 'Operations' } },
  { path: '/writeback', component: () => import('./views/WritebackDryRunView.vue'), meta: { title: 'Writeback' } },
  { path: '/writeback-dry-run', redirect: '/writeback' },
  {
    path: '/:pathMatch(.*)*',
    component: () => import('./views/NotFoundView.vue'),
    meta: { title: 'Page not found' },
  },
]

export const createAppRouter = (history: RouterHistory) => {
  const router = createRouter({ history, routes })
  router.afterEach((to) => {
    // The id tells several open document tabs apart.
    const id = typeof to.params.id === 'string' ? ` #${to.params.id}` : ''
    document.title = to.meta.title ? `${String(to.meta.title)}${id} · ${APP_TITLE}` : APP_TITLE
  })
  return router
}
