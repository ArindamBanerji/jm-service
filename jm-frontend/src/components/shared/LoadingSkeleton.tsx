type Props = { variant: 'card' | 'table' | 'chart' | 'text' }

export function LoadingSkeleton({ variant }: Props) {
  return <div className={'skeleton sk-' + variant} role="img" aria-label={variant + ' placeholder'}>
    {variant === 'chart' ? <div className="sk-bars">{[35, 51, 42, 69, 57, 81, 72, 93].map((height, i) =>
      <i key={i} style={{ height: height + '%' }} />)}</div>
      : variant === 'table' ? [0, 1, 2].map(row => <div className="sk-row" key={row}><i /><i /><i /></div>)
      : <><i className="sk-line" /><i className="sk-line short" /></>}
  </div>
}
