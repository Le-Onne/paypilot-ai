// The backend's status (/system/status), loaded once and shared by every page.

import { createContext, useContext, type ReactNode } from 'react'
import { api } from '../api/client'
import type { SystemStatus } from '../api/types'
import { useAsync, type AsyncState } from './useAsync'

const SystemContext = createContext<AsyncState<SystemStatus>>({ data: undefined, error: undefined, loading: true })

export function SystemProvider({ children }: { children: ReactNode }) {
  const state = useAsync(() => api.systemStatus(), [])
  return <SystemContext.Provider value={state}>{children}</SystemContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useSystem(): AsyncState<SystemStatus> {
  return useContext(SystemContext)
}
