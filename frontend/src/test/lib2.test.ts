import { describe, expect, it } from 'vitest'
import { splitCitations } from '../lib/citedText'

describe('splitCitations', () => {
  it('turns inline [kind:ref] citations into parts', () => {
    expect(splitCitations('No [log:8]. See [doc:rc-x::001] and [transaction:merchant.name].')).toEqual([
      { kind: 'text', text: 'No ' },
      { kind: 'cite', citation: 'log:8' },
      { kind: 'text', text: '. See ' },
      { kind: 'cite', citation: 'doc:rc-x::001' },
      { kind: 'text', text: ' and ' },
      { kind: 'cite', citation: 'transaction:merchant.name' },
      { kind: 'text', text: '.' },
    ])
  })

  it('leaves ordinary brackets alone', () => {
    expect(splitCitations('Amount [MYR] only')).toEqual([{ kind: 'text', text: 'Amount [MYR] only' }])
  })
})
