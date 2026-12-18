import type { Transaction } from '../api/types'
import { formatDateTime, formatMoney, humanize } from '../lib/format'
import { CategoryBadge, StatusBadge } from './Badges'

/** Header card: who paid whom, how much, and what the network answered. */
export function TransactionCard({ transaction: t, actions }: { transaction: Transaction; actions?: React.ReactNode }) {
  return (
    <section className="card">
      <div className="card-body stack">
        <div className="txn-hero">
          <span className="id">{t.transaction_id}</span>
          <StatusBadge status={t.status} />
          {t.response && <CategoryBadge category={t.response.category} />}
          <span className="spacer" />
          <span className="amount">{formatMoney(t.amount, t.currency)}</span>
          {actions}
        </div>
        <dl className="kv">
          <div>
            <dt>Merchant</dt>
            <dd>{t.merchant.name}</dd>
          </div>
          <div>
            <dt>Response</dt>
            <dd>
              {t.response ? (
                <>
                  <code>{t.response.code}</code> {t.response.description}
                </>
              ) : (
                'None'
              )}
            </dd>
          </div>
          <div>
            <dt>Card</dt>
            <dd style={{ whiteSpace: 'nowrap' }}>
              {t.card_brand} •••• {t.card_last4}
            </dd>
          </div>
          <div>
            <dt>Entry mode</dt>
            <dd>{humanize(t.entry_mode)}</dd>
          </div>
          <div>
            <dt>Terminal</dt>
            <dd>
              {t.terminal.terminal_id} <span className="subtle">({t.terminal.terminal_type})</span>
            </dd>
          </div>
          <div>
            <dt>Created</dt>
            <dd>{formatDateTime(t.created_at)}</dd>
          </div>
          <div>
            <dt>STAN / RRN</dt>
            <dd className="mono">
              {t.stan} / {t.rrn}
            </dd>
          </div>
          <div>
            <dt>Auth code</dt>
            <dd className="mono">{t.auth_code ?? '—'}</dd>
          </div>
        </dl>
      </div>
    </section>
  )
}
