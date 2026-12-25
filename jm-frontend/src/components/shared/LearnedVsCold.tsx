import { ApiError } from './ApiProvider'
import { LoadingSkeleton } from './LoadingSkeleton'
import { spacePath, useRead } from '../../pages/data'
import { Failure, Panel } from '../../pages/panels'

type Jev = {
  scored: number
  paired: number
  coverage: number | null
  cold_accuracy: number | null
  learned_accuracy: number | null
  delta: number | null
}

const percent = (value: number | null) => value == null ? '—' : (value * 100).toFixed(1) + '%'
const percentagePoints = (value: number | null) => value == null ? '—' : (value > 0 ? '+' : '') + (value * 100).toFixed(1) + ' pp'

export function LearnedVsCold({ spaceId, plan }: { spaceId: string; plan?: string | null }) {
  const entitled = !!plan && plan !== 'free'
  const result = useRead<Jev>(entitled ? spacePath(spaceId) + '/jev' : null)
  if (!entitled || (result.error instanceof ApiError && result.error.status === 403)) return null
  return (
    <Panel title="Learned vs configured starting scorer">
      {result.loading && <LoadingSkeleton variant="card" />}
      {result.error && <Failure retry={result.retry} />}
      {result.data && <JevResult data={result.data} />}
    </Panel>
  )
}

function JevResult({ data }: { data: Jev }) {
  const missing = Math.max(0, data.scored - data.paired)
  const coverage = data.coverage ?? (data.scored ? data.paired / data.scored : null)
  const hasEstimate = data.paired > 0 && data.delta != null
  return (
    <>
      <dl className="metrics">
        <div><dt>Learned space scorer</dt><dd>{percent(data.learned_accuracy)}</dd></div>
        <div><dt>Configured starting scorer</dt><dd>{percent(data.cold_accuracy)}</dd></div>
        <div><dt>Paired decisions</dt><dd>{data.paired.toLocaleString()}</dd></div>
        <div><dt>Issued decisions covered</dt><dd>{percent(coverage)}</dd></div>
        <div><dt>Missing pairs</dt><dd>{missing.toLocaleString()}</dd></div>
        <div><dt>Measured difference</dt><dd>{hasEstimate ? percentagePoints(data.delta) : '—'}</dd></div>
      </dl>
      {!hasEstimate && <p>Not enough verified decisions yet</p>}
      <p className="minor">Measured over {data.scored.toLocaleString()} issued decisions; paired sample {data.paired.toLocaleString()}, missing {missing.toLocaleString()}.</p>
    </>
  )
}
