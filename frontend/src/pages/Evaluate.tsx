import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, type Evaluation } from '../api'

const card = 'mx-auto mt-6 max-w-3xl space-y-4 rounded-3xl border border-line bg-white p-5'
const percent = (value: number) => (value * 100).toFixed(2) + '%'
const latency = (ms: number | null) => ms === null ? 'Unavailable' : Math.round(ms) + ' ms'
const language = (code: string) => ({ hi: 'Hindi', en: 'English', auto: 'Hinglish' })[code] ?? code

function Metrics({ wer, cer, ms }: { wer: number; cer: number; ms: number | null }) {
  return <dl className="grid grid-cols-3 gap-2 rounded-xl bg-paper p-3 tabular-nums">
    {[['Word error', percent(wer)], ['Character error', percent(cer)], ['Finalization', latency(ms)]].map(([label, value]) =>
      <div key={label}>
        <dt className="text-xs text-muted sm:text-sm">{label}</dt>
        <dd className="font-bold sm:text-xl">{value}</dd>
      </div>)}
  </dl>
}

export function Comparison({ data }: { data: Evaluation }) {
  const r = data.result
  if (!r) return null
  return <div className="space-y-3 border-t border-line pt-4">
    <h3 className="font-bold" role="status">Saved comparison</h3>
    <Metrics wer={r.wer} cer={r.cer} ms={data.latency_ms} />
    <p className="text-sm text-muted">{r.word_errors} edits for {r.words} words · {r.character_errors} edits for {r.characters} characters.
      Extra words can push error above 100%. Finalization measures server time from Stop to final transcript.</p>
    <div className="flex flex-wrap gap-3 text-sm font-semibold">
      <span className="bg-amber-100 px-1 text-amber-950">Wrong (expected → heard)</span>
      <del className="bg-red-100 px-1 text-danger">Missing</del>
      <ins className="bg-blue-100 px-1 text-blue-900">Extra</ins>
    </div>
    <p className="wrap-anywhere text-lg leading-loose">
      {r.alignment.map(({ kind, expected, actual }, i) => <span key={i}>
        {kind === 'equal' ? expected : kind === 'deletion' ?
          <del className="rounded bg-red-100 px-1 text-danger"><span className="sr-only">Missing </span>{expected}</del> :
          kind === 'insertion' ?
            <ins className="rounded bg-blue-100 px-1 text-blue-900"><span className="sr-only">Extra </span>{actual}</ins> :
            <mark className="rounded bg-amber-100 px-1 text-amber-950">{expected} → {actual}</mark>}{' '}
      </span>)}
    </p>
  </div>
}

export function EvaluationPanel({ id, saved = false }: { id: string | null; saved?: boolean }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState<string | null>(null)
  const { data, error } = useQuery({
    queryKey: ['evaluation', id], queryFn: () => api.evaluation(id!), enabled: !!id, retry: false,
  })
  const reference = draft ?? data?.reference ?? ''
  const change = useMutation({
    mutationFn: async ({ clip, text }: { clip: string; text: string | null }) => {
      if (text !== null) return api.score(clip, text)
      await api.clearScore(clip)
      return api.evaluation(clip)
    },
    onSuccess: (item) => {
      client.setQueryData(['evaluation', item.id], item)
      setDraft(null)
      void client.invalidateQueries({ queryKey: ['scores'] })
    },
  })
  const problem = error ?? (change.variables?.clip === id ? change.error : null)
  return <section className={card}>
    {data && <div className="wrap-anywhere">
      <p className="text-sm font-semibold text-accent">{language(data.language)} · {data.model_version}</p>
      {saved && <>
        <h2 className="mt-3 font-bold">Original transcript</h2>
        <p>{data.prediction || 'No speech was recognized.'}</p>
      </>}
    </div>}
    <label className="block font-bold">What did you say?
      <textarea rows={3} className="field mt-2 font-normal" maxLength={1500} value={reference}
        disabled={change.isPending} onChange={e => setDraft(e.target.value)}
        placeholder="Type the exact sentence you spoke" />
    </label>
    <p className="text-sm text-muted">Up to 300 words and 1,500 characters per text. Case and punctuation count.
      Scoring saves your reference and compares it with the original, even if you edited History.</p>
    {problem && <p role="alert" className="text-danger">{problem.message}</p>}
    <div className="flex flex-wrap items-center gap-3">
      <button className="btn btn-primary" disabled={!data || !reference.trim() || change.isPending}
        onClick={() => id && change.mutate({ clip: id, text: reference })}>
        {data?.result ? 'Update score' : 'Save and score'}
      </button>
      {!id && <span className="text-sm text-muted">Finish a recording to score it.</span>}
      {data?.result && <button className="btn btn-danger" disabled={change.isPending}
        onClick={() => id && confirm('Remove this score and reference? The transcript stays in History.') &&
          change.mutate({ clip: id, text: null })}>Remove score</button>}
    </div>
    {data && <Comparison data={data} />}
  </section>
}

export function SavedEvaluation() {
  const { id } = useParams()
  return <div className="mx-auto max-w-3xl">
    <Link to="/evaluate" className="font-semibold text-accent">← All evaluations</Link>
    <h1 className="mt-4 text-3xl font-bold">Evaluate original transcript</h1>
    <EvaluationPanel key={id} id={id!} saved />
  </div>
}

export function Scores() {
  const [page, setPage] = useState(1)
  const { data, error } = useQuery({ queryKey: ['scores', page], queryFn: () => api.scores(page) })
  return <section className={card}>
    <h2 className="text-xl font-bold">Performance by model</h2>
    {error && <p role="alert">{error.message}</p>}
    {!data && !error && <p>Loading scores…</p>}
    {data?.count === 0 && <p className="text-muted">Your first scored recording will appear here.</p>}
    {!!data?.count && <>
      <p className="text-sm text-muted">Combined error rates and average finalization time across your scored clips.
        Replay the same WAVs for a fair comparison.</p>
      {data.models.map(m => <div key={m.model_version + m.language} className="space-y-2">
        <h3 className="wrap-anywhere font-semibold">{language(m.language)} · {m.model_version} ({m.clips} {m.clips === 1 ? 'clip' : 'clips'})</h3>
        <Metrics wer={m.word_errors / m.words} cer={m.character_errors / m.characters} ms={m.latency_ms} />
      </div>)}
      <h2 className="pt-3 text-xl font-bold">Saved evaluations ({data.count})</h2>
      <div className="divide-y divide-line">
        {data.results.map(row => <Link key={row.id} to={'/evaluate/' + row.id}
          className="flex flex-wrap items-center justify-between gap-2 py-3 hover:text-accent">
          <div className="min-w-0 wrap-anywhere">
            <p className="font-semibold">{row.title} · {language(row.language)}</p>
            <p className="text-sm text-muted">{new Date(row.scored_at).toLocaleString()} · {row.model_version}</p>
          </div>
          <span className="text-sm font-semibold tabular-nums">WER {percent(row.wer)} · CER {percent(row.cer)} →</span>
        </Link>)}
      </div>
    </>}
    {(page > 1 || data?.next) && <div className="flex justify-between">
      <button className="btn" disabled={page === 1} onClick={() => setPage(page-1)}>Previous</button>
      <button className="btn" disabled={!data?.next} onClick={() => setPage(page+1)}>Next</button>
    </div>}
  </section>
}
