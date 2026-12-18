import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { InvestigationsProvider } from '../lib/investigations'
import { SystemProvider } from '../lib/system'
import { InvestigatePage } from '../pages/InvestigatePage'
import { logs, result, scenario, transaction } from './fixtures'

const status = {
  version: '0.6.0', llm_provider: 'anthropic', llm_model: 'claude-opus-5-5', llm_configured: true, offline_mode: false,
  default_engine: 'workflow', embedding_model: 'default',
  database: { ready: true, detail: '70 transactions' }, knowledge_base: { ready: true, detail: '40 chunks indexed' },
}

const chunk = {
  chunk_id: 'rc-issuer-declines::001', doc_id: 'rc-issuer-declines', title: 'Issuer declines', section: '05 Do not honour',
  category: 'response_code', source: 'response_codes/issuer_declines.md', codes: ['05'], text: 'Code 05 means the issuer refused.',
}

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}

let investigateCalls = 0
let followups: { question: string; history: unknown[] }[] = []

beforeEach(() => {
  investigateCalls = 0
  followups = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const path = url.replace(/^\/api/, '')
    if (path === '/system/status') return json(status)
    if (path === '/transactions/TXN-2026-001') return json(transaction)
    if (path === '/transactions/TXN-2026-001/logs') return json(logs)
    if (path === '/investigations' && init?.method === 'POST') {
      investigateCalls += 1
      return json(result)
    }
    if (path === '/investigations/followup' && init?.method === 'POST') {
      followups.push(JSON.parse(String(init.body)))
      return json({
        transaction_id: 'TXN-2026-001', model: 'claude-opus-5-5', citations: ['log:2', 'log:77'],
        answer: 'No. The issuer refused it with 05 [log:2], and retrying will not help [log:77].',
        citation_warnings: ["answer citation 'log:77': no such log line was returned"],
        tool_calls: [], llm_turns: 1, input_tokens: 3000, output_tokens: 120,
      })
    }
    if (path === '/investigations/graph') return json({ detail: 'down' }, 500) // the page falls back to the built-in shape
    if (path.startsWith('/knowledge/chunks/')) return json(chunk)
    if (path === '/evaluations/scenarios/TXN-2026-001') return json(scenario)
    if (path.startsWith('/transactions')) return json({ total: 0, limit: 200, offset: 0, items: [] })
    return json({ detail: 'not found' }, 404)
  }))
})

afterEach(() => vi.unstubAllGlobals())

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <SystemProvider>
        <InvestigationsProvider>
          <Routes>
            <Route path="/" element={<InvestigatePage />} />
            <Route path="/investigate" element={<InvestigatePage />} />
            <Route path="/investigate/:transactionId" element={<InvestigatePage />} />
          </Routes>
        </InvestigationsProvider>
      </SystemProvider>
    </MemoryRouter>,
  )
}

describe('InvestigatePage', () => {
  it('does not spend tokens just because the page was opened', async () => {
    renderAt('/investigate/TXN-2026-001')
    expect(await screen.findByRole('button', { name: 'Run investigation' })).toBeInTheDocument()
    expect(screen.getByText(/costs a few cents/)).toBeInTheDocument()
    expect(investigateCalls).toBe(0)
  })

  it('runs from the search box and shows the structured report', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await user.type(screen.getByLabelText('Transaction ID'), 'txn-2026-001')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))

    expect(await screen.findByText('The issuing bank refused the authorisation.')).toBeInTheDocument()
    expect(investigateCalls).toBe(1)
    expect(screen.getByText('High confidence')).toBeInTheDocument()
    expect(screen.getByText('Ask the cardholder to contact their bank')).toBeInTheDocument()
    expect(screen.getByText('1 citation problem')).toBeInTheDocument()
    // workflow path: the visited branch is marked, the others are not
    expect(screen.getByTitle('issuer_decline_docs: visited')).toBeInTheDocument()
    expect(screen.getByTitle('gateway_docs: not visited')).toBeInTheDocument()
    // answer key comparison
    expect(await screen.findByText('✗ Differs')).toBeInTheDocument()
  })

  it('opens a cited document in the side panel', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await user.type(screen.getByLabelText('Transaction ID'), 'TXN-2026-001')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    await user.click(await screen.findByRole('button', { name: /rc-issuer-declines::001/ }))

    const panel = await screen.findByRole('dialog')
    expect(await within(panel).findByText('Code 05 means the issuer refused.')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows a cited log line with its neighbours', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await user.type(screen.getByLabelText('Transaction ID'), 'TXN-2026-001')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    await user.click(await screen.findByRole('button', { name: 'log:2' }))
    const panel = await screen.findByRole('dialog')
    expect(within(panel).getAllByText('Issuer response received: 05.').length).toBeGreaterThan(0)
  })

  it('marks a citation that failed the backend check', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await user.type(screen.getByLabelText('Transaction ID'), 'TXN-2026-001')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    await user.click(await screen.findByRole('button', { name: 'log:99 (failed the citation check)' }))
    const panel = await screen.findByRole('dialog')
    expect(within(panel).getByText('Failed the citation check')).toBeInTheDocument()
  })
})

describe('Follow-up chat', () => {
  it('asks a question, renders cited answer chips, and sends the history next time', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await user.type(screen.getByLabelText('Transaction ID'), 'TXN-2026-001')
    await user.click(screen.getByRole('button', { name: 'Investigate' }))
    await user.click(await screen.findByRole('button', { name: 'Can the merchant retry this payment?' }))

    expect(await screen.findByText(/The issuer refused it with 05/)).toBeInTheDocument()
    expect(followups[0]).toMatchObject({ question: 'Can the merchant retry this payment?', history: [] })
    expect(screen.getByRole('button', { name: 'log:77 (failed the citation check)' })).toBeInTheDocument()
    expect(screen.getByText(/1 citation failed the check/)).toBeInTheDocument()

    await user.type(screen.getByLabelText('Follow-up question'), 'And the cardholder?')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await screen.findAllByText(/The issuer refused it with 05/)
    expect(followups[1].history).toHaveLength(2)

    // a flagged answer citation opens the panel with the reason
    await user.click(screen.getAllByRole('button', { name: 'log:77 (failed the citation check)' })[0])
    expect(await within(await screen.findByRole('dialog')).findByText(/no such log line/)).toBeInTheDocument()
  })
})
