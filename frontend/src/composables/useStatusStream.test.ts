// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/vue-query'
import { useStatusStream } from './useStatusStream'

class FakeEventSource {
  static open = 0
  static created: FakeEventSource[] = []
  onmessage: unknown = null
  onerror: (() => void) | null = null
  constructor(readonly url: string) {
    FakeEventSource.open += 1
    FakeEventSource.created.push(this)
  }
  close() {
    FakeEventSource.open -= 1
  }
}
let hidden = false
const setHidden = (value: boolean) => {
  hidden = value
  document.dispatchEvent(new Event('visibilitychange'))
}
const stream = () => useStatusStream('/api', { applyStatus: vi.fn() } as never, new QueryClient())

beforeEach(() => {
  FakeEventSource.open = 0
  FakeEventSource.created = []
  hidden = false
  vi.useFakeTimers()
  vi.stubGlobal('EventSource', FakeEventSource)
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('holds a connection only while the tab is visible', () => {
  const { startStatusStream, stopStatusStream } = stream()
  startStatusStream()
  expect(FakeEventSource.open).toBe(1)
  setHidden(true)
  expect(FakeEventSource.open).toBe(0)
  setHidden(false)
  expect(FakeEventSource.open).toBe(1)

  stopStatusStream()
  setHidden(false)
  expect(FakeEventSource.open).toBe(0)
})

it('does not connect in a tab opened in the background or retry there', () => {
  const { startStatusStream, stopStatusStream } = stream()
  hidden = true
  startStatusStream()
  expect(FakeEventSource.open).toBe(0)
  setHidden(false)
  FakeEventSource.created[FakeEventSource.created.length - 1]?.onerror?.()
  setHidden(true)
  vi.advanceTimersByTime(10_000)
  expect(FakeEventSource.open).toBe(0)
  stopStatusStream()
})
