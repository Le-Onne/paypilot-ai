import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { InvestigationsProvider } from '../lib/investigations'
import { OverviewPage } from '../pages/OverviewPage'

const overview = {
  total: 70, approved: 40, declined: 18, failed: 12, approval_rate: 0.5714, currency: 'MYR',
  total_amount: '30000.00', failed_amount: '9000.50', first_at: '2026-03-02T00:33:00+08:00', last_at: '2026-03-08T10:00:00+08:00',
  by_status: [],
  by_category: [{ key: 'ISSUER_DECLINE', label: 'Issuer decline', count: 12, amount: '5000.00' }],
  top_response_codes: [{ code: '05', description: 'Do not honour', category: 'ISSUER_DECLINE', count: 5 }],
  by_merchant: [{ merchant_id: 'MER-0001', name: 'Kopi Corner', total: 30, failed: 6, failure_rate: 0.2 }],
  by_entry_mode: [{ merchant_id: 'CHIP', name: 'Chip', total: 20, failed: 2, failure_rate: 0.1 }],
  by_day: [{ date: '2026-03-02', approved: 5, declined: 2, failed: 1 }],
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    const body = url.endsWith('/stats/overview') ? overview : url.endsWith('/evaluations/runs') ? [] : {}
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }))
  }))
})
afterEach(() => vi.unstubAllGlobals())

describe('OverviewPage', () => {
  it('shows the headline numbers and links breakdowns to filtered transactions', async () => {
    render(<MemoryRouter><InvestigationsProvider><OverviewPage /></InvestigationsProvider></MemoryRouter>)
    expect(await screen.findByText('57%')).toBeInTheDocument()
    expect(screen.getByText('Issuer decline').closest('a')).toHaveAttribute('href', '/transactions?category=ISSUER_DECLINE')
    expect(screen.getByText('Do not honour').closest('a')).toHaveAttribute('href', '/transactions?q=05')
    expect(screen.getByText('20%')).toBeInTheDocument()
    expect(screen.getByLabelText('2026-03-02: 5 approved, 2 declined, 1 failed')).toBeInTheDocument()
    expect(await screen.findByText(/No runs yet/)).toBeInTheDocument()
  })
})
