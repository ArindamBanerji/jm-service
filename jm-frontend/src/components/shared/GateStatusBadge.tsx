type Props = { status: 'OPEN' | 'CLOSED' | 'SHADOW' }
const tones = { OPEN: 'success', CLOSED: 'warning', SHADOW: 'neutral' }

export function GateStatusBadge({ status }: Props) {
  return <span className={'pill ' + tones[status]} aria-label={'Gate ' + status}>{status}</span>
}
