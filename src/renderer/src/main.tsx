import '../styles/base.css'
import '../lib/tauri-bridge'

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from '../components/App'
import { ErrorBoundary } from '../components/ErrorBoundary'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary><App /></ErrorBoundary>
  </StrictMode>
)
