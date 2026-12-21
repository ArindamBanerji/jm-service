import { Component, type ErrorInfo, type ReactNode } from 'react'

export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Enterprise Brain render error', error, info.componentStack)
  }

  render() {
    if (this.state.failed) return <section role="alert" className="message">
      <h1>Something went wrong</h1>
      <button className="action" onClick={() => this.setState({ failed: false })}>Retry</button>
    </section>
    return this.props.children
  }
}
