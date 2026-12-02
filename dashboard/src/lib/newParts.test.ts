import { describe, expect, it } from 'vitest'
import type { ApprovedView, PartView } from '../api/types'
import { approveAllOf, approvedActions, approvingAnyText, NEW_PARTS_POLL_MS, offersAnyText, parseShape, partShown } from './newParts'

// What a card and the approvals list say of each new part, from what the daemon's views give: a value as it was sent,
// an ID's or a cache key's shape in words, or what it is when no value is shown; what Approve all approves; and what
// may be done to each approval.

function part(over: Partial<PartView> = {}): PartView {
  return {
    index: 0,
    kind: 'value',
    place: '/reasoning/effort',
    holder: '',
    leaf: 'string',
    shown: 'ultra',
    example: null,
    length: 5,
    people: 1,
    requests: 1,
    alone: true,
    ...over,
  }
}

describe('any text here (notes/unknown-values-design.md §4a)', () => {
  it('is offered for a new field holding a text alone', () => {
    expect(offersAnyText(part({ kind: 'member', shown: 'ab12cd34' }))).toBe(true)
    expect(offersAnyText(part({ kind: 'member', shown: null, length: 41 }))).toBe(true)
    for (const kind of ['value', 'id', 'cache-key', 'model'] as const) expect(offersAnyText(part({ kind }))).toBe(false)
    for (const leaf of ['number', 'boolean', 'null', 'object', 'array'] as const) {
      expect(offersAnyText(part({ kind: 'member', leaf, shown: null }))).toBe(false)
    }
  })

  it('approves that part alone, for any text there', () => {
    expect(approvingAnyText(2)).toEqual({ action: 'approve', parts: [2], any_text: [2] })
  })
})

describe('what a part shows', () => {
  it('a value, a model and a field shown as they were sent', () => {
    expect(partShown(part())).toEqual({ kind: 'value', value: 'ultra' })
    expect(partShown(part({ kind: 'model', place: '/model', shown: 'gpt-6-codex' }))).toEqual({ kind: 'value', value: 'gpt-6-codex' })
    expect(partShown(part({ kind: 'member', place: '/metadata/team', shown: 'billing' }))).toEqual({ kind: 'value', value: 'billing' })
  })

  it("an ID's or a cache key's shape, read in words", () => {
    expect(partShown(part({ kind: 'id', shown: 'at_<uuid>' }))).toEqual({ kind: 'shape', shape: { prefix: 'at_', tail: 'uuid', count: null } })
    expect(partShown(part({ kind: 'cache-key', shown: 'ctc_<hex:32>' }))).toEqual({
      kind: 'shape',
      shape: { prefix: 'ctc_', tail: 'hex', count: 32 },
    })
    expect(partShown(part({ kind: 'id', shown: 'x-<alnum:24>' }))).toEqual({ kind: 'shape', shape: { prefix: 'x-', tail: 'alnum', count: 24 } })
    expect(partShown(part({ kind: 'cache-key', shown: '<uuid>' }))).toEqual({ kind: 'shape', shape: { prefix: null, tail: 'uuid', count: null } })
  })

  it('a shape it cannot read is shown as it came, never guessed at', () => {
    expect(parseShape('at_<base64:12>')).toBeNull()
    expect(parseShape('AT_<uuid>')).toBeNull()
    expect(partShown(part({ kind: 'id', shown: 'at_<base64:12>' }))).toEqual({ kind: 'value', value: 'at_<base64:12>' })
  })

  it('a text not shown, by its length; a number, as a number', () => {
    expect(partShown(part({ shown: null, length: 41 }))).toEqual({ kind: 'text', length: 41 })
    expect(partShown(part({ kind: 'member', leaf: 'number', shown: null, length: 3 }))).toEqual({ kind: 'number' })
  })

  it('no length (the history off, or not your value): the kind alone', () => {
    expect(partShown(part({ shown: null, length: null }))).toEqual({ kind: 'none' })
  })

  it('an empty object or array (Ruling R15): a new field, with no value', () => {
    for (const leaf of ['object', 'array'] as const) {
      expect(partShown(part({ kind: 'member', leaf, shown: null, length: 2 }))).toEqual({ kind: 'none' })
    }
  })

  it('a boolean or a null: the kind alone, never a length that reads as a text', () => {
    expect(partShown(part({ kind: 'member', leaf: 'boolean', shown: null, length: 5 }))).toEqual({ kind: 'none' })
    expect(partShown(part({ kind: 'member', leaf: 'null', shown: null, length: 4 }))).toEqual({ kind: 'none' })
  })
})

describe('Approve all', () => {
  it('names the parts the card shows, by their indices: a part it did not show is never approved unseen', () => {
    // Index 1 is not shown (a detector took it off, or only another person's requests carried it).
    expect(approveAllOf({ parts: [part({ index: 0 }), part({ index: 2, place: '/text/verbosity' })] })).toEqual({ action: 'approve', parts: [0, 2] })
    expect(approveAllOf({ parts: [part()] })).toEqual({ action: 'approve', parts: [0] })
  })
})

describe('what may be done to an approval', () => {
  const approved = (over: Partial<ApprovedView> = {}): ApprovedView => ({
    id: 'a0123456789',
    kind: 'value',
    place: '/reasoning/effort',
    holder: '',
    shown: 'ultra',
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    scope_kind: 'identity',
    issued_by: 'you',
    granted: '2026-10-01T10:00:00+00:00',
    ends: '2026-12-30T10:00:00+00:00',
    state: 'active',
    any_text: false,
    ...over,
  })

  it('yours, in use: revoked or renewed', () => {
    expect(approvedActions(approved())).toEqual({ revoke: true, renew: true, refuseForMe: false })
  })

  it('yours, ended: renewed, nothing left to revoke', () => {
    expect(approvedActions(approved({ state: 'ended' }))).toEqual({ revoke: false, renew: true, refuseForMe: false })
  })

  it('yours, needing approval again: revoked, never renewed (a new card approves it)', () => {
    expect(approvedActions(approved({ state: 'suspended' }))).toEqual({ revoke: true, renew: false, refuseForMe: false })
  })

  it('revoked or now known to Latet: nothing', () => {
    for (const state of ['revoked', 'declared'] as const) {
      expect(approvedActions(approved({ state }))).toEqual({ revoke: false, renew: false, refuseForMe: false })
    }
  })

  it('one your security team issued for you: revoked, renewed only by them', () => {
    expect(approvedActions(approved({ issued_by: 'security' }))).toEqual({ revoke: true, renew: false, refuseForMe: false })
  })

  it("the company's: refused for you alone, while it is in use", () => {
    const company = approved({ scope_kind: 'company', issued_by: 'security' })
    expect(approvedActions(company)).toEqual({ revoke: false, renew: false, refuseForMe: true })
    expect(approvedActions({ ...company, state: 'refused-for-you' })).toEqual({ revoke: false, renew: false, refuseForMe: false })
  })
})

describe('how often the cards are read', () => {
  it('at most every 30 seconds: each read runs every detector on what it shows', () => {
    expect(NEW_PARTS_POLL_MS).toBe(30_000)
  })
})
