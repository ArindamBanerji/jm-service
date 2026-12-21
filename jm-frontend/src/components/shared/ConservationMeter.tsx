type Props = { signal: number; theta: number }

export function ConservationMeter({ signal, theta }: Props) {
  const ratio = theta > 0 ? signal / theta : Number(signal >= theta)
  const tone = signal >= theta ? 'success' : ratio > 0.5 ? 'warning' : 'danger'
  return <label className={'meter ' + tone}>
    <span>Signal: {signal.toFixed(2)} / Threshold: {theta.toFixed(2)}</span>
    <progress max={1} value={Math.max(0, Math.min(1, ratio))} />
  </label>
}
