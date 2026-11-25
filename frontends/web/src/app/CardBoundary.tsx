import { Component, type ReactNode } from 'react'
/** Keeps one card whose content fails to render from blanking the whole app. Resets when `resetKey` changes. */
export class CardBoundary extends Component<{ children: ReactNode; resetKey?: string }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidUpdate(previous: { resetKey?: string }) { if (this.state.failed && previous.resetKey !== this.props.resetKey) this.setState({ failed: false }) }
  render() { return this.state.failed ? <p className="task-card-meta" role="alert">This card couldn’t be shown.</p> : this.props.children }
}
