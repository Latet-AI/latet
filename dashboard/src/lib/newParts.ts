// What a request carried that Latet does not know yet (0.16.0, notes/unknown-values-design.md §3 to §7), as the
// dashboard says it: each part's kind, what a card shows of it (a value as it was sent, an ID's or a cache key's shape
// in words, or what it is when nothing is shown), the cards read again at most every 30 seconds, how many wait for
// you (the menu's badge), and what may be done to an approval.

import { useEffect, useRef } from 'react'
import { api } from '../api/client'
import type { ApprovedView, CardView, PartKind, PartView, RefusedView } from '../api/types'
import { tk } from '../i18n'
import { useAsync, type AsyncState } from './useAsync'

/**
 * How often the cards are read again while the page that shows them is open and its tab visible: each read runs every
 * detector on every value and name it shows (`GET /new-parts`), so never more often than this. They are also read as
 * the page opens, as their tab is opened, and after each decision.
 */
export const NEW_PARTS_POLL_MS = 30_000

/** How often the page looks whether it is time to read them again (it reads nothing by itself). */
const LOOK_MS = 5_000

/** The agent's label when Latet knows no name for it (gateway/profile_ids.py: YOUR_AGENT), said in your language. */
export const YOUR_AGENT = 'Your agent'
/** A request profile no built-in profile names (gateway/profile_ids.py: UNNAMED_PROFILE), said in your language. */
export const UNNAMED_PROFILE = 'a request profile'

export const PART_KIND_LABEL: Record<PartKind, string> = {
  member: tk('newParts.kind.member'),
  value: tk('newParts.kind.value'),
  id: tk('newParts.kind.id'),
  'cache-key': tk('newParts.kind.cache-key'),
  model: tk('newParts.kind.model'),
}

type Translate = (key: string, options?: Record<string, unknown>) => string

/** The agent a card names: Latet's "Your agent" in your language; a name a launch gave, as it is. */
export function agentWords(t: Translate, label: string): string {
  return label === YOUR_AGENT ? t('newParts.card.yourAgent') : label
}

/** A request profile as Latet names it (its provider's API, in the provider's words), or "a request profile". */
export function profileWords(t: Translate, label: string): string {
  return label === UNNAMED_PROFILE ? t('newParts.unnamedProfile') : label
}

/** An ID's or a cache key's shape (gateway/new_parts.py: id_shape): its prefix with its separator, then a UUID, hex
 * digits or letters and digits, counted; or the tail alone (a cache key's). */
export interface Shape {
  prefix: string | null
  tail: 'uuid' | 'hex' | 'alnum'
  count: number | null
}

const SHAPE = /^([a-z]{1,16}[_-])?<(uuid|hex:([0-9]{1,3})|alnum:([0-9]{1,3}))>$/

/** The shape `shown` names, or null for anything else (then shown as it came, never guessed at). */
export function parseShape(shown: string): Shape | null {
  const found = SHAPE.exec(shown)
  if (!found) return null
  const prefix = found[1] ?? null
  if (found[2] === 'uuid') return { prefix, tail: 'uuid', count: null }
  return found[3] !== undefined ? { prefix, tail: 'hex', count: Number(found[3]) } : { prefix, tail: 'alnum', count: Number(found[4]) }
}

/** A shape in words: "at_ followed by a UUID", the prefix in code. */
export function shapeWords(t: Translate, shape: Shape): string {
  const count = shape.count
  if (shape.prefix === null) {
    if (shape.tail === 'uuid') return t('newParts.shape.bareUuid')
    return shape.tail === 'hex' ? t('newParts.shape.bareHex', { count }) : t('newParts.shape.bareAlnum', { count })
  }
  const prefix = `\`${shape.prefix}\``
  if (shape.tail === 'uuid') return t('newParts.shape.uuid', { prefix })
  return shape.tail === 'hex' ? t('newParts.shape.hex', { prefix, count }) : t('newParts.shape.alnum', { prefix, count })
}

/** What a part shows: its value, model or field's value as it was sent; an ID's or a cache key's shape; a text not
 * shown, by its length (yours); a number, as a number; or nothing but its kind (the history off, an empty object or
 * array, a boolean, a null, a length not kept). */
export type PartShown =
  | { kind: 'value'; value: string }
  | { kind: 'shape'; shape: Shape }
  | { kind: 'text'; length: number }
  | { kind: 'number' }
  | { kind: 'none' }

export function partShown(part: Pick<PartView, 'kind' | 'leaf' | 'shown' | 'length'>): PartShown {
  if (part.shown !== null) {
    const shape = part.kind === 'id' || part.kind === 'cache-key' ? parseShape(part.shown) : null
    return shape ? { kind: 'shape', shape } : { kind: 'value', value: part.shown }
  }
  if (part.leaf === 'number') return { kind: 'number' }
  if (part.leaf === 'string' && part.length !== null) return { kind: 'text', length: part.length }
  return { kind: 'none' }
}

/** What a card's decision is, yours or your company's: the card whole, or the parts of those indices alone; of the
 * parts approved, those approved for any text at their place (`any_text`). */
export interface CardDecision {
  action: 'approve' | 'refuse'
  parts?: number[]
  any_text?: number[]
}

/** The card refused whole. */
export const REFUSE_ALL: CardDecision = { action: 'refuse' }

/** One part approved alone: the card ends, its other parts wait again at their next request. */
export function approvingPart(index: number): CardDecision {
  return { action: 'approve', parts: [index] }
}

/** Approve all: the parts the card shows, by their indices, so that a part it did not show (one a detector took off,
 * another person's) is never approved unseen; the daemon approves those alone. */
export function approveAllOf(card: Pick<CardView, 'parts'>): { action: 'approve'; parts: number[] } {
  return { action: 'approve', parts: card.parts.map((part) => part.index) }
}

/** Whether a part may be approved for any text at its place (notes/unknown-values-design.md §4a): a new field whose
 * value is a text, never a new value of a known field, an ID, a cache key or a model, which are approved by their value
 * alone. Read from its kind and leaf, which every list gives, the values shown or not. */
export function offersAnyText(part: Pick<PartView, 'kind' | 'leaf'>): boolean {
  return part.kind === 'member' && part.leaf === 'string'
}

/** One part approved for any text at its place: the card ends, its other parts wait again at their next request. */
export function approvingAnyText(index: number): { action: 'approve'; parts: number[]; any_text: number[] } {
  return { action: 'approve', parts: [index], any_text: [index] }
}

/** What you may do to an approval: revoke yours while it could let something through, renew one you approved (in use,
 * or ended), refuse your company's for yourself while it is in use. Never one revoked or now known to Latet. */
export function approvedActions(view: Pick<ApprovedView, 'scope_kind' | 'issued_by' | 'state'>): {
  revoke: boolean
  renew: boolean
  refuseForMe: boolean
} {
  if (view.scope_kind === 'company') return { revoke: false, renew: false, refuseForMe: view.state === 'active' }
  return {
    revoke: view.state === 'active' || view.state === 'suspended',
    renew: view.issued_by === 'you' && (view.state === 'active' || view.state === 'ended'),
    refuseForMe: false,
  }
}

/** What the security team may do to one of its approvals (Company approvals): revoke it for everyone while it could
 * let something through, renew it for 90 days while it is in use, it can be renewed at all (`view.renewable`: one made
 * by 0.17.0 or earlier cannot) and the company's cards go to the security team (`renewable`, as its list says: central
 * approvals). Never one that ended, was revoked or is now known to Latet. */
export function companyApprovalActions(
  view: Pick<ApprovedView, 'state'> & { renewable: boolean },
  renewable: boolean,
): { revoke: boolean; renew: boolean } {
  return {
    revoke: view.state === 'active' || view.state === 'suspended',
    renew: renewable && view.renewable && view.state === 'active',
  }
}

/** How long before an approval in use ends the security team's list says so, as exceptions do. */
const ENDING_SOON_MS = 7 * 86_400_000

/** The approvals in use that end within 7 days of `now` (milliseconds since the epoch): told before they end. */
export function endingSoon<T extends Pick<ApprovedView, 'state' | 'ends'>>(items: readonly T[], now: number): T[] {
  return items.filter((item) => item.state === 'active' && Date.parse(item.ends) - now <= ENDING_SOON_MS)
}

export interface NewPartsState {
  cards: CardView[]
  refused: RefusedView[]
  /** A read answered: what `cards` and `refused` say is known (not before, nor after a first read that failed). */
  loaded: boolean
  /** The first read answered (or failed): the tab can be chosen. */
  settled: boolean
  error: unknown
  /** Read them again now: as their tab opens, after a decision. */
  reload: () => void
  /** The list shown is older than a read under way. */
  stale: boolean
  /** Takes a card out at once, once decided (the read that follows says the rest). */
  drop: (card: string) => void
  /** Marks a refused part asked about again at once. */
  asked: (record: string) => void
}

/** `load`, read when `active` begins, again with `reload`, and at most every NEW_PARTS_POLL_MS while the page's tab is
 * visible (a hidden tab reads nothing until it shows again). Company approvals reads its cards of new parts so too. */
export function usePolled<T>(active: boolean, key: string, load: (signal: AbortSignal) => Promise<T>): AsyncState<T> {
  const lastRead = useRef(0)
  const data = useAsync(active ? key : null, (signal) => {
    lastRead.current = Date.now()
    return load(signal)
  })
  const { reload } = data
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return
      if (Date.now() - lastRead.current >= NEW_PARTS_POLL_MS) reload()
    }, LOOK_MS)
    return () => clearInterval(timer)
  }, [active, reload])
  return data
}

/**
 * How many cards wait for your own decision, the menu's badge (`GET /new-parts/count`, which runs no detector): read as
 * the app opens, at most every NEW_PARTS_POLL_MS while its tab is visible, and with `reload` after a decision; 0 until
 * it is known, and when it cannot be read.
 */
export function useCardsWaiting(active: boolean): { count: number; reload: () => void } {
  const data = usePolled(active, 'new-parts-count', (signal) => api.newPartsCount(signal))
  return { count: data.data?.waiting ?? 0, reload: data.reload }
}

/**
 * The cards and the refused parts, read as the page opens (`active`), again with `reload`, and at most every
 * NEW_PARTS_POLL_MS while the page's tab is visible (a hidden tab reads nothing until it shows again).
 */
export function useNewParts(active: boolean): NewPartsState {
  const data = usePolled(active, 'new-parts', (signal) => api.newParts(signal))
  const { reload, mutate } = data
  return {
    cards: data.data?.cards ?? [],
    refused: data.data?.refused ?? [],
    loaded: data.data !== undefined,
    settled: !active || data.data !== undefined || data.error !== undefined,
    error: data.error,
    reload,
    stale: data.stale,
    drop: (card) => mutate((listed) => listed && { ...listed, cards: listed.cards.filter((one) => one.id !== card) }),
    asked: (record) =>
      mutate((listed) => listed && { ...listed, refused: listed.refused.map((one) => (one.id === record ? { ...one, asked_again: true } : one)) }),
  }
}
