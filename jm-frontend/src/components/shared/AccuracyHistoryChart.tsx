import { useState } from 'react'
import { spacePath, useRead, percent } from '../../pages/data'
import { Failure } from '../../pages/panels'
import { LoadingSkeleton } from './LoadingSkeleton'

type Point = {
  verified_count: number
  verified_at: string
  cumulative_confirmed: number
  cumulative_accuracy: number
  rolling_n: number
  rolling_confirmed: number
  rolling_accuracy: number
}

export function AccuracyHistoryChart({ spaceId }: { spaceId: string }) {
  const { data, loading, error, retry } = useRead<{ total_verified: number; points: Point[] }>(
    spacePath(spaceId) + '/accuracy-history'
  )
  const [rolling, setRolling] = useState(false)
  if (loading) return <LoadingSkeleton variant="chart" />
  if (error) return <Failure text="Accuracy history unavailable" retry={retry} />
  if (!data?.points.length) return <p>No verified decisions yet.</p>

  const view = rolling ? 'Rolling last 50' : 'Cumulative'
  const points = data.points.map(p => {
    const numerator = rolling ? p.rolling_confirmed : p.cumulative_confirmed
    const denominator = rolling ? p.rolling_n : p.verified_count
    const accuracy = rolling ? p.rolling_accuracy : p.cumulative_accuracy
    return {
      count: p.verified_count, numerator, denominator, accuracy, at: p.verified_at,
      x: 42 + 434 * (p.verified_count - 1) / Math.max(1, data.total_verified - 1),
      y: 104 - 92 * accuracy,
    }
  })

  return (
    <section aria-label="Verification accuracy history">
      <label>Accuracy view{' '}
        <select value={view} onChange={e => setRolling(e.target.value === 'Rolling last 50')}>
          <option>Cumulative</option>
          <option>Rolling last 50</option>
        </select>
      </label>
      <figure className="chart">
        <svg role="img" aria-label={view + ' accuracy by verified decision count'} viewBox="0 0 510 128">
          {[0, 50, 100].map(value => (
            <g key={value}>
              <text x="36" y={108 - 0.92 * value} textAnchor="end" fill="currentColor" fontSize="11">{value}%</text>
              <line x1="42" x2="476" y1={104 - 0.92 * value} y2={104 - 0.92 * value} className="gridline" />
            </g>
          ))}
          <g className="signal-line">
            <path d={points.map((p, i) => (i ? 'L' : 'M') + p.x + ' ' + p.y).join(' ')} />
            {points.map(p => (
              <circle key={p.count} cx={p.x} cy={p.y} r="3">
                <title>{`Decision ${p.count} · ${p.numerator}/${p.denominator} confirmed (${percent(p.accuracy)}) · ${view} window of ${p.denominator} · ${p.at}`}</title>
              </circle>
            ))}
          </g>
          <g fill="currentColor" fontSize="11" textAnchor="middle">
            <text x="42" y="123">1</text>
            {data.total_verified > 1 && <text x="476" y="123">{data.total_verified}</text>}
          </g>
        </svg>
        <figcaption>Verified decision count · {data.total_verified} final outcomes</figcaption>
      </figure>
      <details>
        <summary>View accuracy history as a table</summary>
        <div className="scroll-table">
          <table aria-label={view + ' accuracy history'}>
            <thead><tr>
              <th>Verified count</th><th>Verified at (UTC)</th><th>Confirmed</th>
              <th>Window size</th><th>Accuracy</th>
            </tr></thead>
            <tbody>{points.map(p => (
              <tr key={p.count}>
                <th scope="row">{p.count}</th><td>{p.at}</td><td>{p.numerator}</td>
                <td>{p.denominator}</td><td>{percent(p.accuracy)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>
    </section>
  )
}
