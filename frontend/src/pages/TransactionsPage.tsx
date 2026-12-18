import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { api } from '../api/client'
import type { TxnStatus } from '../api/types'
import { CategoryBadge, StatusBadge } from '../components/Badges'
import { EmptyState, ErrorNotice, SkeletonLines } from '../components/States'
import { CATEGORY_LABELS, formatDateTime, formatMoney } from '../lib/format'
import { useAsync } from '../lib/useAsync'

const PAGE_SIZE = 20
const STATUSES: (TxnStatus | '')[] = ['', 'DECLINED', 'FAILED', 'APPROVED']

export function TransactionsPage() {
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') ?? '') as TxnStatus | ''
  const q = params.get('q') ?? ''
  const category = params.get('category') ?? ''
  const page = Math.max(0, Number.parseInt(params.get('page') ?? '0', 10) || 0)
  const [search, setSearch] = useState(q)
  const navigate = useNavigate()

  const set = (changes: Record<string, string>) =>
    setParams((p) => {
      for (const [k, v] of Object.entries(changes)) {
        if (v) p.set(k, v)
        else p.delete(k)
      }
      return p
    })

  // Search as you type, but wait for a short pause first.
  useEffect(() => {
    if (search === q) return
    const timer = setTimeout(() => set({ q: search, page: '' }), 250)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const { data, error, loading } = useAsync(
    () => api.listTransactions({ status, q, category, limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
    [status, q, category, page],
  )
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Transactions</h1>
          <p>The synthetic payments in the database. Open one to see its logs, or investigate it straight away.</p>
        </div>
      </div>

      <section className="card">
        <div className="card-header" style={{ flexWrap: 'wrap', gap: 12 }}>
          <div className="segmented" role="group" aria-label="Filter by status">
            {STATUSES.map((s) => (
              <button key={s || 'all'} type="button" aria-pressed={status === s} onClick={() => set({ status: s, page: '' })}>
                {s ? s.charAt(0) + s.slice(1).toLowerCase() : 'All'}
              </button>
            ))}
          </div>
          <label htmlFor="txn-category" className="visually-hidden">Category</label>
          <select id="txn-category" className="select" value={category} onChange={(e) => set({ category: e.target.value, page: '' })}>
            <option value="">All categories</option>
            {Object.entries(CATEGORY_LABELS)
              .filter(([key]) => key !== 'NO_FAILURE' && key !== 'UNKNOWN')
              .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            <option value="APPROVED">Approved</option>
          </select>
          <span className="spacer" />
          <label htmlFor="txn-search" className="visually-hidden">Search</label>
          <input
            id="txn-search"
            className="input"
            type="search"
            placeholder="Search ID, code, merchant or order ref"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ width: 300, maxWidth: '100%' }}
          />
        </div>

        {error && <div className="card-body"><ErrorNotice title="Could not load transactions" error={error} /></div>}
        {loading && !data && <div className="card-body"><SkeletonLines count={6} /></div>}
        {data && data.items.length === 0 && <EmptyState title="No transactions match">Try another filter or search.</EmptyState>}

        {data && data.items.length > 0 && (
          <div className="table-wrap" style={{ opacity: loading ? 0.6 : 1 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Transaction</th>
                  <th>Time</th>
                  <th>Merchant</th>
                  <th>Card</th>
                  <th className="num">Amount</th>
                  <th>Status</th>
                  <th>Response</th>
                  <th>Category</th>
                  <th><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((t) => (
                  <tr key={t.transaction_id} className="clickable" onClick={() => navigate(`/transactions/${t.transaction_id}`)}>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }}>{t.transaction_id}</td>
                    <td className="muted" style={{ whiteSpace: 'nowrap' }}>{formatDateTime(t.created_at)}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>{t.merchant_name}</td>
                    <td className="muted" style={{ whiteSpace: 'nowrap' }}>{t.card_brand} •••• {t.card_last4}</td>
                    <td className="num" style={{ whiteSpace: 'nowrap' }}>{formatMoney(t.amount, t.currency)}</td>
                    <td><StatusBadge status={t.status} /></td>
                    <td>
                      {t.response_code ? (
                        <span title={t.response_description ?? ''}><code>{t.response_code}</code> <span className="muted">{t.response_description}</span></span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td><CategoryBadge category={t.response_category} /></td>
                    <td>
                      <button
                        type="button"
                        className="btn small"
                        onClick={(e) => {
                          e.stopPropagation()
                          navigate(`/investigate/${t.transaction_id}`)
                        }}
                      >
                        Investigate
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {data && data.total > 0 && (
          <div className="pager">
            <span className="subtle">
              {data.offset + 1}–{data.offset + data.items.length} of {data.total}
            </span>
            <div className="row">
              <button type="button" className="btn small" disabled={page === 0} onClick={() => set({ page: String(page - 1) })}>← Previous</button>
              <span className="subtle">Page {page + 1} of {pages}</span>
              <button type="button" className="btn small" disabled={page + 1 >= pages} onClick={() => set({ page: String(page + 1) })}>Next →</button>
            </div>
          </div>
        )}
      </section>
    </>
  )
}
