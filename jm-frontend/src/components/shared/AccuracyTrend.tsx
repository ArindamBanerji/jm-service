type Props = { accuracy: number; trend: 'up' | 'down' | 'flat' }
const directions = { up: ['success', '↑'], down: ['danger', '↓'], flat: ['neutral', '–'] }

export function AccuracyTrend({ accuracy, trend }: Props) {
  const [tone, symbol] = directions[trend]
  return <span className="accuracy">{Math.round(accuracy * 100)}%
    <span className={tone} role="img" aria-label={'Trend ' + trend}>{symbol}</span>
  </span>
}
