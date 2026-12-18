import type { ReactNode } from 'react'

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="row muted" role="status">
      <span className="spinner" aria-hidden />
      {label ?? 'Loading…'}
    </span>
  )
}

export function ErrorNotice({ title, error, children }: { title?: string; error: Error | string; children?: ReactNode }) {
  const message = typeof error === 'string' ? error : error.message
  return (
    <div className="notice bad" role="alert">
      <span className="icon" aria-hidden>!</span>
      <div>
        <strong>{title ?? 'Something went wrong'}</strong>
        <p className="muted">{message}</p>
        {children}
      </div>
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      {children}
    </div>
  )
}

export function SkeletonLines({ count = 3 }: { count?: number }) {
  return (
    <div className="stack" style={{ gap: 10 }} aria-hidden>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="skeleton" style={{ width: `${90 - i * 15}%` }} />
      ))}
    </div>
  )
}
