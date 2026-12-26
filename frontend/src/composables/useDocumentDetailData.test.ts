/* @vitest-environment jsdom */
import { expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'

type Pending = { id: number; resolve: (value: unknown) => void }
const pending = vi.hoisted(() => ({ document: [], pages: [], suggestions: [] }) as Record<string, Pending[]>)
const defer = (kind: string) => (id: number) =>
  new Promise((resolve) => pending[kind]!.push({ id, resolve }))

vi.mock('../services/documents', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getDocumentLocal: (id: number) => defer('document')(id),
  getPageTexts: (id: number) => defer('pages')(id),
  getSuggestions: (id: number) => defer('suggestions')(id),
}))

import { useDocumentDetailData } from './useDocumentDetailData'

it('ignores late responses of the document that was open before', async () => {
  let data!: ReturnType<typeof useDocumentDetailData>
  const Host = defineComponent({
    setup() {
      data = useDocumentDetailData()
      return () => h('div')
    },
  })
  mount(Host, { global: { plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]] } })
  const answer = async (kind: string, id: number, value: unknown) => {
    pending[kind]!.find((request) => request.id === id)!.resolve(value)
    await flushPromises()
  }

  void data.loadDocument(1)
  await flushPromises()
  void data.loadPageTexts(1)
  void data.loadSuggestions(1)
  void data.loadDocument(2)
  await flushPromises()
  await answer('document', 2, { id: 2, title: 'Second' })
  void data.loadPageTexts(2)
  void data.loadSuggestions(2)
  await flushPromises()
  await answer('pages', 2, { pages: [{ page: 1, text: 'second' }] })
  await answer('suggestions', 2, { suggestions: { paperless_ocr: { title: 'second' } } })

  await answer('document', 1, { id: 1, title: 'First' })
  await answer('pages', 1, { pages: [{ page: 1, text: 'first' }] })
  await answer('suggestions', 1, { suggestions: { paperless_ocr: { title: 'first' } } })

  expect(data.document.value?.id).toBe(2)
  expect(data.pageTexts.value.map((page) => page.text)).toEqual(['second'])
  expect(data.suggestions.value).toMatchObject({ paperless_ocr: { title: 'second' } })
  expect(data.loading.value).toBe(false)
})
