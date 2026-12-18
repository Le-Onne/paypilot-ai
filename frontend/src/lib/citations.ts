// Citations in a report point at real data, in one of three formats:
//   transaction:<field>   a field of the transaction record
//   log:<sequence>        a processing log line
//   doc:<chunk_id>        a documentation chunk from the knowledge base

export type Citation =
  | { kind: 'transaction'; ref: string; raw: string }
  | { kind: 'log'; ref: string; sequence: number; raw: string }
  | { kind: 'doc'; ref: string; raw: string }
  | { kind: 'invalid'; ref: string; raw: string }

export function parseCitation(raw: string): Citation | null {
  const text = raw.trim()
  if (!text) return null
  const match = /^(transaction|log|doc):(.+)$/.exec(text)
  if (!match) return { kind: 'invalid', ref: text, raw: text }
  const [, kind, ref] = match
  if (kind === 'log') {
    const sequence = Number.parseInt(ref, 10)
    return Number.isNaN(sequence) ? { kind: 'invalid', ref, raw: text } : { kind: 'log', ref, sequence, raw: text }
  }
  return { kind: kind as 'transaction' | 'doc', ref, raw: text }
}

/** Short label for a citation chip: "log 8", "doc rc-issuer-declines::001", "txn response_code". */
export function citationLabel(c: Citation): string {
  switch (c.kind) {
    case 'log':
      return `log ${c.sequence}`
    case 'doc':
      return c.ref
    case 'transaction':
      return c.ref
    default:
      return c.raw
  }
}

/** Every log sequence number a report cites, so the log timeline can highlight them. */
export function citedLogSequences(citations: string[]): Set<number> {
  const out = new Set<number>()
  for (const raw of citations) {
    const c = parseCitation(raw)
    if (c?.kind === 'log') out.add(c.sequence)
  }
  return out
}

/** A citation is flagged when a backend citation warning quotes it. */
export function isFlagged(raw: string, warnings: string[]): boolean {
  return warnings.some((w) => w.includes(`'${raw}'`) || w.includes(`"${raw}"`))
}

/** Read a field from the transaction for a transaction:<field> citation (supports a.b paths). */
export function transactionField(transaction: object, path: string): unknown {
  let value: unknown = transaction
  for (const part of path.split('.')) {
    if (value && typeof value === 'object' && part in value) {
      value = (value as Record<string, unknown>)[part]
    } else {
      return undefined
    }
  }
  return value
}
