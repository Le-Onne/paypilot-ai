import type { ActionOwner, CauseCategory, Confidence } from '../api/types'

export function formatMoney(amount: string, currency: string): string {
  const value = Number(amount)
  if (Number.isNaN(value)) return `${currency} ${amount}`
  return new Intl.NumberFormat('en-MY', { style: 'currency', currency }).format(value)
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('en-GB', {
    day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
  })
}

export function formatTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
    + `.${String(date.getMilliseconds()).padStart(3, '0')}`
}

export function formatPercent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return 'n/a'
  return `${(value * 100).toFixed(digits)}%`
}

export function formatUsd(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined) return 'n/a'
  return `$${value.toFixed(digits)}`
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat('en-US').format(Math.round(value))
}

/** "ISSUER_DECLINE" -> "Issuer decline", "issuer_decline_docs" -> "Issuer decline docs" */
export function humanize(text: string): string {
  const words = text.replace(/^__|__$/g, '').split('_').filter(Boolean).join(' ').toLowerCase()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export const CATEGORY_LABELS: Record<CauseCategory, string> = {
  ISSUER_DECLINE: 'Issuer decline',
  NETWORK_ERROR: 'Network error',
  SYSTEM_ERROR: 'System error',
  GATEWAY_ERROR: 'Gateway error',
  GATEWAY_REJECTED: 'Gateway rejected',
  AUTHENTICATION_FAILED: 'Authentication failed',
  NO_FAILURE: 'No failure',
  UNKNOWN: 'Unknown',
}

export function categoryLabel(category: string | null | undefined): string {
  if (!category) return 'n/a'
  return CATEGORY_LABELS[category as CauseCategory] ?? humanize(category)
}

export const CONFIDENCE_LEVEL: Record<Confidence, number> = { low: 1, medium: 2, high: 3 }

export const OWNER_LABELS: Record<ActionOwner, string> = {
  merchant: 'Merchant',
  support: 'Support',
  acquirer_operations: 'Acquirer ops',
  cardholder: 'Cardholder',
}

export const SYSTEM_LABELS: Record<string, string> = {
  no_rag: 'No RAG',
  rag_only: 'RAG only',
  agent: 'Agent (tools)',
  workflow: 'Workflow',
}
