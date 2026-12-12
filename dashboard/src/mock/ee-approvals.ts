// Company approvals in mock mode (Latet Enterprise): a change and a text waiting for the security team, and what was
// decided lately. The mock's own person, Daniel Okafor, holds the security role (mock/people.ts, withSecurity, behind
// ?mock-server&mock-sign-in&mock-security); Emily Carter and Paul Ferris ask. &mock-own-change adds a change of
// Daniel's own, waiting for Mark Ellis: he may withdraw it, never approve it. The answers are the server's, with their
// codes (ee/approvals_api.py): a text and every decision on one take the company's sign-in [D6], a decision on a change
// takes it while single sign-on is set up (decision (c): &mock-code-session refuses both), and once a trial ended
// (&mock-license=trial-ended) nothing is decided and no text is read; the lists and the history answer in every case.
// A text read says its version, which an approval names; &mock-masked-again masks the text again once it was first
// read (here leaving the address in clear), so that the page's read before approving finds it changed.
// ?mock-server&mock-sign-in without &mock-security is Emily Carter, an administrator: the page is hers too, as it is every
// admin's on a server (the API keys nobody else controls), with nothing waiting for her and her own requests decided
// lately.
// New in requests (0.16.0): two cards of new parts for the security team, by kinds, places and counts, whose values open
// one card at a time (403 company-sign-in from &mock-code-session; 403 trial-ended once a trial ended): the company's,
// a new reasoning effort and a new field Codex sent to ChatGPT, met by many; and a new model Claude Code sent, which
// Daniel met himself with only one other person, so the requesters' rule lets him refuse it and not approve it. The
// security team's approvals are listed with their states, each revoked for everyone; the administrator gets 403
// not-yours for all of it, as the server answers someone who is not of the security team and controls no key.

import { ApiError, type Method } from '../api/client'
import type { LiveItem } from '../api/types'
import type { Approver, Asker, CompanyApproval, CompanyChange, CompanyText, Decided, DeciderCard } from '../ee/types'
import { MOCK_DECIDERS } from './approvals'
import { CC_SESSION } from './fixtures'
import { SECURITY_MOCK, SIGN_IN_MOCK } from './people'
import { mockMask } from './playground'

const search = typeof window === 'undefined' ? '' : window.location.search
const CODE_SESSION = search.includes('mock-code-session') // the session `latet dashboard`'s code opened
const TRIAL_ENDED = search.includes('mock-license=trial-ended')
const OWN_CHANGE = search.includes('mock-own-change')
const MASKED_AGAIN = search.includes('mock-masked-again')
const ADMIN_MOCK = search.includes('mock-server') && SIGN_IN_MOCK && !SECURITY_MOCK // Emily Carter, an administrator

const DANIEL: Approver = { id: 'u_danielokfr', name: 'Daniel Okafor' }
const DANIEL_ASKS: Asker = { ...DANIEL, kind: 'person' }
const EMILY: Asker = { id: 'u_emilycartr', name: 'Emily Carter', kind: 'person' }
const PAUL: Asker = { id: 'u_paulferris', name: 'Paul Ferris', kind: 'person' }
const MARK: Approver = { id: 'u_markellisx', name: 'Mark Ellis' }
const BILLING: Asker = { id: 'u_billingcix', name: 'Billing CI', kind: 'key' }
const TEXT = 'Send the overdue notice for invoice 2026/118 to Laura Bennett, laura.bennett@whitfield.co.uk, before Friday.'

// The server's words (ee/approvals_api.py, ee/routes.py), which a refusal here repeats with its code.
const GONE = 'it no longer waits: someone else decided, or it was withdrawn'
const YOURS = 'you asked for it: someone else decides on it'
const TEXT_SIGN_IN = "sign in with your company account to open or decide on what someone else's agent sends"
const CHANGES_BY_SSO = 'sign in with your company account to change what applies to everyone'
const TRIAL = 'the Latet Enterprise trial ended on 2026-10-10: install a license, or remove the trial\'s file to go back to the Community Edition; protection is unchanged'
const CHANGED = 'it was masked again since you read it: nothing was decided; read it again, then decide'
const UNVERSIONED = 'an approval of a text names the version of it you read (`version`, as reading it gives it)'
// The deciders' routes of new parts (ee/new_parts_api.py).
const NOT_YOURS = 'only the people who decide on it see it and decide on it'
const REQUESTERS = 'you met this yourself: another person of your security team decides it, or two others meet it first'
const NO_CARD = 'no card waits for you with that id'
const NO_APPROVAL = 'no approved new part of the company has that id'
const NOT_IN_USE = 'only an approval in use is renewed: one that ended, was revoked or is suspended is not'
const ANY_TEXT = 'any_text: the indices of parts it approves, each once, each a new field whose value is a text'

const refused = (status: number, error: string, code: string) => new ApiError(status, error, [], { error, code })

function item(text: string): LiveItem {
  const result = mockMask(text, [], [])
  const at = [...text.slice(0, text.indexOf('Laura Bennett'))].length
  return {
    kind: 'user_text',
    path: '$.messages[22].content[0].text',
    tool: null,
    original: text,
    masked: result.masked,
    replacements: result.replacements,
    suggestions: [{ start: at, end: at + 'Laura Bennett'.length, category: 'person' }],
    failed: null,
  }
}

const now = Date.now() / 1000
let changes: CompanyChange[] = [
  {
    id: 'cc_mock1',
    identity: EMILY,
    group: 'Payments leads',
    route: 'security',
    created: now - 340,
    mine: false,
    source: 'dashboard',
    agent: null,
    loosened: ['values never to mask: 1 added', 'the Live Reviewer: turned off'],
    keys: ['allow_values', 'live_review'],
  },
  ...(OWN_CHANGE
    ? [
        {
          id: 'cc_mock2',
          identity: DANIEL_ASKS,
          group: 'Platform',
          route: 'security',
          created: now - 140,
          mine: true,
          source: 'command',
          agent: 'claude-code',
          loosened: ['profile: from max to balanced'],
          keys: ['profile'],
        } satisfies CompanyChange,
      ]
    : []),
]
let texts: CompanyText[] = [
  {
    id: 'cb_mock1',
    session: CC_SESSION,
    project: null,
    agent: 'claude-code',
    created: now - 75,
    expires: null,
    items: [item(TEXT)],
    decides: 'security',
    deciders: [...MOCK_DECIDERS],
    identity: PAUL,
    group: 'Platform',
    route: 'security',
    mine: false,
    version: '3b7e91c04d2a58f6',
  },
]
const maskedAgain = new Set<string>() // the texts &mock-masked-again masked again, once each
let history: Decided[] = [
  { id: 'cw_mock0', kind: 'change', route: 'security', identity: EMILY, created: now - 3000, decided: now - 2900, state: 'withdrawn', by: null, source: 'dashboard', loosened: ['terms: 1 value no longer masked'], keys: ['terms'] },
  { id: 'cb_mock0', kind: 'batch', route: 'security', identity: EMILY, created: now - 5300, decided: now - 5220, state: 'rejected', by: MARK, agent: 'codex', kinds: ['tool_result'], items: 1 },
  { id: 'ck_mock0', kind: 'change', route: 'security', identity: BILLING, created: now - 7400, decided: now - 7000, state: 'approved', by: MARK, source: 'command', loosened: ['profile: from max to balanced'], keys: ['profile'] },
]

const iso = (seconds: number) => new Date(seconds * 1000).toISOString()

/** A company card's values, as `GET …/{card}/values` gives them (the list never holds them), by its parts' indices. */
const VALUES: Record<string, Record<number, { place: string; shown: string | null }>> = {
  c4b7d21e9a0: { 0: { place: '/reasoning/effort', shown: 'xhigh' }, 1: { place: '/text/tone_hint', shown: 'plain' } },
  c9e05f3a6d2: { 0: { place: '/model', shown: 'claude-sonnet-5-2' } },
}
let partCards: DeciderCard[] = [
  {
    id: 'c4b7d21e9a0',
    scope_kind: 'company',
    owner: null,
    owner_name: null,
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    waiting_for: 'security',
    opened: iso(now - 1500),
    parts: [
      { index: 0, kind: 'value', place: '/reasoning/effort', holder: '', leaf: 'string', people: 14, requests: 52, alone: false, may_approve: true, nobody: false, may_any_text: false },
      // A new field: no place in the list, its name the client's.
      { index: 1, kind: 'member', place: null, holder: '', leaf: 'string', people: 14, requests: 52, alone: false, may_approve: true, nobody: false, may_any_text: true },
    ],
    others: 0,
    nobody: null,
    values: false,
  },
  {
    id: 'c9e05f3a6d2',
    scope_kind: 'company',
    owner: null,
    owner_name: null,
    destination: 'anthropic',
    profile_label: 'Anthropic Messages API',
    waiting_for: 'security',
    opened: iso(now - 420),
    parts: [{ index: 0, kind: 'model', place: '/model', holder: '', leaf: 'string', people: 2, requests: 3, alone: false, may_approve: false, nobody: false, may_any_text: false }],
    others: 0,
    nobody: null,
    values: false,
  },
]
let companyApproved: CompanyApproval[] = [
  {
    id: 'a2d8f0c47e1',
    scope_kind: 'company',
    owner: null,
    owner_name: null,
    kind: 'value',
    place: '/reasoning/summary',
    holder: '',
    leaf: 'string',
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    issued_by: 'security',
    granted: iso(now - 9 * 86400),
    ends: iso(now + 81 * 86400),
    state: 'active',
    requesters: 23,
    refused_by: 1,
    any_text: false,
    renewable: true,
  },
  {
    id: 'a61b3e9d0c5',
    scope_kind: 'identity',
    owner: EMILY.id,
    owner_name: EMILY.name,
    kind: 'member',
    place: null,
    holder: '',
    leaf: 'string',
    destination: 'relay',
    profile_label: 'Anthropic Messages API',
    issued_by: 'security',
    granted: iso(now - 85 * 86400),
    ends: iso(now + 5 * 86400), // ends within 7 days: the list says so, beside Renew
    state: 'active',
    requesters: 1,
    refused_by: 0,
    any_text: true, // approved with Approve any text here
    renewable: true,
  },
]

/** `/ee/approvals/new-parts…` for Daniel, of the security team: undefined for any other path. */
function routeNewParts(method: Method, p: string, body: unknown): unknown {
  if (method === 'GET' && p === '/ee/approvals/new-parts') return structuredClone({ cards: partCards })
  if (method === 'GET' && p === '/ee/approvals/new-parts/approved') return structuredClone({ approved: companyApproved, renewable: true })
  const renewing = p.match(/^[/]ee[/]approvals[/]new-parts[/]approved[/]([^/]+)[/]renew$/)
  if (method === 'POST' && renewing) {
    if (CODE_SESSION) throw refused(403, CHANGES_BY_SSO, 'company-sign-in')
    if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended')
    const found = companyApproved.find((one) => one.id === decodeURIComponent(renewing[1] ?? ''))
    if (!found) throw new ApiError(404, NO_APPROVAL, [], { error: NO_APPROVAL })
    if (found.state !== 'active') throw refused(409, NOT_IN_USE, 'stale')
    const renewed = { ...found, granted: iso(Date.now() / 1000), ends: iso(Date.now() / 1000 + 90 * 86400) }
    companyApproved = companyApproved.map((one) => (one.id === found.id ? renewed : one))
    return { ok: true, ends: renewed.ends }
  }
  const values = p.match(/^[/]ee[/]approvals[/]new-parts[/]([^/]+)[/]values$/)
  if (method === 'GET' && values) {
    if (CODE_SESSION) throw refused(403, TEXT_SIGN_IN, 'company-sign-in') // [D6], before anything is read
    if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended')
    const card = partCards.find((one) => one.id === decodeURIComponent(values[1] ?? ''))
    if (!card) throw new ApiError(404, NO_CARD, [], { error: NO_CARD })
    const shown = VALUES[card.id] ?? {}
    return structuredClone({ ...card, values: true, parts: card.parts.map((part) => ({ ...part, ...shown[part.index] })) })
  }
  const revoking = p.match(/^[/]ee[/]approvals[/]new-parts[/]approved[/]([^/]+)$/)
  if (method === 'DELETE' && revoking) {
    if (CODE_SESSION) throw refused(403, CHANGES_BY_SSO, 'company-sign-in')
    if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended')
    companyApproved = companyApproved.map((one) => (one.id === revoking[1] ? { ...one, state: 'revoked' } : one))
    return { ok: true }
  }
  const deciding = p.match(/^[/]ee[/]approvals[/]new-parts[/]([^/]+)$/)
  if (method !== 'POST' || !deciding) return undefined
  const { action, parts, any_text } = (body ?? {}) as { action?: string; parts?: number[]; any_text?: number[] }
  if (action !== 'approve' && action !== 'refuse') throw new ApiError(400, 'action is approve or refuse')
  const wide = new Set(any_text ?? [])
  if (CODE_SESSION) throw refused(403, CHANGES_BY_SSO, 'company-sign-in') // decision (c): single sign-on is set up
  if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended')
  const card = partCards.find((one) => one.id === decodeURIComponent(deciding[1] ?? ''))
  if (!card) throw new ApiError(404, NO_CARD, [], { error: NO_CARD })
  const chosen = card.parts.filter((part) => !parts || parts.includes(part.index))
  const fits = (index: number) => chosen.some((part) => part.index === index && part.kind === 'member' && part.leaf === 'string')
  if (wide.size > 0 && (action !== 'approve' || ![...wide].every(fits))) throw refused(400, ANY_TEXT, 'any-text')
  if (chosen.some((part) => wide.has(part.index) && !part.may_any_text)) throw refused(403, REQUESTERS, 'requesters')
  if (action === 'approve' && chosen.some((part) => !part.may_approve)) throw refused(403, REQUESTERS, 'requesters')
  partCards = partCards.filter((one) => one !== card)
  if (action === 'refuse') return { ok: true, state: 'refused', approvals: [] }
  const granted = Date.now() / 1000
  const made: CompanyApproval[] = chosen.map((part) => ({
    id: `a${card.id.slice(1, 9)}${part.index}0`,
    scope_kind: card.scope_kind,
    owner: card.owner,
    owner_name: card.owner_name,
    kind: part.kind,
    place: part.kind === 'member' ? null : part.place,
    holder: part.holder,
    leaf: part.leaf,
    destination: card.destination,
    profile_label: card.profile_label,
    issued_by: 'security',
    granted: iso(granted),
    ends: iso(granted + 90 * 86400),
    state: 'active',
    requesters: part.people,
    refused_by: 0,
    any_text: wide.has(part.index),
    renewable: true, // a decision keeps how it was decided
  }))
  companyApproved = [...made, ...companyApproved]
  return { ok: true, state: chosen.length === card.parts.length ? 'approved' : 'partly', approvals: made.map((one) => one.id) }
}

/** What waits for Daniel to decide: his own requests left out. */
const waiting = () => changes.filter((c) => !c.mine).length + texts.filter((b) => !b.mine).length

/** `/ee/approvals…` for the administrator (?mock-server&mock-sign-in): no key that nobody else controls has a change
 * waiting, so nothing waits for her; what was decided lately holds her own requests. */
function routeForAdmin(method: Method, p: string, body: unknown): unknown {
  if (p.startsWith('/ee/approvals/new-parts')) throw refused(403, NOT_YOURS, 'not-yours') // no key, not security
  if (method === 'GET' && p === '/ee/approvals') return { changes: [], batches: [], more: 0 }
  if (method === 'GET' && p === '/ee/approvals/count') return { waiting: 0 }
  if (method === 'GET' && p === '/ee/approvals/history') return { items: structuredClone(history.filter((row) => row.identity.id === EMILY.id)) }
  if (method === 'GET' && /^\/ee\/approvals\/batches\/[^/]+$/.test(p)) throw refused(409, GONE, 'gone')
  if (method !== 'POST' || !/^\/ee\/approvals\/(changes|batches)\/[^/]+$/.test(p)) return undefined
  const { action } = (body ?? {}) as { action?: string }
  if (action !== 'approve' && action !== 'reject') throw new ApiError(400, 'action is approve or reject')
  throw refused(409, GONE, 'gone')
}

/** `/ee/approvals…` in mock mode for the security role (?mock-server&mock-sign-in&mock-security), and for the
 * administrator (routeForAdmin); undefined for any other path, and on the mock's computer (R31). */
export function routeCompanyApprovals(method: Method, path: string, body: unknown): unknown {
  if (!path.startsWith('/ee/approvals')) return undefined
  const p = new URL(path, 'http://mock').pathname
  if (ADMIN_MOCK) return routeForAdmin(method, p, body)
  if (!SECURITY_MOCK) return undefined
  if (p.startsWith('/ee/approvals/new-parts')) return routeNewParts(method, p, body)
  if (method === 'GET' && p === '/ee/approvals') {
    const rows = texts.map(({ id, agent, items, identity, group, route, created, mine }) => ({
      id, agent, kinds: ['user_text'], items: items.length, identity, group, route, created, mine,
    }))
    return structuredClone({ changes, batches: rows, more: 0 })
  }
  if (method === 'GET' && p === '/ee/approvals/count') return { waiting: waiting() }
  if (method === 'GET' && p === '/ee/approvals/history') return { items: structuredClone(history) }
  const opened = p.match(/^\/ee\/approvals\/batches\/([^/]+)$/)
  if (method === 'GET' && opened) {
    if (CODE_SESSION) throw refused(403, TEXT_SIGN_IN, 'company-sign-in') // [D6], before anything is read
    if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended') // read to decide on it (R61)
    const text = texts.find((b) => b.id === decodeURIComponent(opened[1] ?? ''))
    if (!text) throw refused(409, GONE, 'gone')
    const read = structuredClone(text)
    if (MASKED_AGAIN && !maskedAgain.has(text.id)) {
      // Its previews made anew after this first read, as a space does when the person's rules change: nothing masked.
      maskedAgain.add(text.id)
      text.items = text.items.map((shown) => ({ ...shown, masked: shown.original, replacements: [] }))
      text.version = '9c04a1e7b25f3d68'
    }
    return read
  }
  const match = p.match(/^\/ee\/approvals\/(changes|batches)\/([^/]+)$/)
  if (method !== 'POST' || !match) return undefined
  const { action } = (body ?? {}) as { action?: string }
  if (action !== 'approve' && action !== 'reject') throw new ApiError(400, 'action is approve or reject')
  // A decision on a text is reading it [D6]; on a change, it applies to everyone (decision (c): single sign-on is set up).
  if (CODE_SESSION) throw match[1] === 'batches' ? refused(403, TEXT_SIGN_IN, 'company-sign-in') : refused(403, CHANGES_BY_SSO, 'company-sign-in')
  if (TRIAL_ENDED) throw refused(403, TRIAL, 'trial-ended')
  const id = decodeURIComponent(match[2] ?? '')
  const decided = Date.now() / 1000
  if (match[1] === 'changes') {
    const change = changes.find((c) => c.id === id)
    if (!change) throw refused(409, GONE, 'gone')
    if (change.mine && action === 'approve') throw refused(403, YOURS, 'yours')
    changes = changes.filter((c) => c !== change)
    const { identity, route, created, source, loosened, keys } = change
    // Whoever asked withdraws it: nobody decided (`by` null).
    const [state, by] = change.mine ? (['withdrawn', null] as const) : action === 'approve' ? (['approved', DANIEL] as const) : (['rejected', DANIEL] as const)
    history = [{ id, kind: 'change', route, identity, created, decided, state, by, source, loosened, keys }, ...history]
    return { ok: true, state: action === 'approve' ? 'approved' : 'rejected' }
  }
  const text = texts.find((b) => b.id === id)
  if (!text) throw refused(409, GONE, 'gone')
  if (text.mine && action === 'approve') throw refused(403, YOURS, 'yours')
  if (action === 'approve') {
    // Approved only as it was read (the review of Task 10, I1): its version named, and still its version.
    const { version } = body as { version?: unknown }
    if (typeof version !== 'string' || !version) throw new ApiError(400, UNVERSIONED, [], { error: UNVERSIONED })
    if (version !== text.version) throw refused(409, CHANGED, 'changed')
  }
  texts = texts.filter((b) => b !== text)
  const { identity, route, created, agent, items } = text
  const [state, by] = text.mine ? (['withdrawn', null] as const) : action === 'approve' ? (['approved', DANIEL] as const) : (['rejected', DANIEL] as const)
  history = [{ id, kind: 'batch', route, identity, created, decided, state, by, agent, kinds: ['user_text'], items: items.length }, ...history]
  return { ok: true, state: action === 'approve' ? 'approved' : 'rejected' }
}
