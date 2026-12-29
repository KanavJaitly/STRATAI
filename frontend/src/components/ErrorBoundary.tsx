import { Component, type ErrorInfo, type ReactNode } from 'react'

interface State { failed: boolean; resetKey?: string }

/** Shows a message in place of whatever failed to render, so one unexpected reply never blanks the whole site. A new
 * `resetKey` (another page) clears it. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, State> {
  state: State = { failed: false, resetKey: this.props.resetKey }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('A page failed to render', error, info.componentStack)
  }

  static getDerivedStateFromProps(props: { resetKey?: string }, state: State): State | null {
    return props.resetKey === state.resetKey ? null : { failed: false, resetKey: props.resetKey }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="notice notice-error" role="alert">
        <p><strong>This page could not be shown.</strong> StratAI got an answer it did not expect. Try again; if it keeps
          happening, tell an administrator which page it was.</p>
        <button type="button" onClick={() => this.setState({ failed: false })}>Try again</button>{' '}
        <button type="button" className="secondary" onClick={() => window.location.reload()}>Reload StratAI</button>
      </div>
    )
  }
}
