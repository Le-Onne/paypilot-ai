import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import App from './App'
import './index.css'
import { InvestigationsProvider } from './lib/investigations'
import { SystemProvider } from './lib/system'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <SystemProvider>
        <InvestigationsProvider>
          <App />
        </InvestigationsProvider>
      </SystemProvider>
    </BrowserRouter>
  </StrictMode>,
)
