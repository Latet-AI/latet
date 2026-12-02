// The mock's new parts (0.16.0): what requests carried that Latet does not know yet, as `GET /new-parts` lists the
// cards that wait and the refused parts that last, and `GET /approved-parts` the approvals with each state once. On a
// computer, every card waits for you. A server's space keeps none in this version, so ?mock-server lists none; nor do
// ?mock-approvals-empty and ?mock-tutorial. Synthetic, in English.

import { ApiError } from '../api/client'
import type { ApprovedView, CardView, RefusedView } from '../api/types'
import { NOW } from './fixtures'

const DAY = 86400
const SEARCH = typeof window === 'undefined' ? '' : window.location.search
const NONE = ['mock-server', 'mock-approvals-empty', 'mock-tutorial'].some((flag) => SEARCH.includes(flag))

const CODEX = 'ChatGPT Codex Responses API'
const MESSAGES = 'Anthropic Messages API'

/** An ISO time `seconds` from the mock's now. */
const at = (seconds: number) => new Date((NOW + seconds) * 1000).toISOString()

let cards: CardView[] = NONE
  ? []
  : [
      {
        id: 'c3f1a9e2b70',
        label: 'Your agent',
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        waiting_for: 'you',
        parts: [
          {
            index: 0,
            kind: 'value',
            place: '/reasoning/effort',
            holder: '',
            leaf: 'string',
            shown: 'ultra',
            example: null,
            length: 5,
            people: 1,
            requests: 3,
            alone: true,
          },
          {
            index: 1,
            kind: 'id',
            place: '/client_metadata/trace_id',
            holder: '',
            leaf: 'string',
            shown: 'trc_<alnum:24>',
            example: 'trc_8Fq2…',
            length: 28,
            people: 1,
            requests: 3,
            alone: true,
          },
          {
            index: 2,
            kind: 'member',
            place: '/client_metadata/build_note',
            holder: '',
            leaf: 'string',
            shown: null,
            example: null,
            length: 41,
            people: 1,
            requests: 3,
            alone: true,
          },
        ],
        others: 0,
        opened: at(-4 * 60),
      },
      {
        id: 'c08d4b6a1e2',
        label: 'Your agent',
        destination: 'anthropic',
        profile_label: MESSAGES,
        scope_kind: 'identity',
        waiting_for: 'you',
        parts: [
          {
            index: 0,
            kind: 'model',
            place: '/model',
            holder: '',
            leaf: 'string',
            shown: 'claude-opus-5-9',
            example: null,
            length: 15,
            people: 1,
            requests: 1,
            alone: true,
          },
          {
            index: 1,
            kind: 'member',
            place: '/metadata/retry_count',
            holder: '',
            leaf: 'number',
            shown: null,
            example: null,
            length: 1,
            people: 1,
            requests: 1,
            alone: true,
          },
        ],
        others: 0,
        opened: at(-40),
      },
    ]

let refused: RefusedView[] = NONE
  ? []
  : [
      {
        id: 'r5b0e2d9c41',
        kind: 'value',
        place: '/reasoning/summary',
        holder: '',
        shown: 'verbose-debug',
        destination: 'chatgpt',
        profile_label: CODEX,
        refused: at(-3 * DAY),
        until: at(27 * DAY),
        asked_again: false,
        refused_by: 'you', // on a computer, always
      },
    ]

let approved: ApprovedView[] = NONE
  ? []
  : [
      {
        id: 'a7c2e91f0b3',
        kind: 'model',
        place: '/model',
        holder: '',
        shown: 'gpt-6-codex-mini',
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-5 * DAY),
        ends: at(85 * DAY),
        state: 'active',
        any_text: false,
      },
      {
        id: 'a1d9f40c6e8',
        kind: 'value',
        place: '/text/verbosity',
        holder: '',
        shown: 'terse',
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-21 * DAY),
        ends: at(69 * DAY),
        state: 'active',
        any_text: false,
      },
      {
        // Approved with Approve any text here: it keeps no value.
        id: 'a5e0c3b8d61',
        kind: 'member',
        place: '/client_metadata/session_tag',
        holder: '',
        shown: null,
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-12 * DAY),
        ends: at(78 * DAY),
        state: 'active',
        any_text: true,
      },
      {
        id: 'a4b8e3d2f19',
        kind: 'member',
        place: '/metadata/team',
        holder: '',
        shown: 'billing',
        destination: 'anthropic',
        profile_label: MESSAGES,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-30 * DAY),
        ends: at(60 * DAY),
        state: 'suspended',
        any_text: false,
      },
      {
        id: 'a90f1c7b2d4',
        kind: 'cache-key',
        place: '/prompt_cache_key',
        holder: '',
        shown: 'pcx_<hex:32>',
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-40 * DAY),
        ends: at(50 * DAY),
        state: 'declared',
        any_text: false,
      },
      {
        id: 'a3e6d0b5c72',
        kind: 'id',
        place: '/client_metadata/trace_id',
        holder: '',
        shown: 'span_<hex:16>',
        destination: 'chatgpt',
        profile_label: CODEX,
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-50 * DAY),
        ends: at(40 * DAY),
        state: 'revoked',
        any_text: false,
      },
      {
        id: 'a2f7b9e4d06',
        kind: 'value',
        place: '/reasoning/effort',
        holder: '',
        shown: 'max',
        destination: 'openai',
        profile_label: 'OpenAI Responses API',
        scope_kind: 'identity',
        issued_by: 'you',
        granted: at(-94 * DAY),
        ends: at(-4 * DAY),
        state: 'ended',
        any_text: false,
      },
    ]

export function routeNewParts(method: string, path: string, body: unknown): unknown {
  if (method === 'GET' && path === '/new-parts') return { cards, refused }
  if (method === 'GET' && path === '/new-parts/count') return { waiting: cards.filter((card) => card.waiting_for === 'you').length }
  const card = path.match(/^\/new-parts\/([^/]+)$/)
  if (method === 'POST' && card) {
    const id = decodeURIComponent(card[1] ?? '')
    const found = cards.find((one) => one.id === id)
    if (!found) throw new ApiError(409, 'this card no longer waits', [], { error: 'this card no longer waits', code: 'stale' })
    const { action, parts, any_text } = (body ?? {}) as { action?: string; parts?: number[]; any_text?: number[] }
    if (action !== 'approve' && action !== 'refuse') throw new ApiError(400, 'action is approve or refuse')
    const chosen = parts ? found.parts.filter((part) => parts.includes(part.index)) : found.parts
    // Any text: a new field holding a text, among the parts approved, as the daemon reads it (400 `any-text`).
    const wide = new Set(any_text ?? [])
    const fits = (index: number) => chosen.some((part) => part.index === index && part.kind === 'member' && part.leaf === 'string')
    if (wide.size > 0 && (action !== 'approve' || ![...wide].every(fits))) {
      throw new ApiError(400, 'any_text: the indices of parts it approves', [], { error: 'any_text', code: 'any-text' })
    }
    cards = cards.filter((one) => one.id !== id)
    if (action === 'refuse') {
      for (const part of chosen) {
        refused = [
          ...refused,
          {
            id: `r${id.slice(1, 9)}${part.index}0`,
            kind: part.kind,
            place: part.place,
            holder: part.holder,
            shown: part.shown,
            destination: found.destination,
            profile_label: found.profile_label,
            refused: at(0),
            until: at(30 * DAY),
            asked_again: false,
            refused_by: 'you',
          },
        ]
      }
      return { ok: true, state: 'refused' }
    }
    for (const part of chosen) {
      approved = [
        {
          id: `a${id.slice(1, 9)}${part.index}0`,
          kind: part.kind,
          place: part.place,
          holder: part.holder,
          shown: wide.has(part.index) ? null : part.shown, // any text keeps no value
          destination: found.destination,
          profile_label: found.profile_label,
          scope_kind: 'identity',
          issued_by: 'you',
          granted: at(0),
          ends: at(90 * DAY),
          state: 'active',
          any_text: wide.has(part.index),
        },
        ...approved,
      ]
    }
    return { ok: true, state: chosen.length === found.parts.length ? 'approved' : 'partly' }
  }
  const asking = path.match(/^\/refused-parts\/([^/]+)\/ask-again$/)
  if (method === 'POST' && asking) {
    const id = decodeURIComponent(asking[1] ?? '')
    const record = refused.find((one) => one.id === id)
    if (!record) throw new ApiError(404, 'no refused part has that id')
    if (record.asked_again) throw new ApiError(409, 'it was asked about again already', [], { code: 'already-asked' })
    refused = refused.map((one) => (one.id === id ? { ...one, asked_again: true } : one))
    return { ok: true }
  }
  if (method === 'GET' && path === '/approved-parts') return { approved }
  const one = path.match(/^\/approved-parts\/([^/]+)(\/renew)?$/)
  if (one) {
    const id = decodeURIComponent(one[1] ?? '')
    const row = approved.find((item) => item.id === id)
    if (!row) throw new ApiError(404, 'no approved new part has that id')
    if (method === 'DELETE' && !one[2]) {
      approved = approved.map((item) =>
        item.id !== id ? item : { ...item, state: item.scope_kind === 'company' ? 'refused-for-you' : 'revoked' },
      )
      return { ok: true }
    }
    if (method === 'POST' && one[2]) {
      if (row.state === 'revoked' || row.state === 'declared') throw new ApiError(409, 'it cannot be renewed', [], { code: 'stale' })
      const ends = at(90 * DAY)
      approved = approved.map((item) => (item.id === id ? { ...item, ends, state: item.state === 'ended' ? 'active' : item.state } : item))
      return { ok: true, ends }
    }
  }
  return undefined
}
