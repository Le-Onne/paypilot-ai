import type { EvalScenario, InvestigationResult, Transaction, TransactionLogs } from '../api/types'

export const transaction: Transaction = {
  transaction_id: 'TXN-2026-001',
  transaction_type: 'PURCHASE',
  amount: '250.00',
  currency: 'MYR',
  card_brand: 'VISA',
  card_last4: '4242',
  entry_mode: 'CHIP',
  status: 'DECLINED',
  response_code: '05',
  auth_code: null,
  stan: '000123',
  rrn: '612345678901',
  merchant_reference: 'ORD-1',
  created_at: '2026-03-01T10:15:00+08:00',
  merchant: { merchant_id: 'MER-0001', name: 'Kopi Corner', mcc: '5814', city: 'Kuala Lumpur', country: 'MY' },
  terminal: { terminal_id: 'TID-10001', terminal_type: 'POS', model: 'X1', status: 'ACTIVE' },
  response: { code: '05', description: 'Do not honour', category: 'ISSUER_DECLINE', source: 'ISO8583', is_retryable: false },
}

export const logs: TransactionLogs = {
  transaction_id: 'TXN-2026-001',
  count: 2,
  logs: [
    { sequence: 1, logged_at: '2026-03-01T10:15:00+08:00', component: 'POS_TERMINAL', level: 'INFO', event: 'CARD_READ', message: 'Card read.' },
    { sequence: 2, logged_at: '2026-03-01T10:15:01+08:00', component: 'ISSUER', level: 'WARN', event: 'ISSUER_RESPONSE', message: 'Issuer response received: 05.' },
  ],
}

export const result: InvestigationResult = {
  transaction_id: 'TXN-2026-001',
  engine: 'workflow',
  model: 'claude-opus-5-5',
  report: {
    transaction_id: 'TXN-2026-001',
    summary: 'The cardholder’s bank declined the payment with code 05.',
    facts: [{ statement: 'Response code was 05', citation: 'transaction:response_code' }],
    probable_cause: {
      category: 'ISSUER_DECLINE',
      summary: 'The issuing bank refused the authorisation.',
      explanation: 'The issuer answered 05 Do not honour.',
      confidence: 'high',
    },
    evidence: [
      { claim: 'The issuer answered 05', citation: 'log:2' },
      { claim: 'A made-up source', citation: 'log:99' },
    ],
    recommended_actions: [{ action: 'Ask the cardholder to contact their bank', owner: 'merchant', citation: 'doc:rc-issuer-declines::001' }],
    uncertainties: ['Why the issuer declined is not visible to the acquirer.'],
  },
  citation_warnings: ["evidence citation 'log:99': no such log line was returned"],
  tool_calls: [{ name: 'submit_report', arguments: {}, is_error: false }],
  llm_turns: 1,
  input_tokens: 4200,
  output_tokens: 800,
  workflow: {
    failure_type: 'ISSUER_DECLINE',
    failure_point: 'ISSUER',
    branch: 'issuer_decline_docs',
    path: ['fetch_transaction', 'fetch_logs', 'classify_failure', 'issuer_decline_docs', 'analyze', 'check_report'],
    attempts: 1,
    unresolved_issues: [],
  },
}

export const scenario: EvalScenario = {
  transaction_id: 'TXN-2026-001',
  flow: 'issuer_decline',
  response_code: '05',
  expected: {
    category: 'ISSUER_DECLINE',
    failure_point: 'ISSUER',
    root_cause: 'The issuer declined with 05.',
    key_points: [
      { point: 'the issuer declined', match: [['issuer', 'bank'], ['declin', 'refus']] },
      { point: 'mentions stand-in', match: [['stand-in']] },
    ],
    evidence_events: ['ISSUER_RESPONSE'],
    expected_docs: ['rc-issuer-declines'],
    difficulty: 'easy',
  },
}
