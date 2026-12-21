type Props = { accuracy: number; trend: 'up' | 'down' | 'flat' | 'unknown' }
const directions = { up: ['success', '↑'], down: ['danger', '↓'], flat: ['neutral', '–'] }

export function AccuracyTrend({ accuracy, trend }: Props) {
  if (trend === 'unknown') return <span className="accuracy">{Math.round(accuracy * 100)}%</span>
  const [tone, symbol] = directions[trend]
  return <span className="accuracy">{Math.round(accuracy * 100)}%
    <span className={tone} role="img" aria-label={'Trend ' + trend}>{symbol}</span>
  </span>
}
