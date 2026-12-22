import { afterEach, expect, test, vi } from 'vitest'
import { api } from './api'

afterEach(() => vi.unstubAllGlobals())

test('session login uses same-origin cookies and a fresh CSRF token on every write', async () => {
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ username: 'user' })))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('document', { cookie: 'other=x; csrftoken=old' })
  await api.login('user', 'private')
  const [url, init] = fetch.mock.calls[0]
  expect(url).toBe('/api/session')
  expect(init.credentials).toBe('same-origin')
  expect(init.headers.get('X-CSRFToken')).toBe('old')
  expect(init.body.get('username')).toBe('user')
  document.cookie = 'csrftoken=new'
  await api.create('test', 'body')
  await api.logout()
  for (const [, options] of fetch.mock.calls.slice(1)) {
    expect(options.headers.get('X-CSRFToken')).toBe('new')
    expect(options.headers.has('X-Passcode')).toBe(false)
  }
})

test('expired sessions trigger a fresh identity check', async () => {
  const dispatchEvent = vi.fn()
  vi.stubGlobal('window', { dispatchEvent })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 403 })))
  await expect(api.list('', 1)).rejects.toThrow()
  expect(dispatchEvent).toHaveBeenCalledOnce()
})
