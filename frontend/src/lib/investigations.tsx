// Keeps investigation results for this browser tab.
//
// A real investigation calls the LLM: it takes a while and costs money. So a
// result is kept (in memory and in sessionStorage) and shown again when you
// come back to the same transaction, instead of being re-run. "Run again"
// is always an explicit click.

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api/client'
import type { Engine, InvestigationResult } from '../api/types'

const STORAGE_KEY = 'paypilot.investigations.v1'

export interface InvestigationEntry {
  result?: InvestigationResult
  error?: string
  running: boolean
  startedAt?: number
  finishedAt?: number
}

interface Store {
  get: (transactionId: string, engine: Engine) => InvestigationEntry | undefined
  run: (transactionId: string, engine: Engine) => Promise<void>
  history: { transactionId: string; engine: Engine; finishedAt: number; category: string }[]
}

const InvestigationsContext = createContext<Store | null>(null)

const keyOf = (transactionId: string, engine: Engine) => `${transactionId.toUpperCase()}|${engine}`

function load(): Record<string, InvestigationEntry> {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as Record<string, InvestigationEntry>) : {}
  } catch {
    return {}
  }
}

function save(entries: Record<string, InvestigationEntry>) {
  try {
    const finished = Object.fromEntries(Object.entries(entries).filter(([, e]) => e.result && !e.running))
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(finished))
  } catch {
    // storage full or disabled: keeping results in memory is enough
  }
}

export function InvestigationsProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<Record<string, InvestigationEntry>>(load)

  const update = useCallback((key: string, entry: InvestigationEntry) => {
    setEntries((prev) => {
      const next = { ...prev, [key]: entry }
      save(next)
      return next
    })
  }, [])

  const run = useCallback(
    async (transactionId: string, engine: Engine) => {
      const id = transactionId.trim().toUpperCase()
      const key = keyOf(id, engine)
      const startedAt = Date.now()
      update(key, { running: true, startedAt })
      try {
        const result = await api.investigate(id, engine)
        update(key, { result, running: false, startedAt, finishedAt: Date.now() })
      } catch (error) {
        update(key, { error: (error as Error).message, running: false, startedAt, finishedAt: Date.now() })
      }
    },
    [update],
  )

  const store = useMemo<Store>(() => {
    const history = Object.entries(entries)
      .filter(([, e]) => e.result && e.finishedAt)
      .map(([key, e]) => {
        const [transactionId, engine] = key.split('|')
        return {
          transactionId,
          engine: engine as Engine,
          finishedAt: e.finishedAt!,
          category: e.result!.report.probable_cause.category,
        }
      })
      .sort((a, b) => b.finishedAt - a.finishedAt)
    return { get: (id, engine) => entries[keyOf(id, engine)], run, history }
  }, [entries, run])

  return <InvestigationsContext.Provider value={store}>{children}</InvestigationsContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useInvestigations(): Store {
  const store = useContext(InvestigationsContext)
  if (!store) throw new Error('useInvestigations must be used inside <InvestigationsProvider>')
  return store
}
