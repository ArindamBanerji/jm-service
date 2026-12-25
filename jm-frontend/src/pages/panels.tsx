import { useEffect, useRef, type ReactNode } from 'react'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import { AccuracyTrend } from '../components/shared/AccuracyTrend'
import { ConservationMeter } from '../components/shared/ConservationMeter'
import { dateRange, direction, type Gate } from './data'
import type { Space } from '../workspace'

export function Panel({
  title,
  tools,
  children,
}: {
  title: string
  tools?: ReactNode
  children: ReactNode
}) {
  return (
    <section aria-label={title} className="ui-panel">
      <header className="panel-head">
        <h2>{title}</h2>
        {tools}
      </header>
      <ErrorBoundary>{children}</ErrorBoundary>
    </section>
  )
}
export function Failure({ retry, text = 'Data temporarily unavailable' }: { retry: () => void; text?: string }) {
  return (
    <div className="read-error" role="alert">
      <LoadingSkeleton variant="text" />
      {text}{' '}
      <button className="quiet retry-button" onClick={retry}>
        Retry
      </button>
    </div>
  )
}
export function Accuracy({ value, delta }: { value?: number | null; delta?: number | null }) {
  return value == null ? <span>—</span> : <AccuracyTrend accuracy={value} trend={direction(delta)} />
}
export function Meter({ gate }: { gate: Gate }) {
  return gate.theta == null ? (
    <small>Threshold pending verification</small>
  ) : (
    <ConservationMeter signal={gate.signal} theta={gate.theta} />
  )
}
export function Range({ space }: { space: Space }) {
  const range = dateRange(space)
  return range ? (
    <span className="range" title="Effective until is exclusive">
      {range}
    </span>
  ) : null
}
export function Modal({
  title,
  close,
  children,
}: {
  title: string
  close: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current!
    d.showModal()
    return () => d.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className="workspace-modal"
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
    >
      <header className="panel-head">
        <h2>{title}</h2>
        <button aria-label="Close dialog" className="quiet" onClick={close}>
          ×
        </button>
      </header>
      {children}
    </dialog>
  )
}
