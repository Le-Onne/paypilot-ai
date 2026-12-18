import { citationLabel, parseCitation } from '../lib/citations'

interface Props {
  citation: string
  flagged?: boolean
  selected?: boolean
  onOpen: (citation: string) => void
}

const KIND_LABEL = { transaction: 'txn', log: 'log', doc: 'doc', invalid: '?' } as const

/** A clickable source reference. Opens the citation panel to show what it points at. */
export function CitationChip({ citation, flagged, selected, onOpen }: Props) {
  const parsed = parseCitation(citation)
  if (!parsed) return null
  const classes = ['cite', parsed.kind, flagged ? 'flagged' : '', selected ? 'selected' : ''].join(' ')
  const label = parsed.kind === 'log' ? String(parsed.sequence) : citationLabel(parsed)
  return (
    <button
      type="button"
      className={classes}
      onClick={() => onOpen(citation)}
      aria-label={flagged ? `${citation} (failed the citation check)` : citation}
      title={flagged ? `${citation}: this citation failed the backend check` : `Show ${citation}`}
    >
      <span className="kind">{KIND_LABEL[parsed.kind]}</span>
      {label}
      {flagged && <span aria-label="flagged">⚠</span>}
    </button>
  )
}
