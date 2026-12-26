/* @vitest-environment jsdom */
import { describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'

vi.mock('./views/DocumentDetailView.vue', () => ({ __esModule: true, default: { render: () => null } }))
vi.mock('./views/SearchView.vue', () => ({ __esModule: true, default: { render: () => null } }))

import { createAppRouter } from './router'

describe('router', () => {
  it('names the page in the browser tab', async () => {
    const router = createAppRouter(createMemoryHistory())
    await router.push('/search')
    expect(document.title).toBe('Search · Paperless-NGX Cortex')
    await router.push('/documents/42')
    expect(document.title).toBe('Document #42 · Paperless-NGX Cortex')
  })

  it('shows a page for unknown addresses', async () => {
    const router = createAppRouter(createMemoryHistory())
    await router.push('/no/such/page')
    expect(router.currentRoute.value.matched).toHaveLength(1)
    expect(document.title).toBe('Page not found · Paperless-NGX Cortex')
  })
})
