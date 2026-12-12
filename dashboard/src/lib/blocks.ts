// Why a request was stopped, in the terms the exchange page explains it: what happened, what it
// meant for you, and what you can do.

import type { ExchangeDetail, ExchangeSummary, Leak, ReviewDetail, Slot } from '../api/types'
import { isBlocked, parseFlags } from './flags'
import { LEFTOVER_REASONS, leftoverReason, type LeftoverReason } from './leftovers'

export type BlockKind =
  | 'review' // Claude Code's auto mode reviewer would have received identity details or a secret
  | 'history' // a conversation that held values in clear before Latet masked it
  | 'plugin' // the Claude Code plugin's final check found a value in clear
  | 'uninspected' // an image or document the max profile does not send
  | 'imagesSetting' // an image or document that images: block does not send
  | 'imagesMask' // an image Latet could not read and mask, which images: mask does not send
  | 'live' // the Live Reviewer: you stopped it, or it waited too long
  | 'localReviewer' // the local reviewer could not read it, or stopped it
  | 'leak' // a value in clear, through the gateway
  | 'toolInput' // a value in clear in a tool's parameter schema or input examples, which nothing masks in Claude Code
  | 'outbound' // a tool that runs outside this computer would have got a stand-in
  | 'newParts' // it carried something Latet does not know yet: waiting for approval, refused, or no card opened
  | 'held' // the rule hold stopped the answer at a tool call where a fake may be left: the request went, masked
  | 'other' // Latet could not handle it (an unreadable body, masking failed)

/** How a wait in the Live Reviewer ended; `changed`: approved by your company's security team, then withheld as it
 * left, since masked then it was not what they approved (Latet Enterprise). */
export type LiveEnd = 'rejected' | 'expired' | 'abandoned' | 'changed'

/** What became of a request that carried something Latet does not know yet (0.16.0): it waits on its card for
 * approval, one of its parts was refused and the refusal lasts, or no card could be opened for it. */
export type PartsEnd = 'waiting' | 'refused' | 'limit'

/** Who decides such a request's card on a server, when it is not you (Latet Enterprise's security team, the server's
 * administration, the people who control an API key), as the words its agent was told say it. */
export type PartsDecider = 'security' | 'administration' | 'controllers'

/** Why no card could be opened for such a request, as the words its agent was told say it, each lifted by something
 * else: one request held more new things than a card takes (`request`: a smaller request), its requester's requests
 * opened as many new cards as an hour takes (`hour`: the hour passing, deciding nothing), or too many wait already
 * (`full`: some decided). */
export type PartsLimit = 'request' | 'hour' | 'full'

// The safe codes of each (gateway/outcome.py: PARTS_WAITING, gateway/forward.py: PART_REFUSED, PARTS_LIMIT).
const PARTS_CODES: Readonly<Record<string, PartsEnd>> = {
  'body-new-parts-waiting': 'waiting',
  'body-new-part-refused': 'refused',
  'body-new-parts-limit': 'limit',
}

export interface BlockExplanation {
  kind: BlockKind
  /** Auto mode review: the identity details it carried, each once, in order. */
  details: ReviewDetail[]
  /** Auto mode review: the types of the other values it carried (secrets, personal data), never let through. */
  others: string[]
  /** What was not sent because Latet cannot inspect it (image, document...). */
  uninspected: string[]
  /** The Live Reviewer: how the wait ended. */
  live: LiveEnd | null
  /** The Live Reviewer: the wait was for your company's security team (Latet Enterprise), as the reason says. */
  team: boolean
  /** Something Latet does not know yet: what became of it, by the refusal's code. */
  parts: PartsEnd | null
  /** And who decides it when it is not you, as its agent's words say (null: you, or the words are not kept). */
  partsBy: PartsDecider | null
  /** No card opened: why, as its agent's words say (null: the words are not kept). */
  partsLimit: PartsLimit | null
  /** The reason the agent was given, as Latet wrote it. */
  given: string | null
  /** The values that stopped the request are marked in its blocks: the page can point at them. */
  marked: boolean
  /** The rule hold: the reasons of the places in the answer it stopped, in the reasons' order (`leftovers`). */
  held: LeftoverReason[]
}

// The code of an exchange the rule hold stopped at a tool call (gateway/forward.py, bridge/api.py: HELD_CODE).
export const HELD_CODE = 'leftover-held'

/** Whether the rule hold stopped this exchange because Latet could not read its answer, or a tool call of it, whole
 * to check it: its only places are `not-checked`, so no fake was seen in it (the same block code). */
export function heldUnread(why: Pick<BlockExplanation, 'kind' | 'held'>): boolean {
  return why.kind === 'held' && why.held.length > 0 && why.held.every((reason) => reason === 'not-checked')
}

/** Whether the rule hold stopped this exchange: an answer at a tool call, or a tool's input the plugin denied. The
 * request went, masked: nothing about it was stopped. By its code, which the summary keeps whatever the history. */
export function isHeld(summary: Pick<ExchangeSummary, 'block_reason'>): boolean {
  return summary.block_reason === HELD_CODE
}

const DETAIL_ORDER: ReviewDetail[] = ['user_name', 'paths', 'host_name', 'git_author']

// How the daemon's reasons name the company's security team (gateway/approvals.py: REJECTED_BY_SECURITY,
// EXPIRED_FOR_SECURITY).
const TEAM = "your company's security team"
// A text the team approved, withheld as it left (gateway/approvals.py: APPROVED_CHANGED): theirs to decide, always.
const CHANGED = "masked otherwise than your company's decider approved it"

// How the daemon's refusal says every value that stopped it is in what a tool takes (gateway/mediate.py:
// TOOL_INPUT_WORDS).
const TOOL_INPUT = 'which Latet checks but cannot mask in this request'

// How the words of a request whose new parts wait or were refused name who decides them on a server
// (gateway/forward.py: waiting_words, refused_part_words, parts_limit_words).
const PARTS_DECIDERS: readonly [string, PartsDecider][] = [
  ['Your security team', 'security'],
  ['for your security team', 'security'],
  ["The server's administration", 'administration'],
  ["for the server's administration", 'administration'],
  ['The people who control this API key', 'controllers'],
  ['for the people who control this API key', 'controllers'],
]

/** Who decides a request's new parts, as the words its agent was told name them; null for you (or no words kept). */
export function partsDecider(reason: string | null): PartsDecider | null {
  if (!reason) return null
  return PARTS_DECIDERS.find(([words]) => reason.includes(words))?.[1] ?? null
}

// How the words of a request no card could be opened for say why (gateway/forward.py: parts_limit_words).
const PARTS_LIMITS: readonly [string, PartsLimit][] = [
  ['One request can hold at most', 'request'],
  ['held for review in the last hour', 'hour'],
  ['Too many new things are waiting', 'full'],
]

/** Why no card could be opened for a request, as the words its agent was told say it; null when no words are kept. */
export function partsLimit(reason: string | null): PartsLimit | null {
  if (!reason) return null
  return PARTS_LIMITS.find(([words]) => reason.includes(words))?.[1] ?? null
}

function liveEnd(reason: string): LiveEnd | null {
  if (reason.includes(CHANGED)) return 'changed'
  if (reason.includes('did not approve it in the Live Reviewer')) return 'rejected'
  if (reason.includes('live_review.timeout_s')) return 'expired'
  if (reason.includes('the agent stopped waiting')) return 'abandoned'
  return null
}

/**
 * Latet's words for why it stopped a request, or null: never a summary's category code (`refused`, `too-large`),
 * which has no space. The summary says why by its code; the words are in the full history's private view.
 */
export function inWords(reason: string | null | undefined): string | null {
  return reason && /\s/.test(reason) ? reason : null
}

/** The words the agent was given, from the full history's private view (or a record that kept them in its summary). */
export function givenReason(detail: ExchangeDetail): string | null {
  return inWords(detail.sensitive?.block_reason) ?? inWords(detail.block_reason) ?? inWords(detail.summary.block_reason)
}

/** The reasons of the places counted in an exchange's answer (`leftovers`), each once, in the reasons' order. */
function heldReasons(summary: Pick<ExchangeSummary, 'leftovers'>): LeftoverReason[] {
  const found = new Set(Object.keys(summary.leftovers ?? {}).map(leftoverReason))
  return LEFTOVER_REASONS.filter((reason) => found.has(reason))
}

/** Why the request of this exchange was stopped; null when it was not. */
export function explainBlock(detail: ExchangeDetail): BlockExplanation | null {
  const { summary, leaks } = detail
  if (!isBlocked(summary.flags)) return null
  const given = givenReason(detail)
  const reason = given ?? ''
  const uninspected = parseFlags(summary.flags)
    .filter((f) => f.key === 'uninspected')
    .map((f) => f.detail ?? f.raw)
  const found = new Set(leaks.flatMap((leak) => (leak.detail ? [leak.detail] : [])))
  const shown = new Set(detail.request.slots.map((slot) => slot.block))
  const base = {
    details: DETAIL_ORDER.filter((d) => found.has(d)),
    others: [...new Set(leaks.filter((leak) => !leak.detail).map((leak) => leak.type))],
    uninspected,
    live: null,
    team: false,
    partsBy: null,
    partsLimit: null,
    given,
    marked: stoppedValues(leaks).some((value) => shown.has(value.block)),
    held: heldReasons(summary),
  }
  const plugin = summary.transport === 'plugin'
  // By its code, never its words: the summary keeps the code, and the agent's words say nothing the page needs.
  const parts = (summary.block_reason && PARTS_CODES[summary.block_reason]) || null
  let kind: BlockKind
  if (isHeld(summary)) kind = 'held'
  else if (outboundTools(summary.flags).length > 0) kind = 'outbound'
  else if (parts) kind = 'newParts'
  else if (leaks.length === 0 && uninspected.length > 0)
    kind = reason.includes('images: block') ? 'imagesSetting' : reason.includes('images: mask') ? 'imagesMask' : 'uninspected'
  else if (summary.flags.includes('auto-mode-review')) kind = 'review'
  else if (liveEnd(reason)) kind = 'live'
  else if (reason.includes('the local reviewer')) kind = 'localReviewer'
  else if (reason.includes(TOOL_INPUT)) kind = 'toolInput'
  else if (plugin && summary.flags.includes('history')) kind = 'history'
  else if (plugin) kind = 'plugin'
  else if (leaks.length > 0) kind = 'leak'
  else kind = 'other'
  const live = kind === 'live' ? liveEnd(reason) : null
  const partsBy = kind === 'newParts' ? partsDecider(given) : null
  const limit = kind === 'newParts' && parts === 'limit' ? partsLimit(given) : null
  return {
    ...base,
    kind,
    live,
    team: kind === 'live' && (reason.includes(TEAM) || live === 'changed'),
    parts: kind === 'newParts' ? parts : null,
    partsBy,
    partsLimit: limit,
  }
}

/**
 * Whether a stopped text waited for your company's security team (Latet Enterprise): as its reason says, or, for one the
 * agent gave up on (whose reason names nobody), when your texts go to the team now (`routedNow`).
 */
export function waitedForTeam(why: Pick<BlockExplanation, 'live' | 'team'>, routedNow: boolean): boolean {
  return why.team || (why.live === 'abandoned' && routedNow)
}

/** A value that stopped the request, with its place in the block it is in (code points, on both sides). */
export type StoppedValue = Leak & Required<Pick<Leak, 'block' | 'masked_start' | 'masked_end' | 'start' | 'end'>>

/**
 * The values to mark in the request of a stopped exchange: those that stopped it (new, and not let
 * through) and that the daemon placed in a block. Not an identity detail of auto mode's reviewer, which
 * has its choices of its own, nor a value that was only flagged because it left before. A block sent
 * twice reports its value twice: it is told once.
 */
export function stoppedValues(leaks: readonly Leak[]): StoppedValue[] {
  const seen = new Set<string>()
  const out: StoppedValue[] = []
  for (const leak of leaks) {
    const { block, masked_start, masked_end, start, end } = leak
    if (!leak.new || leak.allowed || leak.detail) continue
    if (block === undefined || masked_start === undefined || masked_end === undefined || start === undefined || end === undefined) continue
    const key = `${block}:${masked_start}:${masked_end}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ ...leak, block, masked_start, masked_end, start, end })
  }
  return out
}

/** The tools outside this computer that got (or would have got) stand-ins, from the flags. */
export function outboundTools(flags: readonly string[]): string[] {
  return parseFlags(flags)
    .filter((f) => f.key === 'outbound')
    .map((f) => f.detail ?? f.raw)
}

export interface OutboundValue {
  /** The real value, as this computer knows it. */
  value: string
  /** The stand-in the tool got instead. */
  sent: string
  type: string
}

/** The real values behind the stand-ins a tool outside this computer got, each once. */
export function outboundValues(slots: readonly Slot[]): OutboundValue[] {
  const out = new Map<string, OutboundValue>()
  for (const slot of slots) {
    if (slot.kind !== 'outbound_tool' || slot.original === null) continue
    const original = [...slot.original]
    const masked = [...slot.masked]
    for (const r of slot.replacements) {
      if (!r.known) continue
      const value = original.slice(r.start, r.end).join('')
      if (value && !out.has(value)) out.set(value, { value, sent: masked.slice(r.masked_start, r.masked_end).join(''), type: r.type })
    }
  }
  return [...out.values()]
}

/** The element id of the block at `index` of a request, which a page can scroll to or point at. */
export const blockDomId = (index: number) => `block-${index}`
/** The element ids of the response's text and of its tool call at `index`. */
export const RESPONSE_TEXT_ID = 'response-text'
export const responseToolId = (index: number) => `response-tool-${index}`
