import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, test } from 'vitest'
import type { Me } from '../../api/types'
import { WhoDecidesNote } from '../../components/WhoDecides'
import i18n from '../../i18n'
import { MeContext, type MeState } from '../../lib/me'
import { server } from '../../test/eop35-fixtures'
import { approvableWhole, approveShown, partsAnswer, renewAnswer, withValues } from '../lib/company-approvals'
import type { CompanyApproval, DeciderCard, DeciderPart } from '../types'
import { CompanyApprovedList, CompanyPartsCard } from './CompanyParts'
import { ApiError } from '../../api/client'

// Company approvals' New in requests (Latet Enterprise, notes/unknown-values-design.md §4 and §6): a company card of
// what requests carried that Latet does not know yet, as the security team's list shows it (kinds, places and counts,
// a new field without its place) and once its values are opened (each place in full and the value as it was sent),
// the requesters' rule on it, and the notice each person gets that their agents' new values go to the security team.

const VALUE = 'xhigh'
const FIELD = 'tone_hint'

function part(over: Partial<DeciderPart> = {}): DeciderPart {
  return {
    index: 0,
    kind: 'value',
    place: '/reasoning/effort',
    holder: '',
    leaf: 'string',
    people: 14,
    requests: 52,
    alone: false,
    may_approve: true,
    nobody: false,
    may_any_text: false,
    ...over,
  }
}

function card(over: Partial<DeciderCard> = {}): DeciderCard {
  return {
    id: 'c4b7d21e9a0',
    scope_kind: 'company',
    owner: null,
    owner_name: null,
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    waiting_for: 'security',
    opened: '2026-10-12T10:05:00+00:00',
    parts: [part(), part({ index: 1, kind: 'member', place: null, may_any_text: true })],
    others: 0,
    nobody: null,
    values: false,
    ...over,
  }
}

/** The same card with its values opened, as GET …/{card}/values gives it. */
const opened = (of: DeciderCard = card()): DeciderCard =>
  withValues(of, {
    ...of,
    values: true,
    parts: [
      { ...part(), shown: VALUE },
      { ...part({ index: 1, kind: 'member' }), place: `/text/${FIELD}`, shown: 'plain' },
    ],
  })

const render = (of: DeciderCard, over: { readOnly?: boolean; signIn?: boolean } = {}) =>
  renderToStaticMarkup(
    h(CompanyPartsCard, {
      card: of,
      busy: null,
      error: null,
      signIn: over.signIn ?? false,
      readOnly: over.readOnly ?? false,
      onOpen: () => {},
      onDecide: () => {},
    }),
  )

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
}

const say = (key: string, options?: Record<string, unknown>) => i18n.t(key, options).replace(/\s+/g, ' ')
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

afterEach(async () => {
  await i18n.changeLanguage('en')
})

describe('a company card without its values', () => {
  test('kinds, places and counts: a new field is a new field, with no place and no name', () => {
    const shown = text(render(card()))
    expect(shown).toContain('Requests carried 2 things Latet does not know yet')
    expect(shown).toContain('/reasoning/effort')
    expect(shown).toContain(say('newParts.kind.member'))
    expect(shown).toContain(say('ee.companyApprovals.parts.fieldHidden'))
    expect(shown).toContain('met by 14 people in 52 requests')
    expect(shown).toContain(say('ee.companyApprovals.parts.forEveryone'))
    expect(shown).not.toContain(VALUE)
    expect(shown).not.toContain(FIELD)
    expect(shown).not.toContain(say('ee.companyApprovals.parts.valuesShown'))
  })

  test('the security team can open its values, and decide by kinds alone', () => {
    const html = render(card())
    expect(buttons(html)).toEqual([
      say('newParts.card.approve'), // each part alone
      say('newParts.card.approve'),
      say('newParts.card.approveAnyText'), // the new field holds a text (§4a)
      say('ee.companyApprovals.parts.showValues'),
      say('newParts.card.refuse'),
      say('newParts.card.approveAll'),
    ])
    expect(text(html)).toContain(say('ee.companyApprovals.parts.valuesHelp'))
  })

  test('outside a company sign-in session, the way to it is said', () => {
    expect(text(render(card(), { signIn: true }))).toContain(say('ee.companyApprovals.parts.companySignIn'))
  })

  test("an API key's card shows no values to open, for its controllers decide it by kinds alone", () => {
    const key = card({ scope_kind: 'key', waiting_for: 'controllers', owner: 'u_billingcix', owner_name: 'Billing CI' })
    const html = render(key)
    expect(buttons(html)).not.toContain(say('ee.companyApprovals.parts.showValues'))
    expect(text(html)).toContain('For the API key Billing CI alone')
    expect(text(html)).not.toContain(say('ee.companyApprovals.parts.fieldHidden'))
  })

  test('once a trial ended, nothing is decided nor opened', () => {
    expect(buttons(render(card(), { readOnly: true }))).toEqual([])
  })

  test("a part only one person met is marked on the company's card, as on a person's own, and not on a key's", () => {
    const parts = [part(), part({ index: 1, alone: true })]
    const html = render(card({ parts }))
    expect(html.match(/data-alone/g)).toHaveLength(1)
    expect(text(html)).toContain(say('newParts.alone'))
    const key = card({ scope_kind: 'key', waiting_for: 'controllers', owner: 'u_billingcix', owner_name: 'Billing CI', parts })
    expect(render(key)).not.toContain('data-alone')
  })
})

describe('a company card with its values', () => {
  test('each place in full and the value as it was sent, and the opening said', () => {
    const shown = text(render(opened()))
    expect(shown).toContain(VALUE)
    expect(shown).toContain(`/text/${FIELD}`)
    expect(shown).toContain('plain')
    expect(shown).toContain(say('ee.companyApprovals.parts.valuesShown'))
    expect(shown).not.toContain(say('ee.companyApprovals.parts.fieldHidden'))
    expect(buttons(render(opened()))).not.toContain(say('ee.companyApprovals.parts.showValues'))
  })

  test('the list read again keeps the values opened, and a part it no longer shows leaves', () => {
    const later = card({ parts: [part({ people: 15, requests: 60 })] })
    const kept = withValues(later, opened())
    expect(kept.values).toBe(true)
    expect(kept.parts).toEqual([{ ...part({ people: 15, requests: 60 }), shown: VALUE }])
    expect(withValues(card({ id: 'c0000000000' }), opened())).toEqual(card({ id: 'c0000000000' }))
  })

  test('a part the opening no longer shows (a detector took it off) leaves the card, never shown without its value', () => {
    const only = withValues(card(), { ...card(), values: true, parts: [{ ...part(), shown: VALUE }] })
    expect(only.parts).toEqual([{ ...part(), shown: VALUE }])
    expect(text(render(only))).not.toContain(say('newParts.kind.member'))
  })
})

describe("the requesters' rule", () => {
  test('a part you met yourself is not yours to approve: no Approve, and the card can still be refused', () => {
    const mine = card({ parts: [part({ may_approve: false, people: 2 })] })
    const html = render(mine)
    expect(text(html)).toContain(say('ee.companyApprovals.parts.requesters'))
    expect(buttons(html)).toEqual([say('ee.companyApprovals.parts.showValues'), say('newParts.card.refuse')])
    expect(approvableWhole(mine)).toBe(false)
  })

  test('one part of several you met yourself: Approve all is not offered, the others are approved one by one', () => {
    const mixed = card({ parts: [part(), part({ index: 1, kind: 'member', place: null, may_approve: false, people: 2 })] })
    expect(approvableWhole(mixed)).toBe(false)
    const html = render(mixed)
    expect(buttons(html)).toEqual([say('newParts.card.approve'), say('ee.companyApprovals.parts.showValues'), say('newParts.card.refuse')])
    expect(text(html)).toContain(say('ee.companyApprovals.parts.requesters'))
  })

  test('a card nobody of the security team may approve says so', () => {
    const nobody = card({ nobody: 'nobody-may', parts: [part({ may_approve: false, nobody: true })] })
    const shown = text(render(nobody))
    expect(shown).toContain('No one in your security team may approve this: each met it themselves. An administrator can add someone to the role.')
    expect(shown).not.toContain(say('ee.companyApprovals.parts.requesters'))
  })

  test('any text is offered for a new field holding a text where the server says you may, under the same rule (§4a)', () => {
    const field = part({ index: 1, kind: 'member', place: null, may_any_text: true })
    expect(buttons(render(card({ parts: [field] })))).toContain(say('newParts.card.approveAnyText'))
    expect(text(render(card({ parts: [field] })))).toContain(say('newParts.card.anyTextHelp'))
    // Met by you alone: neither Approve nor Approve any text here.
    const mine = render(card({ parts: [{ ...field, may_approve: false, may_any_text: false, people: 1 }] }))
    expect(buttons(mine)).not.toContain(say('newParts.card.approveAnyText'))
    expect(mine).not.toContain('data-any-text-help')
    // Its value is not yours, but you met the field with another value (Ruling R50): Approve, and no any text.
    const fieldMet = render(card({ parts: [{ ...field, may_any_text: false }] }))
    expect(buttons(fieldMet)).toEqual([say('ee.companyApprovals.parts.showValues'), say('newParts.card.refuse'), say('newParts.card.approve')])
    expect(fieldMet).not.toContain('data-any-text-help')
    // A value, a field of another leaf, and a trial that ended offer none.
    for (const other of [part({ may_any_text: true }), part({ kind: 'member', place: null, leaf: 'number', may_any_text: true })]) {
      expect(buttons(render(card({ parts: [other] })))).not.toContain(say('newParts.card.approveAnyText'))
    }
    expect(buttons(render(card({ parts: [field] }), { readOnly: true }))).toEqual([])
    // A key's card, which its controllers decide, offers it too.
    const key = card({ scope_kind: 'key', owner: 'u_key', owner_name: 'Billing CI', waiting_for: 'controllers', parts: [field] })
    expect(buttons(render(key))).toContain(say('newParts.card.approveAnyText'))
  })

  test('Approve all names the parts the card shows', () => {
    expect(approveShown(card())).toEqual({ action: 'approve', parts: [0, 1] })
  })
})

describe('the answers, by their codes', () => {
  const answer = (code: string | null, status = 403) =>
    partsAnswer(new ApiError(status, 'x', [], code === null ? { error: 'x' } : { error: 'x', code }))

  test('each code of the routes of new parts has its words', () => {
    for (const [code, key] of [
      ['requesters', 'ee.companyApprovals.parts.answer.requesters'],
      ['not-routed', 'ee.companyApprovals.parts.answer.notRouted'],
      ['opening-unrecorded', 'ee.companyApprovals.parts.answer.openingUnrecorded'],
      ['not-yours', 'ee.companyApprovals.parts.answer.notYours'],
      ['stale', 'ee.companyApprovals.parts.answer.stale'],
      ['full', 'ee.companyApprovals.parts.answer.full'],
    ] as const) {
      expect(answer(code)?.key).toBe(key)
    }
    expect(answer(null, 404)?.key).toBe('ee.companyApprovals.parts.answer.stale') // no longer waits
    expect(answer(null, 500)).toBeNull()
  })

  test('in every language', async () => {
    for (const lang of ['it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(lang)
      for (const key of [
        'ee.companyApprovals.parts.answer.requesters',
        'ee.companyApprovals.parts.answer.notRouted',
        'ee.companyApprovals.parts.answer.openingUnrecorded',
        'ee.companyApprovals.parts.nobodyMay',
        'ee.companyApprovals.parts.showValues',
        'ee.companyApprovals.parts.approvedAnyText',
        'ee.companyApprovals.parts.renewHelp',
        'ee.companyApprovals.parts.answer.renewRequesters',
        'ee.companyApprovals.parts.answer.renewNotRouted',
        'ee.companyApprovals.parts.endsSoon',
        'approvals.whoDecides.newParts',
      ]) {
        expect(i18n.t(key)).not.toBe(i18n.getFixedT('en')(key))
      }
      for (const count of [1, 2]) {
        const key = 'ee.companyApprovals.parts.endingSoon'
        expect(i18n.t(key, { count })).not.toBe(i18n.getFixedT('en')(key, { count }))
        expect(i18n.t(key, { count })).toContain(String(count))
      }
    }
  })
})

describe("the security team's approvals", () => {
  const NOW = Date.parse('2026-12-08T12:00:00Z')
  const inDays = (days: number) => new Date(NOW + days * 86_400_000).toISOString()

  function approval(over: Partial<CompanyApproval> = {}): CompanyApproval {
    return {
      id: 'a2d8f0c47e1', scope_kind: 'company', owner: null, owner_name: null, kind: 'member', place: null, holder: '',
      leaf: 'string', destination: 'chatgpt', profile_label: 'ChatGPT Codex Responses API', issued_by: 'security',
      granted: '2026-10-03T10:00:00+00:00', ends: inDays(24), state: 'active', requesters: 23, refused_by: 1,
      any_text: true, renewable: true, ...over,
    }
  }

  const list = (items: CompanyApproval[], over: Partial<Parameters<typeof CompanyApprovedList>[0]> = {}) =>
    renderToStaticMarkup(
      h(CompanyApprovedList, {
        items, busy: null, readOnly: false, renewable: true, now: NOW, onRevoke: () => {}, onRenew: () => {}, ...over,
      }),
    )

  test('by kind and place, a new field without its name, revoked for everyone and renewed', () => {
    const html = list([approval()])
    const shown = text(html)
    expect(shown).toContain(say('newParts.kind.member'))
    expect(shown).toContain(say('ee.companyApprovals.parts.forEveryone'))
    expect(shown).toContain('Refused for themselves by 1 person')
    expect(shown).toContain(say('approvedParts.anyText')) // approved for any text there (§4a)
    expect(buttons(html)).toEqual([say('approvedParts.revoke'), say('approvedParts.renew')])
    expect(html).toContain(`aria-label="${say('approvedParts.renewOne', { id: 'a2d8f0c47e1' })}"`)
    expect(html).toContain(`title="${say('ee.companyApprovals.parts.renewHelp')}"`)
    expect(html).not.toContain('data-ending-soon') // 24 days left
  })

  test('renewed while in use alone; those that end within 7 days are told', () => {
    const html = list([
      approval({ id: 'a0000000001', ends: inDays(3) }),
      approval({ id: 'a0000000002', ends: inDays(6) }),
      approval({ id: 'a0000000003', ends: inDays(40) }),
      approval({ id: 'a0000000004', state: 'suspended', ends: inDays(2) }),
      approval({ id: 'a0000000005', state: 'ended', ends: inDays(-2) }),
      approval({ id: 'a0000000006', state: 'revoked', ends: inDays(-1) }),
    ])
    expect(text(html)).toContain(say('ee.companyApprovals.parts.endingSoon', { count: 2 }))
    // Each of them marked on its own row, as an exception that ends soon is.
    const marked = html
      .split('<tr')
      .filter((row) => row.includes('data-ends-soon'))
      .map((row) => /a\d{10}/.exec(row)?.[0])
    expect(marked).toEqual(['a0000000001', 'a0000000002'])
    expect(text(html).split(say('ee.companyApprovals.parts.endsSoon'))).toHaveLength(3) // said on those two rows
    const renewing = [...html.matchAll(/aria-label="Renew approval (a\d+)"/g)].map((found) => found[1])
    expect(renewing).toEqual(['a0000000001', 'a0000000002', 'a0000000003'])
    const revoking = [...html.matchAll(/aria-label="Revoke approval (a\d+)"/g)].map((found) => found[1])
    expect(revoking).toEqual(['a0000000001', 'a0000000002', 'a0000000003', 'a0000000004'])
  })

  test("nothing renewed, nor told, while the company's cards go to each person or once a trial ended", () => {
    const soon = [approval({ ends: inDays(3) })]
    expect(buttons(list(soon, { renewable: false }))).toEqual([say('approvedParts.revoke')])
    expect(list(soon, { renewable: false })).not.toContain('data-ending-soon')
    expect(buttons(list(soon, { readOnly: true }))).toEqual([])
    expect(list(soon, { readOnly: true })).not.toContain('data-ending-soon')
  })

  test('one that kept nothing of how it was decided is not renewed, nor told as ending soon', () => {
    // Made by 0.17.0 or earlier: its row can be revoked, never renewed; the one beside it can.
    const html = list([approval({ id: 'a0000000001', ends: inDays(3), renewable: false }), approval({ id: 'a0000000002', ends: inDays(4) })])
    const renewing = [...html.matchAll(/aria-label="Renew approval (a\d+)"/g)].map((found) => found[1])
    expect(renewing).toEqual(['a0000000002'])
    const revoking = [...html.matchAll(/aria-label="Revoke approval (a\d+)"/g)].map((found) => found[1])
    expect(revoking).toEqual(['a0000000001', 'a0000000002'])
    expect(text(html)).toContain(say('ee.companyApprovals.parts.endingSoon', { count: 1 }))
    const marked = html.split('<tr').filter((row) => row.includes('data-ends-soon')).map((row) => /a\d{10}/.exec(row)?.[0])
    expect(marked).toEqual(['a0000000002'])
  })

  test('a renewal under way says so on its row, and nothing else can be clicked', () => {
    const html = list([approval(), approval({ id: 'a0000000002' })], { busy: { id: 'a2d8f0c47e1', action: 'renew' } })
    const [revoke, renew, renewing] = [say('approvedParts.revoke'), say('approvedParts.renew'), say('approvedParts.renewing')]
    expect(buttons(html)).toEqual([revoke, renewing, revoke, renew])
    expect([...html.matchAll(/<button\b[^>]*disabled=""/g)]).toHaveLength(4)
  })

  test("a renewal's refusals, by their codes", () => {
    const answer = (code: string | null, status = 403) =>
      renewAnswer(new ApiError(status, 'x', [], code === null ? { error: 'x' } : { error: 'x', code }))
    expect(answer('requesters')?.key).toBe('ee.companyApprovals.parts.answer.renewRequesters')
    // Central approvals turned off meanwhile: nothing about the approval changed, but nobody renews one now.
    expect(answer('not-routed')).toEqual({ key: 'ee.companyApprovals.parts.answer.renewNotRouted', ended: true, tone: 'info' })
    // not-renewable: an older instance rewrote it without how it was decided since the list was read.
    for (const [code, status] of [['stale', 409], ['not-renewable', 409], [null, 404]] as const) {
      expect(answer(code, status)).toEqual({ key: 'approvedParts.stale', ended: true, tone: 'info' }) // read again
    }
    expect(answer('trial-ended')?.key).toBe('ee.companyApprovals.answer.trialEnded')
    expect(answer('unread', 503)?.key).toBe('ee.companyApprovals.parts.answer.unread')
    expect(answer(null, 500)).toBeNull()
  })
})

describe('the notice each person gets', () => {
  const note = (toSecurity: boolean) => {
    const me: Me = {
      ...server('person'),
      edition: {
        name: 'enterprise', license: null, features: ['approvals'], pages: [], roles: [], actions: [],
        approvals: { changes: 'security', live_review: 'self', deciders: ['Mark Ellis'], deciders_more: 0, text_deciders: [], text_deciders_more: 0 },
        new_parts_to_security: toSecurity,
      },
    }
    const state: MeState = { me, unreachable: false, reload: () => undefined, customTypes: new Set(), reloadConfig: () => undefined }
    return text(renderToStaticMarkup(h(MeContext.Provider, { value: state }, h(WhoDecidesNote, { show: 'both' }))))
  }

  test('their agents\' new values and field names go to the security team, who approve them for everyone', () => {
    expect(note(true)).toContain('New values and field names your agents send go to your security team, who approve them for everyone.')
    expect(note(false)).not.toContain('New values and field names')
  })
})
