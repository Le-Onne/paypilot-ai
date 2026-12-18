import { Link, useParams } from 'react-router'
import { api } from '../api/client'
import { LogTimeline } from '../components/LogTimeline'
import { ErrorNotice, SkeletonLines } from '../components/States'
import { TransactionCard } from '../components/TransactionCard'
import { useAsync } from '../lib/useAsync'

export function TransactionDetailPage() {
  const { transactionId = '' } = useParams()
  const transaction = useAsync(() => api.getTransaction(transactionId), [transactionId])
  const logs = useAsync(() => api.getTransactionLogs(transactionId), [transactionId])

  return (
    <>
      <div className="page-header">
        <div>
          <p className="subtle"><Link to="/transactions">← Transactions</Link></p>
          <h1 className="mono">{transactionId}</h1>
        </div>
      </div>
      <div className="stack">
        {transaction.error && <ErrorNotice title={`Can't load ${transactionId}`} error={transaction.error} />}
        {transaction.loading && <div className="card card-body"><SkeletonLines /></div>}
        {transaction.data && (
          <TransactionCard
            transaction={transaction.data}
            actions={<Link className="btn primary" to={`/investigate/${transactionId}`}>Investigate →</Link>}
          />
        )}
        <section className="card">
          <header className="card-header">
            <h2>Processing log</h2>
            {logs.data && <span className="count">{logs.data.count} lines</span>}
          </header>
          {logs.error && <div className="card-body"><ErrorNotice error={logs.error} /></div>}
          {logs.loading && <div className="card-body"><SkeletonLines count={5} /></div>}
          {logs.data && <LogTimeline logs={logs.data.logs} />}
        </section>
      </div>
    </>
  )
}
