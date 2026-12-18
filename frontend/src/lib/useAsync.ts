import { useEffect, useState } from 'react'

export interface AsyncState<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
}

/**
 * Run an async function whenever its dependencies change, and track the result.
 *
 * While a new call is in flight the previous data stays available (so a table
 * can dim instead of flashing empty). Answers from an earlier call that arrive
 * late are ignored, so fast typing never shows stale results.
 */
export function useAsync<T>(fn: () => Promise<T>, deps: readonly unknown[]): AsyncState<T> {
  const key = JSON.stringify(deps)
  const [state, setState] = useState<{ key?: string; data?: T; error?: Error }>({})

  useEffect(() => {
    let current = true
    fn().then(
      (data) => current && setState({ key, data }),
      (error: Error) => current && setState((prev) => ({ key, data: prev.data, error })),
    )
    return () => {
      current = false
    }
    // `key` stands for `deps`; `fn` is a new closure each render on purpose.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const loading = state.key !== key
  return { data: state.error && !loading ? undefined : state.data, error: loading ? undefined : state.error, loading }
}
