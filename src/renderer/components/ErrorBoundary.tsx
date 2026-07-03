import { Component, type ReactNode } from 'react'

interface Props { children: ReactNode }
interface State { error: Error | null }

export class ErrorBoundary extends Component<Props, State> {
    state: State = { error: null }

    static getDerivedStateFromError(error: Error) { return { error } }

    render() {
        if (this.state.error) {
            return (
                <div style={{ padding: 40, textAlign: 'center' }}>
                    <h2 style={{ color: '#dc2626' }}>Something went wrong</h2>
                    <pre style={{ fontSize: 12, color: '#666', whiteSpace: 'pre-wrap', maxWidth: 600, margin: '16px auto' }}>
                        {this.state.error.message}
                    </pre>
                    <button onClick={() => this.setState({ error: null })} style={{ padding: '8px 16px', background: '#2563eb', color: 'white', border: 'none', borderRadius: 6, cursor: 'pointer' }}>
                        Try Again
                    </button>
                </div>
            )
        }
        return this.props.children
    }
}
