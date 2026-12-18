import { Link } from 'react-router'
import { api } from '../api/client'
import type { BreakdownRow, Overview } from '../api/types'
import { CategoryBadge } from '../components/Badges'
import { ErrorNotice, SkeletonLines } from '../components/States'
import { formatMoney, formatPercent, SYSTEM_LABELS } from '../lib/format'
import { useInvestigations } from '../lib/investigations'
import { useAsync } from '../lib/useAsync'

export function OverviewPage() {
  const stats = useAsync(() => api.statsOverview(), [])

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Overview</h1>
          <p>Where payments are failing, and why. Click a category or code to see those transactions.</p>
        </div>
        <Link to="/investigate" className="btn primary">Investigate a payment →</Link>
      </div>
      {stats.error && <ErrorNotice title="Could not load the statistics" error={stats.error} />}
      {stats.loading && !stats.data && <div className="card card-body"><SkeletonLines count={5} /></div>}
      {stats.data && <OverviewBody data={stats.data} />}
    </>
  )
}

function OverviewBody({ data }: { data: Overview }) {
  const money = (amount: string) => (data.currency ? formatMoney(amount, data.currency) : amount)
  const maxCategory = Math.max(1, ...data.by_category.map((c) => c.count))
  const maxCode = Math.max(1, ...data.top_response_codes.map((c) => c.count))

  return (
    <div className="stack">
      <div className="stat-tiles">
        <Tile label="Transactions" value={String(data.total)} sub={period(data)} />
        <Tile label="Approval rate" value={formatPercent(data.approval_rate)} sub={`${data.approved} approved`} />
        <Tile label="Declined" value={String(data.declined)} sub="by issuer or network" />
        <Tile label="Failed" value={String(data.failed)} sub="gateway, 3-D Secure, duplicates" />
        <Tile label="Value not collected" value={money(data.failed_amount)} sub={`of ${money(data.total_amount)}`} />
      </div>

      <div className="grid grid-2">
        <section className="card">
          <header className="card-header"><h2>Failures by category</h2><span className="count">declined + failed</span></header>
          <div className="card-body">
            <ul className="hbar-list">
              {data.by_category.map((c) => (
                <li key={c.key}>
                  <Link className="hbar" to={`/transactions?category=${c.key}`} title={`${c.label}: ${c.count} payments, ${money(c.amount)}`}>
                    <span className="name">{c.label}</span>
                    <span className="track"><span className="fill" style={{ width: `${(c.count / maxCategory) * 100}%` }} /></span>
                    <span className="value">{c.count}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="card">
          <header className="card-header"><h2>Top response codes</h2><span className="count">failed payments</span></header>
          <div className="card-body">
            <ul className="hbar-list">
              {data.top_response_codes.map((c) => (
                <li key={c.code}>
                  <Link className="hbar" to={`/transactions?q=${encodeURIComponent(c.code)}`} title={`${c.code} ${c.description} (${c.category})`}>
                    <span className="name"><code>{c.code}</code> {c.description}</span>
                    <span className="track"><span className="fill" style={{ width: `${(c.count / maxCode) * 100}%` }} /></span>
                    <span className="value">{c.count}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <RateCard title="Failure rate by merchant" rows={data.by_merchant} />
        <RateCard title="Failure rate by entry mode" rows={data.by_entry_mode} />

        <DaysCard data={data} />
        <SideCards />
      </div>
    </div>
  )
}

function period(data: Overview): string {
  if (!data.first_at || !data.last_at) return ''
  const fmt = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  return `${fmt(data.first_at)} to ${fmt(data.last_at)}`
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card stat">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  )
}

/** Share of failed payments per group, with the counts beside it. */
function RateCard({ title, rows }: { title: string; rows: BreakdownRow[] }) {
  return (
    <section className="card">
      <header className="card-header"><h2>{title}</h2><span className="count">failed ÷ all</span></header>
      <div className="card-body">
        <ul className="hbar-list">
          {rows.map((r) => (
            <li key={r.merchant_id} className="hbar" title={`${r.name}: ${r.failed} of ${r.total} failed`}>
              <span className="name">{r.name}</span>
              <span className="track"><span className="fill" style={{ width: `${r.failure_rate * 100}%` }} /></span>
              <span className="value">{formatPercent(r.failure_rate)} <small>{r.failed}/{r.total}</small></span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

/** One stacked bar per day: approved, declined, failed. Status colors, always with the legend and counts. */
function DaysCard({ data }: { data: Overview }) {
  const max = Math.max(1, ...data.by_day.map((d) => d.approved + d.declined + d.failed))
  return (
    <section className="card">
      <header className="card-header">
        <h2>Per day</h2>
        <span className="count">UTC</span>
        <span className="spacer" />
        <div className="legend" aria-hidden>
          <span><i className="seg-approved" />Approved</span>
          <span><i className="seg-declined" />Declined</span>
          <span><i className="seg-failed" />Failed</span>
        </div>
      </header>
      <div className="card-body">
        {data.by_day.map((d) => {
          const total = d.approved + d.declined + d.failed
          const label = `${d.date}: ${d.approved} approved, ${d.declined} declined, ${d.failed} failed`
          return (
            <div key={d.date} className="day-row" title={label} aria-label={label}>
              <span className="muted">{new Date(`${d.date}T00:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })}</span>
              <div style={{ width: `${(total / max) * 100}%` }}>
                <div className="stacked">
                  {d.approved > 0 && <span className="seg-approved" style={{ flexGrow: d.approved }} />}
                  {d.declined > 0 && <span className="seg-declined" style={{ flexGrow: d.declined }} />}
                  {d.failed > 0 && <span className="seg-failed" style={{ flexGrow: d.failed }} />}
                </div>
              </div>
              <span className="value">{total}</span>
            </div>
          )
        })}
      </div>
    </section>
  )
}

/** Latest evaluation headline and this tab's recent investigations. */
function SideCards() {
  const runs = useAsync(() => api.listEvalRuns(), [])
  const latest = runs.data?.[0]
  const run = useAsync(() => (latest ? api.getEvalRun(latest.run_id) : Promise.resolve(undefined)), [latest?.run_id])
  const store = useInvestigations()

  return (
    <div className="stack">
      <section className="card">
        <header className="card-header">
          <h2>Latest evaluation</h2>
          {latest && <span className="count">{latest.offline ? 'offline run' : latest.model}</span>}
          <span className="spacer" />
          <Link to="/evaluation" className="subtle">Details →</Link>
        </header>
        <div className="card-body">
          {runs.data?.length === 0 && <p className="muted">No runs yet. Run <code>scripts/evaluate.py --offline</code> for a free first one.</p>}
          {run.data && (
            <ul className="hbar-list">
              {run.data.summary.map((s) => {
                const value = typeof s.cause_accuracy === 'number' ? s.cause_accuracy : 0
                return (
                  <li key={String(s.system)} className="hbar" title={`Probable-cause accuracy: ${formatPercent(value, 1)}`}>
                    <span className="name">{SYSTEM_LABELS[String(s.system)] ?? String(s.system)}</span>
                    <span className="track"><span className="fill" style={{ width: `${value * 100}%` }} /></span>
                    <span className="value">{formatPercent(value)}</span>
                  </li>
                )
              })}
            </ul>
          )}
          {run.data && <p className="subtle" style={{ marginTop: 8 }}>Probable-cause accuracy on {run.data.scenario_count} labelled scenarios.</p>}
        </div>
      </section>
      <section className="card">
        <header className="card-header"><h2>Your recent investigations</h2></header>
        {store.history.length === 0 ? (
          <p className="card-body muted">None yet in this browser tab.</p>
        ) : (
          <ul className="list">
            {store.history.slice(0, 5).map((h) => (
              <li key={`${h.transactionId}|${h.engine}`}>
                <span className="text"><Link to={`/investigate/${h.transactionId}?engine=${h.engine}`} className="mono">{h.transactionId}</Link></span>
                <span className="meta"><CategoryBadge category={h.category} /></span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
