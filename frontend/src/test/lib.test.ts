import { describe, expect, it } from 'vitest'
import { citedLogSequences, isFlagged, parseCitation, transactionField } from '../lib/citations'
import { categoryLabel, formatMoney, humanize } from '../lib/format'
import { keyPointFound, scoreReport } from '../lib/scoring'
import { layoutRows } from '../lib/workflowLayout'
import { result, scenario, transaction } from './fixtures'

describe('citations', () => {
  it('parses the three citation formats', () => {
    expect(parseCitation('log:8')).toMatchObject({ kind: 'log', sequence: 8 })
    expect(parseCitation('doc:rc-issuer-declines::001')).toMatchObject({ kind: 'doc', ref: 'rc-issuer-declines::001' })
    expect(parseCitation('transaction:merchant.name')).toMatchObject({ kind: 'transaction', ref: 'merchant.name' })
    expect(parseCitation('  ')).toBeNull()
    expect(parseCitation('see the logs')?.kind).toBe('invalid')
    expect(parseCitation('log:abc')?.kind).toBe('invalid')
  })

  it('collects cited log lines and flags citations the backend warned about', () => {
    expect([...citedLogSequences(['log:2', 'doc:x', 'log:5', 'log:2'])].sort()).toEqual([2, 5])
    expect(isFlagged('log:99', result.citation_warnings)).toBe(true)
    expect(isFlagged('log:2', result.citation_warnings)).toBe(false)
  })

  it('reads nested transaction fields', () => {
    expect(transactionField(transaction, 'response_code')).toBe('05')
    expect(transactionField(transaction, 'merchant.name')).toBe('Kopi Corner')
    expect(transactionField(transaction, 'nope.field')).toBeUndefined()
  })
})

describe('scoring (mirrors backend/app/evaluation/metrics.py)', () => {
  it('needs one phrase from every group', () => {
    expect(keyPointFound([['issuer', 'bank'], ['declin']], 'The BANK declined it')).toBe(true)
    expect(keyPointFound([['issuer', 'bank'], ['declin']], 'The bank approved it')).toBe(false)
  })

  it('counts the cause right only when the category and every key point match', () => {
    const score = scoreReport(result.report, scenario)
    expect(score.categoryCorrect).toBe(true)
    expect(score.points).toEqual([
      { point: 'the issuer declined', found: true },
      { point: 'mentions stand-in', found: false },
    ])
    expect(score.causeCorrect).toBe(false)
  })
})

describe('formatting', () => {
  it('formats money, labels and names', () => {
    expect(formatMoney('250.00', 'MYR')).toContain('250.00')
    expect(categoryLabel('ISSUER_DECLINE')).toBe('Issuer decline')
    expect(categoryLabel('SOMETHING_NEW')).toBe('Something new')
    expect(humanize('issuer_decline_docs')).toBe('Issuer decline docs')
  })
})

describe('workflow layout', () => {
  it('puts the retrieval branches side by side and everything else in a column', () => {
    const rows = layoutRows({
      nodes: [
        { id: '__start__', kind: 'start' },
        { id: 'classify_failure', kind: 'step' },
        { id: 'a_docs', kind: 'retrieval' },
        { id: 'b_docs', kind: 'retrieval' },
        { id: 'analyze', kind: 'llm' },
      ],
      edges: [],
    })
    expect(rows).toEqual([
      { kind: 'single', id: '__start__', nodeKind: 'start' },
      { kind: 'single', id: 'classify_failure', nodeKind: 'step' },
      { kind: 'branches', ids: ['a_docs', 'b_docs'] },
      { kind: 'single', id: 'analyze', nodeKind: 'llm' },
    ])
  })
})
