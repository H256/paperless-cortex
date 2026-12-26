// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import DocumentsFiltersPanel from './DocumentsFiltersPanel.vue'

const baseProps = {
  tags: [] as { id: number | null; name: string }[],
  correspondents: [] as { id: number | null; name: string }[],
  ordering: '-date',
  selectedCorrespondent: '',
  selectedTag: '',
  dateFrom: '',
  dateTo: '',
  analysisFilter: 'all' as const,
  selectedReviewStatus: 'all' as const,
  modelFilter: '',
  searchQuery: '',
  pageSize: 20,
}

const buttonByLabel = (wrapper: ReturnType<typeof mount>, label: string) =>
  wrapper.findAll('button').find((button) => button.text().startsWith(label))

it('connects every filter field with its label', () => {
  const wrapper = mount(DocumentsFiltersPanel, { props: { ...baseProps, dateFrom: '2026-01-01' } })
  const fields = wrapper.findAll<HTMLInputElement | HTMLSelectElement>('input, select')
  expect(fields).toHaveLength(10)
  for (const field of fields) expect(field.element.labels?.length, field.html()).toBe(1)
  wrapper.unmount()
})

describe('DocumentsFiltersPanel presets', () => {
  it('offers the no-correspondent and import-date presets with their shortcuts', () => {
    const wrapper = mount(DocumentsFiltersPanel, { props: baseProps })
    expect(buttonByLabel(wrapper, 'No correspondent')?.text()).toContain('Alt+5')
    expect(buttonByLabel(wrapper, 'Use import date as issue date')?.text()).toContain('Alt+6')
    wrapper.unmount()
  })

  it('marks the presets active from the current filters', () => {
    const wrapper = mount(DocumentsFiltersPanel, {
      props: { ...baseProps, selectedCorrespondent: '-1', issueDateIsImportDate: true },
    })
    expect(buttonByLabel(wrapper, 'No correspondent')?.classes().join(' ')).toContain('indigo')
    expect(buttonByLabel(wrapper, 'Use import date as issue date')?.classes().join(' ')).toContain(
      'indigo',
    )
    expect(buttonByLabel(wrapper, 'Unreviewed')?.classes().join(' ')).not.toContain('indigo')
    wrapper.unmount()
  })

  it('is inactive for a real correspondent id', () => {
    const wrapper = mount(DocumentsFiltersPanel, {
      props: { ...baseProps, selectedCorrespondent: '42' },
    })
    expect(buttonByLabel(wrapper, 'No correspondent')?.classes().join(' ')).not.toContain('indigo')
    wrapper.unmount()
  })

  it('emits the preset keys for clicks and Alt+5 / Alt+6', async () => {
    const wrapper = mount(DocumentsFiltersPanel, { props: baseProps })

    await buttonByLabel(wrapper, 'No correspondent')?.trigger('click')
    await buttonByLabel(wrapper, 'Use import date as issue date')?.trigger('click')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '5', altKey: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '6', altKey: true }))

    expect(wrapper.emitted('applyPreset')).toEqual([
      ['no_correspondent'],
      ['import_date'],
      ['no_correspondent'],
      ['import_date'],
    ])
    wrapper.unmount()
  })

  it('shows library-wide counters on the presets that have one', () => {
    const wrapper = mount(DocumentsFiltersPanel, {
      props: {
        ...baseProps,
        presetCounts: { unreviewed: 120, needs_review: 3, no_correspondent: 7, import_date: 4 },
      },
    })
    expect(wrapper.get('[data-testid="preset-count-unreviewed"]').text()).toBe('120')
    expect(wrapper.get('[data-testid="preset-count-needs_review"]').text()).toBe('3')
    expect(wrapper.get('[data-testid="preset-count-no_correspondent"]').text()).toBe('7')
    expect(wrapper.get('[data-testid="preset-count-import_date"]').text()).toBe('4')
    // no counter is known for these
    expect(wrapper.find('[data-testid="preset-count-not_analyzed"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="preset-count-inbox"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows no counters while the summary is not available', () => {
    const wrapper = mount(DocumentsFiltersPanel, { props: baseProps })
    expect(wrapper.find('[data-testid^="preset-count-"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('DocumentsFiltersPanel search', () => {
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  const mountSearch = () => {
    const wrapper = mount(DocumentsFiltersPanel, { props: baseProps })
    const input = wrapper.get<HTMLInputElement>('input[type="text"]')
    // setValue() would also fire "change", which browsers only do on Enter or blur.
    const type = async (text: string) => {
      input.element.value = text
      await input.trigger('input')
    }
    return { wrapper, input, type }
  }

  it('searches once after typing, not for every character', async () => {
    const { wrapper, input, type } = mountSearch()
    for (const text of ['i', 'in', 'inv']) {
      await type(text)
      vi.advanceTimersByTime(100)
    }
    expect(input.element.value).toBe('inv')
    vi.advanceTimersByTime(300)
    expect(wrapper.emitted('update:searchQuery')).toEqual([['inv']])
    wrapper.unmount()
  })

  it('searches immediately on Enter or when the field is cleared', async () => {
    const { wrapper, input, type } = mountSearch()
    await type('inv')
    await input.trigger('change')
    expect(wrapper.emitted('update:searchQuery')).toEqual([['inv']])
    await wrapper.setProps({ searchQuery: 'inv' })
    await type('')
    expect(wrapper.emitted('update:searchQuery')).toEqual([['inv'], ['']])
    wrapper.unmount()
  })

  it('shows a value that was changed elsewhere and drops the pending input', async () => {
    const { wrapper, input, type } = mountSearch()
    await wrapper.setProps({ searchQuery: 'old' })
    await type('older')
    await wrapper.setProps({ searchQuery: '' })
    vi.advanceTimersByTime(1000)
    expect(input.element.value).toBe('')
    expect(wrapper.emitted('update:searchQuery')).toBeUndefined()
    wrapper.unmount()
  })
})
