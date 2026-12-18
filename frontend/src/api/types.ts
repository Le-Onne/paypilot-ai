// TypeScript mirrors of the backend's Pydantic models (backend/app/...).
// Keep these in step with the Python side; the field names are identical.

export type TxnStatus = 'APPROVED' | 'DECLINED' | 'FAILED'

export type CauseCategory =
  | 'ISSUER_DECLINE'
  | 'NETWORK_ERROR'
  | 'SYSTEM_ERROR'
  | 'GATEWAY_ERROR'
  | 'GATEWAY_REJECTED'
  | 'AUTHENTICATION_FAILED'
  | 'NO_FAILURE'
  | 'UNKNOWN'

export type Confidence = 'high' | 'medium' | 'low'
export type ActionOwner = 'merchant' | 'support' | 'acquirer_operations' | 'cardholder'
export type Engine = 'workflow' | 'agent'

// --- transactions (app/api/schemas.py) -------------------------------------

export interface TransactionSummary {
  transaction_id: string
  created_at: string
  amount: string // Decimal arrives as a string: no float rounding on money
  currency: string
  card_brand: string
  card_last4: string
  entry_mode: string
  status: TxnStatus
  response_code: string | null
  response_description: string | null
  response_category: string | null
  merchant_name: string
}

export interface TransactionPage {
  total: number
  limit: number
  offset: number
  items: TransactionSummary[]
}

export interface Transaction {
  transaction_id: string
  transaction_type: string
  amount: string
  currency: string
  card_brand: string
  card_last4: string
  entry_mode: string
  status: TxnStatus
  response_code: string | null
  auth_code: string | null
  stan: string
  rrn: string
  merchant_reference: string | null
  created_at: string
  merchant: { merchant_id: string; name: string; mcc: string; city: string; country: string }
  terminal: { terminal_id: string; terminal_type: string; model: string; status: string }
  response: {
    code: string
    description: string
    category: string
    source: string
    is_retryable: boolean
  } | null
}

export interface LogLine {
  sequence: number
  logged_at: string
  component: string
  level: 'INFO' | 'WARN' | 'ERROR'
  event: string
  message: string
}

export interface TransactionLogs {
  transaction_id: string
  count: number
  logs: LogLine[]
}

// --- investigations (app/ai/report.py, app/ai/investigator.py) --------------

export interface InvestigationReport {
  transaction_id: string
  summary: string
  facts: { statement: string; citation: string }[]
  probable_cause: {
    category: CauseCategory
    summary: string
    explanation: string
    confidence: Confidence
  }
  evidence: { claim: string; citation: string }[]
  recommended_actions: { action: string; owner: ActionOwner; citation: string }[]
  uncertainties: string[]
}

export interface ToolCallRecord {
  name: string
  arguments: Record<string, unknown>
  is_error: boolean
}

export interface WorkflowTrace {
  failure_type: string
  failure_point: string | null
  branch: string
  path: string[]
  attempts: number
  unresolved_issues: string[]
}

export interface InvestigationResult {
  transaction_id: string
  engine: Engine
  model: string
  report: InvestigationReport
  citation_warnings: string[]
  tool_calls: ToolCallRecord[]
  llm_turns: number
  input_tokens: number
  output_tokens: number
  workflow: WorkflowTrace | null
}

export interface WorkflowGraph {
  nodes: { id: string; kind: 'start' | 'end' | 'step' | 'retrieval' | 'llm' }[]
  edges: { source: string; target: string; conditional: boolean }[]
}

// --- knowledge base (app/rag/retriever.py) ----------------------------------

export interface DocChunk {
  chunk_id: string
  doc_id: string
  title: string
  section: string
  category: string
  source: string
  codes: string[]
  text: string
}

// --- evaluation (app/api/evaluations.py, app/evaluation/dataset.py) ---------

export interface EvalRunInfo {
  run_id: string
  started_at: string | null
  model: string | null
  offline: boolean
  systems: string[]
  scenario_count: number | null
  spent_usd: number | null
  has_report: boolean
}

export type CsvRow = Record<string, string | number | boolean | null>

export interface EvalRunDetail extends EvalRunInfo {
  config: Record<string, unknown>
  summary: CsvRow[]
  results: CsvRow[]
  report_markdown: string | null
}

export interface EvalScenario {
  transaction_id: string
  flow: string
  response_code: string
  expected: {
    category: CauseCategory
    failure_point: string | null
    root_cause: string
    key_points: { point: string; match: string[][] }[]
    evidence_events: string[]
    expected_docs: string[]
    difficulty: 'easy' | 'medium' | 'hard'
  }
}

// --- system (app/api/system.py) ---------------------------------------------

export interface ComponentStatus {
  ready: boolean
  detail: string
}

export interface SystemStatus {
  version: string
  llm_provider: string
  llm_model: string
  llm_configured: boolean
  offline_mode: boolean
  default_engine: Engine
  embedding_model: string
  database: ComponentStatus
  knowledge_base: ComponentStatus
}

// --- Phase 6 part 2: stats and follow-up chat -------------------------------

export interface CountRow {
  key: string
  label: string
  count: number
  amount: string
}

export interface BreakdownRow {
  merchant_id: string // the key (merchant id, or entry mode for by_entry_mode)
  name: string
  total: number
  failed: number
  failure_rate: number
}

export interface Overview {
  total: number
  approved: number
  declined: number
  failed: number
  approval_rate: number
  currency: string | null
  total_amount: string
  failed_amount: string
  first_at: string | null
  last_at: string | null
  by_status: CountRow[]
  by_category: CountRow[]
  top_response_codes: { code: string; description: string; category: string; count: number }[]
  by_merchant: BreakdownRow[]
  by_entry_mode: BreakdownRow[]
  by_day: { date: string; approved: number; declined: number; failed: number }[]
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface FollowUpResult {
  transaction_id: string
  model: string
  answer: string
  citations: string[]
  citation_warnings: string[]
  tool_calls: ToolCallRecord[]
  llm_turns: number
  input_tokens: number
  output_tokens: number
}
