export const SESSION_EXPIRED = 'session-expired'
export type Session = { username: string | null }

export type Status = 'recording' | 'completed' | 'interrupted'
export interface Segment {
  id: number
  seq: number
  text: string
  original_text: string
  start_ms: number
  end_ms: number
}
interface Base {
  id: string
  title: string
  status: Status
  duration_ms: number
  created_at: string
}
export interface ListItem extends Base { preview: string | null }
export interface Transcription extends Base { segments: Segment[] }
export interface Page { count: number; next: string | null; previous: string | null; results: ListItem[] }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const headers = new Headers()
  if (method !== 'GET') {
    const cookie = document.cookie.split('; ').find(part => part.startsWith('csrftoken='))
    if (cookie) headers.set('X-CSRFToken', cookie.slice('csrftoken='.length))
  }
  const form = body instanceof URLSearchParams
  if (body !== undefined && !form) headers.set('Content-Type', 'application/json')
  const res = await fetch(`/api/${path}`, {
    method, headers, credentials: 'same-origin',
    body: form ? body : JSON.stringify(body),
  })
  if (res.status === 403 && path !== 'session') window.dispatchEvent(new Event(SESSION_EXPIRED))
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    const first = data && Object.values(data).flat()[0]
    throw new ApiError(res.status, typeof first === 'string' ? first : `Request failed (${res.status})`)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export const api = {
  session: () => request<Session>('session'),
  login: (username: string, password: string) =>
    request<Session>('session', 'POST', new URLSearchParams({ username, password })),
  logout: () => request<Session>('session', 'DELETE'),
  list: (search: string, page: number) =>
    request<Page>(`transcriptions?${new URLSearchParams({ search, page: String(page) })}`),
  get: (id: string) => request<Transcription>(`transcriptions/${id}`),
  create: (title: string, text: string) =>
    request<Transcription>('transcriptions', 'POST', { title, text }),
  rename: (id: string, title: string) =>
    request<Transcription>(`transcriptions/${id}`, 'PATCH', { title }),
  remove: (id: string) => request<void>(`transcriptions/${id}`, 'DELETE'),
  editSegment: (id: string, segment: number, text: string) =>
    request<Segment>(`transcriptions/${id}/segments/${segment}`, 'PATCH', { text }),
  removeSegment: (id: string, segment: number) =>
    request<void>(`transcriptions/${id}/segments/${segment}`, 'DELETE'),
}
