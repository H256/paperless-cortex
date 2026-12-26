import { ApiError, extractDetail, UNREADABLE_RESPONSE } from '../services/http'

type OrvalLikeResponse = { data: unknown; status: number }

const notifyError = (message: string, detail?: string, status?: number) => {
  console.warn('API error', { message, detail, status })
  window.dispatchEvent(new CustomEvent('app-error', { detail: { message, detail, status } }))
}

export const unwrap = async <T>(promise: Promise<OrvalLikeResponse>): Promise<T> => {
  let res: OrvalLikeResponse
  try {
    res = await promise
  } catch (error) {
    // The generated client parses every body as JSON before it looks at the status.
    if (!(error instanceof SyntaxError)) throw error
    notifyError(UNREADABLE_RESPONSE)
    throw new ApiError(UNREADABLE_RESPONSE, 0)
  }
  if (res.status >= 200 && res.status < 300) {
    return res.data as T
  }
  const detail = extractDetail(res.data)
  const message = detail || `Request failed (${res.status})`
  notifyError(message, detail, res.status)
  throw new ApiError(message, res.status, detail)
}
