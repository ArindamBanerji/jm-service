import { Component, type ErrorInfo, type ReactNode } from 'react'

// Evaluate section markup beneath the boundary so formatting errors stay local.
function SectionContent({ render }: { render: () => ReactNode }) { return render() }

export class ErrorBoundary extends Component<{ children: ReactNode | (() => ReactNode) }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Enterprise Brain render error', error, info.componentStack)
  }

  render() {
    if (this.state.failed) return <section role="alert" className="message">
      <h1>Something went wrong</h1>
      <button className="action retry-button" onClick={() => this.setState({ failed: false })}>Retry</button>
    </section>
    return typeof this.props.children === 'function' ? <SectionContent render={this.props.children}/> : this.props.children
  }
}
