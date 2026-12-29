import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { api, SESSION_EXPIRED } from './api'
import { Clock, Mic, Wave, Waves } from './icons'
import Dashboard from './pages/Dashboard'
import Detail from './pages/Detail'
import Record from './pages/Record'
import { SavedEvaluation } from './pages/Evaluate'

function SignIn({ onDone }: { onDone: (username: string) => void }) {
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (pending) return
    const fields = new FormData(event.currentTarget)
    setPending(true)
    try {
      const { username } = await api.login(String(fields.get('username')), String(fields.get('password')))
      if (username) onDone(username)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign in')
    } finally {
      setPending(false)
    }
  }
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl border border-line bg-white p-6 shadow-lg">
        <h1 className="text-2xl font-bold">Sign in to Speech to Text</h1>
        <label className="block">Username
          <input name="username" autoComplete="username" autoFocus required maxLength={150} className="field mt-1" />
        </label>
        <label className="block">Password
          <input name="password" autoComplete="current-password" type="password" required className="field mt-1" />
        </label>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <button disabled={pending} className="btn btn-primary">Sign in</button>
      </form>
    </main>
  )
}

export default function App() {
  const [user, setUser] = useState<string | null>()
  const [error, setError] = useState('')
  const queries = useQueryClient()
  useEffect(() => {
    sessionStorage.removeItem('stt-passcode')
    let revision = 0
    const refresh = () => {
      const current = ++revision
      queries.clear()
      setUser(undefined)
      setError('')
      api.session().then(value => {
        if (revision === current) setUser(value.username)
      }).catch(() => {
        if (revision === current) setError('Could not check your session. Reload to retry.')
      })
    }
    const changed = (event: StorageEvent) => {
      if (event.key === 'stt-session-change') refresh()
    }
    window.addEventListener(SESSION_EXPIRED, refresh)
    window.addEventListener('storage', changed)
    refresh()
    return () => {
      revision++
      window.removeEventListener(SESSION_EXPIRED, refresh)
      window.removeEventListener('storage', changed)
    }
  }, [queries])

  function changeUser(username: string | null) {
    queries.clear()
    setUser(username)
    setError('')
    localStorage.setItem('stt-session-change', String(Date.now()))
  }
  async function logout() {
    try {
      await api.logout()
      changeUser(null)
    } catch {
      setError('Could not sign out. Please retry.')
    }
  }
  if (user === undefined) return <p role="status" className="p-6">{error || 'Checking session...'}</p>
  if (!user) return <SignIn onDone={changeUser} />
  const tab = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2 border-b-2 px-3 py-5 text-sm sm:px-6 ${isActive ? 'border-accent font-semibold text-accent' : 'border-transparent hover:text-accent'}`
  return (
    <>
      <Waves />
      <header className="border-b border-line bg-white">
        <nav className="flex items-center gap-2 px-2 lg:px-10 max-md:[&_svg]:hidden max-md:[&_a]:px-1 max-md:[&_span]:sr-only">
          <Link to="/" className="mr-auto flex items-center gap-3 text-lg font-semibold">
            <Wave className="size-8 text-accent" />
            <span className="max-sm:sr-only">Speech to Text</span>
          </Link>
          <NavLink to="/" end className={tab}><Mic className="size-5" />Record</NavLink>
          <NavLink to="/history" className={tab}><Clock className="size-5" />History</NavLink>
          <NavLink to="/evaluate" className={tab}><Wave className="size-5" />Evaluate</NavLink>
          <span className="max-w-28 truncate max-sm:hidden">{user}</span>
          <button className="btn" onClick={() => void logout()}>Log out</button>
        </nav>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-8">
        {error && <p role="alert" className="text-danger">{error}</p>}
        <Routes>
          <Route path="/" element={<Record key="record" />} />
          <Route path="/evaluate" element={<Record key="evaluate" evaluation />} />
          <Route path="/evaluate/:id" element={<SavedEvaluation />} />
          <Route path="/history" element={<Dashboard />} />
          <Route path="/history/:id" element={<Detail />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </>
  )
}
