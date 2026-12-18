import type { WorkflowGraph } from '../api/types'

export type Row = { kind: 'single'; id: string; nodeKind: string } | { kind: 'branches'; ids: string[] }

/** Group the graph's nodes into rows: one node per row, except the retrieval branches side by side. */
export function layoutRows(graph: WorkflowGraph): Row[] {
  const rows: Row[] = []
  for (const node of graph.nodes) {
    if (node.kind === 'retrieval') {
      const last = rows[rows.length - 1]
      if (last?.kind === 'branches') last.ids.push(node.id)
      else rows.push({ kind: 'branches', ids: [node.id] })
    } else {
      rows.push({ kind: 'single', id: node.id, nodeKind: node.kind })
    }
  }
  return rows
}
