// The places of an answer where a fake may be left (plan 2's Task 11): Latet put back every value it could, and its
// guard found places where the model may have written a fake in another form, left as written. A warning, never proof:
// each may be an ordinary word or number too.

import type { ExchangeSummary } from '../api/types'
import { tk } from '../i18n'

/** Why a place may hold a fake (the guard's `Reason`), and `other` for a reason the dashboard does not know. */
export const LEFTOVER_REASONS = ['ambiguous', 'name-part', 'digits', 'number', 'accents', 'translated', 'not-checked', 'other'] as const
export type LeftoverReason = (typeof LEFTOVER_REASONS)[number]

const KNOWN = new Set<string>(LEFTOVER_REASONS)

/** A reason as the history or the detail wrote it, read as one the dashboard knows. */
export function leftoverReason(code: string): LeftoverReason {
  return KNOWN.has(code) ? (code as LeftoverReason) : 'other'
}

export const LEFTOVER_LABEL: Record<LeftoverReason, string> = {
  ambiguous: tk('leftovers.reasons.ambiguous.label'),
  'name-part': tk('leftovers.reasons.name-part.label'),
  digits: tk('leftovers.reasons.digits.label'),
  number: tk('leftovers.reasons.number.label'),
  accents: tk('leftovers.reasons.accents.label'),
  translated: tk('leftovers.reasons.translated.label'),
  'not-checked': tk('leftovers.reasons.not-checked.label'),
  other: tk('leftovers.reasons.other.label'),
}

export const LEFTOVER_HELP: Record<LeftoverReason, string> = {
  ambiguous: tk('leftovers.reasons.ambiguous.help'),
  'name-part': tk('leftovers.reasons.name-part.help'),
  digits: tk('leftovers.reasons.digits.help'),
  number: tk('leftovers.reasons.number.help'),
  accents: tk('leftovers.reasons.accents.help'),
  translated: tk('leftovers.reasons.translated.help'),
  'not-checked': tk('leftovers.reasons.not-checked.help'),
  other: tk('leftovers.reasons.other.help'),
}

export interface LeftoverCount {
  reason: LeftoverReason
  count: number
}

export interface Leftovers {
  /** The places by reason, in the order of the reasons, `not-checked` apart. */
  byReason: LeftoverCount[]
  /** How many places in all, the parts not checked apart. */
  places: number
  /** The parts of the answer that could not be checked: a fake may be left in any of them, with no place to mark. */
  notChecked: number
  /** The places counted that the answer shown does not mark: where they are was not kept (a history that keeps no
   * texts, a tool's arguments that arrive in pieces or whole only). Counted all the same: never an answer said clean. */
  unmarked: number
}

/** What an exchange's summary counts of the places of its answer, `marked` of them marked in the answer shown. */
export function leftoversOf(summary: Pick<ExchangeSummary, 'leftovers'>, marked: number): Leftovers {
  return leftoverCounts(summary.leftovers, marked)
}

/** The counts of the places by reason (`leftovers` of a summary), `marked` of them marked in the answer shown. */
export function leftoverCounts(leftovers: Record<string, number> | undefined, marked: number): Leftovers {
  const counts = new Map<LeftoverReason, number>()
  for (const [code, count] of Object.entries(leftovers ?? {})) {
    if (!Number.isInteger(count) || count <= 0) continue
    const reason = leftoverReason(code)
    counts.set(reason, (counts.get(reason) ?? 0) + count)
  }
  const byReason = LEFTOVER_REASONS.filter((reason) => reason !== 'not-checked' && counts.has(reason)).map((reason) => ({
    reason,
    count: counts.get(reason) ?? 0,
  }))
  const places = byReason.reduce((sum, entry) => sum + entry.count, 0)
  return { byReason, places, notChecked: counts.get('not-checked') ?? 0, unmarked: Math.max(0, places - marked) }
}

/** Where the history keeps a tool's input the Claude Code plugin restored with a place in it: no request, never sent nor
 * stopped (`gateway/outcome.py`'s `TOOL_INPUT_PATH`). */
export const TOOL_INPUT_PATH = '/plugin/tool-input'

/** A tool's input the Claude Code plugin restored, kept because a fake may be left in it: not an exchange of its own. */
export function isToolInput(summary: Pick<ExchangeSummary, 'path'>): boolean {
  return summary.path === TOOL_INPUT_PATH
}
