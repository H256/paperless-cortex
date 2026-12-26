import { beforeEach, describe, expect, it, vi } from 'vitest'

const listTags = vi.fn()
vi.mock('@/api/generated/client', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  listTagsTagsGet: (params: unknown) => listTags(params),
}))

import { getTags } from './documents'

describe('getTags', () => {
  beforeEach(() => listTags.mockReset())

  it('reads every page, so that no tag is shown as an id', async () => {
    listTags
      .mockResolvedValueOnce({ status: 200, data: { count: 3, next: '?page=2', results: [{ id: 1 }, { id: 2 }] } })
      .mockResolvedValueOnce({ status: 200, data: { count: 3, next: null, results: [{ id: 3 }] } })

    expect((await getTags()).results.map((tag) => tag.id)).toEqual([1, 2, 3])
    expect(listTags.mock.calls.map(([params]) => params.page)).toEqual([1, 2])
  })

  it('stops at an empty page', async () => {
    listTags.mockResolvedValue({ status: 200, data: { count: 0, next: '?page=2', results: [] } })
    expect((await getTags()).results).toEqual([])
    expect(listTags).toHaveBeenCalledOnce()
  })
})
