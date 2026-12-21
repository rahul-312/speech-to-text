import { BINS, RATE } from '../audio/format'
import type { Features } from '../recorderState'

export function FeaturePanel({ features }: { features: Features | null }) {
  return (
    <section aria-label="Server audio features" className="rounded-2xl bg-paper p-5">
      <h2 className="font-semibold">Mel spectrum</h2>
      <div aria-hidden="true" className="mt-4 flex h-32 items-end gap-px">
        {Array.from({ length: BINS }, (_, i) => (
          <div key={i} className="flex-1 rounded-t bg-accent transition-[height] duration-100"
            style={{ height: `${Math.max(2, Math.min(100, ((features?.bands[i] ?? -23) + 23) * 3))}%` }} />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-xs text-muted"><span>Low frequency</span><span>High frequency</span></div>
      <dl className="mt-5 grid grid-cols-3 gap-2 border-t border-line pt-4 text-sm text-muted">
        {[
          ['Audio processed', ((features?.samples ?? 0) / RATE).toFixed(2) + ' s'],
          ['Feature frames', features?.frames ?? 0],
          ['Compute time', (features?.compute_ms ?? 0).toFixed(2) + ' ms'],
        ].map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd className="font-semibold tabular-nums text-ink sm:text-xl">{value}</dd></div>
        ))}
      </dl>
    </section>
  )
}
