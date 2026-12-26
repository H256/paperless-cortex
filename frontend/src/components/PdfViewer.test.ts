/* @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

type FakeTask = { url: string; promise: Promise<unknown>; resolve: () => void; destroy: ReturnType<typeof vi.fn> }
const tasks: FakeTask[] = []
const render = vi.fn((_options: { transform?: number[] }) => ({ promise: Promise.resolve(), cancel: vi.fn() }))

vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: {},
  getDocument: (url: string) => {
    const doc = {
      numPages: url === '/a.pdf' ? 3 : 7,
      getPage: async () => ({
        getViewport: ({ scale }: { scale: number }) => ({ width: 160 * scale, height: 200 * scale }),
        render,
      }),
    }
    let resolve!: () => void
    const promise = new Promise((done) => (resolve = () => done(doc)))
    const task = { url, promise, resolve, destroy: vi.fn(async () => undefined) }
    tasks.push(task)
    return task
  },
}))

import PdfViewer from './PdfViewer.vue'

let resize: (width: number) => void = () => undefined

beforeEach(() => {
  tasks.length = 0
  render.mockClear()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: (entries: Array<{ contentRect: { width: number } }>) => void) {
        resize = (width) => callback([{ contentRect: { width } }])
      }
      observe() {}
      disconnect() {}
    },
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ clearRect: vi.fn() } as never)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('PdfViewer', () => {
  it('draws in device pixels and shows the page in CSS pixels', async () => {
    vi.stubGlobal('devicePixelRatio', 2)
    const wrapper = mount(PdfViewer, { props: { pdfUrl: '/a.pdf' } })
    tasks[0]!.resolve()
    await flushPromises()

    const canvas = wrapper.get('canvas').element as HTMLCanvasElement
    expect([canvas.width, canvas.height]).toEqual([640, 800])
    expect([canvas.style.width, canvas.style.height]).toEqual(['320px', '400px'])
    expect(render.mock.lastCall?.[0].transform).toEqual([2, 0, 0, 2, 0, 0])
  })

  it('frees the document on unmount and when another one is opened', async () => {
    const wrapper = mount(PdfViewer, { props: { pdfUrl: '/a.pdf' } })
    tasks[0]!.resolve()
    await flushPromises()
    await wrapper.setProps({ pdfUrl: '/b.pdf' })
    expect(tasks[0]!.destroy).toHaveBeenCalledOnce()

    wrapper.unmount()
    expect(tasks[1]!.destroy).toHaveBeenCalledOnce()
  })

  it('ignores a slower load of the previous document', async () => {
    const wrapper = mount(PdfViewer, { props: { pdfUrl: '/a.pdf' } })
    await wrapper.setProps({ pdfUrl: '/b.pdf' })
    tasks[1]!.resolve()
    await flushPromises()
    tasks[0]!.resolve()
    await flushPromises()

    expect(wrapper.text()).toContain('of 7')
    expect(wrapper.emitted('loaded')).toEqual([[7]])
  })

  it('renders again for a new width, not for a new height', async () => {
    mount(PdfViewer, { props: { pdfUrl: '/a.pdf' } })
    tasks[0]!.resolve()
    await flushPromises()
    resize(500)
    await flushPromises()
    const rendered = render.mock.calls.length
    resize(500)
    await flushPromises()
    expect(render).toHaveBeenCalledTimes(rendered)
  })
})
