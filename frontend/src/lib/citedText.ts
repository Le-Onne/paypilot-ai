// Split an answer like "The issuer declined [log:8]. See [doc:x::001]." into
// text and citation parts, so citations can be rendered as clickable chips.

export type Part = { kind: 'text'; text: string } | { kind: 'cite'; citation: string }

const INLINE = /\[((?:transaction|log|doc):[^\]\s]+)\]/g

export function splitCitations(text: string): Part[] {
  const parts: Part[] = []
  let last = 0
  for (const match of text.matchAll(INLINE)) {
    const start = match.index ?? 0
    if (start > last) parts.push({ kind: 'text', text: text.slice(last, start) })
    parts.push({ kind: 'cite', citation: match[1] })
    last = start + match[0].length
  }
  if (last < text.length) parts.push({ kind: 'text', text: text.slice(last) })
  return parts
}
