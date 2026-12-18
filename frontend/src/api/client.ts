// A small typed wrapper around fetch() for the PayPilot API.
//
// Requests go to /api/... by default; the Vite dev server forwards them to
// FastAPI (see vite.config.ts). Set VITE_API_URL to call the API directly.

import type {
  DocChunk,
  Engine,
  EvalRunDetail,
  EvalRunInfo,
  ChatMessage,
  EvalScenario,
  FollowUpResult,
  InvestigationReport,
  Overview,
  InvestigationResult,
  SystemStatus,
  Transaction,
  TransactionLogs,
  TransactionPage,
  TxnStatus,
  WorkflowGraph,
} from './types'

const BASE_URL = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? '/api'

/** An HTTP error from the API, with FastAPI's `detail` message when there is one. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the PayPilot API. Is the backend running on port 8000?')
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string') return body.detail
    if (Array.isArray(body?.detail)) {
      // FastAPI validation errors: [{loc, msg, ...}]
      return body.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join('; ')
    }
  } catch {
    // not JSON
  }
  if (response.status === 502 || response.status === 504) {
    return 'The API did not answer (bad gateway). Is the backend running on port 8000?'
  }
  return `Request failed with HTTP ${response.status}`
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const api = {
  systemStatus: () => request<SystemStatus>('/system/status'),

  statsOverview: () => request<Overview>('/stats/overview'),

  listTransactions: (params: { status?: TxnStatus | ''; q?: string; category?: string; limit?: number; offset?: number }) =>
    request<TransactionPage>(`/transactions${query(params)}`),
  getTransaction: (id: string) => request<Transaction>(`/transactions/${encodeURIComponent(id)}`),
  getTransactionLogs: (id: string) => request<TransactionLogs>(`/transactions/${encodeURIComponent(id)}/logs`),

  investigate: (transactionId: string, engine: Engine) =>
    request<InvestigationResult>('/investigations', {
      method: 'POST',
      body: JSON.stringify({ transaction_id: transactionId, engine }),
    }),
  followUp: (transactionId: string, report: InvestigationReport, history: ChatMessage[], question: string) =>
    request<FollowUpResult>('/investigations/followup', {
      method: 'POST',
      body: JSON.stringify({ transaction_id: transactionId, report, history, question }),
    }),
  workflowGraph: () => request<WorkflowGraph>('/investigations/graph'),

  getChunk: (chunkId: string) => request<DocChunk>(`/knowledge/chunks/${encodeURIComponent(chunkId)}`),

  listEvalRuns: () => request<EvalRunInfo[]>('/evaluations/runs'),
  getEvalRun: (runId: string) => request<EvalRunDetail>(`/evaluations/runs/${encodeURIComponent(runId)}`),
  getScenario: (transactionId: string) =>
    request<EvalScenario>(`/evaluations/scenarios/${encodeURIComponent(transactionId)}`),
}
