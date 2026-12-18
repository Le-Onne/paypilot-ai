import type { Confidence, TxnStatus } from '../api/types'
import { CONFIDENCE_LEVEL, categoryLabel } from '../lib/format'

const STATUS_TONE: Record<TxnStatus, string> = { APPROVED: 'good', DECLINED: 'bad', FAILED: 'warn' }

export function StatusBadge({ status }: { status: TxnStatus | string }) {
  const tone = STATUS_TONE[status as TxnStatus] ?? ''
  return (
    <span className={`badge ${tone}`}>
      <span className="dot" aria-hidden />
      {status.charAt(0) + status.slice(1).toLowerCase()}
    </span>
  )
}

function categoryTone(category: string | null | undefined): string {
  if (!category) return ''
  if (category === 'NO_FAILURE' || category === 'APPROVED') return 'good'
  if (category === 'UNKNOWN') return ''
  if (category === 'ISSUER_DECLINE' || category === 'AUTHENTICATION_FAILED' || category === 'GATEWAY_REJECTED') {
    return 'bad'
  }
  return 'warn' // technical failures: network, system, gateway
}

export function CategoryBadge({ category }: { category: string | null | undefined }) {
  return <span className={`badge ${categoryTone(category)}`}>{categoryLabel(category)}</span>
}

export function ConfidenceMeter({ confidence }: { confidence: Confidence }) {
  const level = CONFIDENCE_LEVEL[confidence]
  return (
    <span className="confidence" title={`Model confidence: ${confidence}`}>
      <span className="bars" aria-hidden>
        {[1, 2, 3].map((i) => (
          <span key={i} className={i <= level ? 'on' : ''} />
        ))}
      </span>
      {confidence.charAt(0).toUpperCase() + confidence.slice(1)} confidence
    </span>
  )
}
