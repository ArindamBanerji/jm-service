type Props = { tier: 'SHADOW' | 'ADVISORY' | 'PROPOSE' | 'ACT' }
const tones = { SHADOW: 'neutral', ADVISORY: 'warning', PROPOSE: 'warning', ACT: 'success' }

export function TierBadge({ tier }: Props) {
  return <span className={'pill ' + tones[tier]} aria-label={'Tier ' + tier}>{tier}</span>
}
