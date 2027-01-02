// How the Approvals page shows what waits for you: the texts, what requests carried that Latet does not know yet, and
// the change to your settings in three tabs, which tab it opens on, in a narrow window which text of the queue shows,
// and when a text just shown can be decided.

import { useEffect, useRef } from 'react'

/** The tabs of Approvals: the texts waiting, the cards of what requests carried that Latet does not know yet (New in
 * requests), and the change to your settings waiting. */
export type ApprovalsTab = 'texts' | 'new' | 'settings'

export const APPROVALS_TABS: readonly ApprovalsTab[] = ['texts', 'new', 'settings']

/** The tab a link names (`/approvals#settings`), or null for none. */
export function approvalsTabNamed(hash: string): ApprovalsTab | null {
  const id = hash.startsWith('#') ? hash.slice(1) : null
  return APPROVALS_TABS.find((tab) => tab === id) ?? null
}

/**
 * The tab Approvals opens on, chosen once as it loads: Texts, unless no text waits; then New in requests when a card
 * waits (its agent's request waits on it), else Settings when a change to your settings does. What arrives later only
 * changes the counts: the tab under you never moves.
 */
export function initialApprovalsTab(batches: readonly unknown[], changes: readonly unknown[], cards: readonly unknown[] = []): ApprovalsTab {
  if (batches.length > 0) return 'texts'
  if (cards.length > 0) return 'new'
  return changes.length > 0 ? 'settings' : 'texts'
}

/** In a narrow window, one text at a time: which it is of how many wait, and the texts before and after it. */
export function queuePosition<B>(batches: readonly B[], shown: B): { number: number; count: number; previous: B | null; next: B | null } {
  const index = batches.indexOf(shown)
  return { number: index + 1, count: batches.length, previous: batches[index - 1] ?? null, next: batches[index + 1] ?? null }
}

/**
 * How long a text shows before it can be decided: Approve and Don't send stay where they are as the next text shows, so
 * the second click of a double click, or of a double tap, would otherwise decide the next text unseen.
 */
export const DECIDE_AFTER_MS = 400

/** A text that came into view, and when (ms, by the page's monotonic clock). */
export interface Shown {
  id: string
  at: number
}

/** Whether the text `id` can be decided at `now` (ms): it is the one shown (`shown`, since `shown.at`), for DECIDE_AFTER_MS. */
export function mayDecide(shown: Shown | null, id: string, now: number): boolean {
  return shown !== null && shown.id === id && now - shown.at >= DECIDE_AFTER_MS
}

/** The text `id` comes into view now. */
export function shownNow(id: string): Shown {
  return { id, at: performance.now() }
}

/** Whether the text `id` can be decided now (`mayDecide`, by the page's clock). */
export function mayDecideNow(shown: Shown | null, id: string): boolean {
  return mayDecide(shown, id, performance.now())
}

/**
 * For a list whose items move up as one of them is decided (cards, changes, the texts of a queue): whether a decision
 * can be taken now, that is once the list has shown DECIDE_AFTER_MS as it is. `order` names what shows (the items'
 * ids, in order, and anything else whose change moves a button under the pointer): each change starts the wait again.
 * The rule is `mayDecide`'s, with the order as the id shown: a click on a list drawn anew, before its effect marked it
 * shown, is refused too.
 */
export function useDecideGuard(order: string): () => boolean {
  const shown = useRef<Shown | null>(null)
  useEffect(() => {
    shown.current = shownNow(order)
  }, [order])
  return () => mayDecideNow(shown.current, order)
}
