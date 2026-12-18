import { Link, NavLink, Route, Routes, useLocation } from 'react-router'
import { EmptyState } from './components/States'
import { useSystem } from './lib/system'
import { EvaluationPage } from './pages/EvaluationPage'
import { InvestigatePage } from './pages/InvestigatePage'
import { OverviewPage } from './pages/OverviewPage'
import { TransactionDetailPage } from './pages/TransactionDetailPage'
import { TransactionsPage } from './pages/TransactionsPage'

export default function App() {
  const { pathname } = useLocation()
  return (
    <div className="app">
      <header className="topbar">
        <Link to="/" className="brand">
          <img src="/favicon.svg" alt="" />
          PayPilot AI
          <small>Payment failure copilot</small>
        </Link>
        <nav className="nav" aria-label="Main">
          <NavLink to="/" end>Overview</NavLink>
          <NavLink to="/investigate" className={({ isActive }) => (isActive || pathname.startsWith('/investigate') ? 'active' : '')}>
            Investigate
          </NavLink>
          <NavLink to="/transactions">Transactions</NavLink>
          <NavLink to="/evaluation">Evaluation</NavLink>
        </nav>
        <SystemPills />
      </header>

      <main className="main">
        <BackendBanner />
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/investigate" element={<InvestigatePage />} />
          <Route path="/investigate/:transactionId" element={<InvestigatePage />} />
          <Route path="/transactions" element={<TransactionsPage />} />
          <Route path="/transactions/:transactionId" element={<TransactionDetailPage />} />
          <Route path="/evaluation" element={<EvaluationPage />} />
          <Route path="*" element={<EmptyState title="Page not found"><Link to="/">Back to the overview</Link></EmptyState>} />
        </Routes>
      </main>

      <footer className="footer">
        PayPilot AI · synthetic data only · FastAPI · PostgreSQL · ChromaDB · LangGraph · Claude · React
      </footer>
    </div>
  )
}

/** Small status pills in the top bar: which model, and whether the data and docs index are ready. */
function SystemPills() {
  const { data } = useSystem()
  if (!data) return null
  return (
    <div className="topbar-status">
      <span className="pill" title={data.offline_mode ? 'LLM_PROVIDER=offline: a rule-based fake writes the reports' : `LLM provider: ${data.llm_provider}`}>
        <span className={`dot ${data.offline_mode ? 'demo' : data.llm_configured ? 'ok' : 'off'}`} />
        {data.offline_mode ? 'Offline demo' : data.llm_model}
      </span>
      <span className="pill" title={data.database.detail}>
        <span className={`dot ${data.database.ready ? 'ok' : 'off'}`} />
        Database
      </span>
      <span className="pill" title={data.knowledge_base.detail}>
        <span className={`dot ${data.knowledge_base.ready ? 'ok' : 'off'}`} />
        Docs index
      </span>
    </div>
  )
}

/** Warn up front when something the investigation needs isn't ready, with the fix. */
function BackendBanner() {
  const { data, error } = useSystem()
  if (error) {
    return (
      <div className="notice bad" style={{ marginBottom: 20 }} role="alert">
        <span className="icon" aria-hidden>!</span>
        <div>
          <strong>The API is not reachable</strong>
          <p className="muted">Start the backend (uvicorn on port 8000), then reload this page. {error.message}</p>
        </div>
      </div>
    )
  }
  if (!data) return null
  const problems = [
    !data.database.ready && `Database: ${data.database.detail}`,
    !data.knowledge_base.ready && `Docs index: ${data.knowledge_base.detail}`,
    !data.llm_configured && 'No ANTHROPIC_API_KEY in .env. Add one, or set LLM_PROVIDER=offline for a free demo.',
  ].filter(Boolean) as string[]
  if (problems.length === 0) return null
  return (
    <div className="notice warn" style={{ marginBottom: 20 }}>
      <span className="icon" aria-hidden>⚠</span>
      <div>
        <strong>Investigations won't work until this is fixed</strong>
        <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
      </div>
    </div>
  )
}
