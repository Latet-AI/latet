import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, test } from 'vitest'
import type { ApprovedView } from '../api/types'
import i18n from '../i18n'
import { ApprovedPartsList } from './ApprovedParts'

// The approved new values, on Protected agents (notes/unknown-values-design.md §4, §6): each one's kind, place and
// destination, its value only where your own requests met it, who approved it, its state now, and what you can do to
// it: revoke yours, renew one you approved, refuse your company's for yourself. Mock data.

function approved(over: Partial<ApprovedView> = {}): ApprovedView {
  return {
    id: 'a0123456789',
    kind: 'value',
    place: '/reasoning/effort',
    holder: '',
    shown: 'minimal-fast',
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    scope_kind: 'identity',
    issued_by: 'you',
    granted: '2026-10-01T10:00:00+00:00',
    ends: '2026-12-30T10:00:00+00:00',
    state: 'active',
    any_text: false,
    ...over,
  }
}

const render = (items: ApprovedView[]) =>
  renderToStaticMarkup(
    h(MemoryRouter, null, h(ApprovedPartsList, { items, busy: null, onRevoke: () => {}, onRenew: () => {}, onRefuse: () => {} })),
  )

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
}

const say = (key: string, options?: Record<string, unknown>) => i18n.t(key, options).replace(/\s+/g, ' ')
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const day = (iso: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium' }).format(new Date(iso))

afterEach(async () => {
  await i18n.changeLanguage('en')
})

describe('the list', () => {
  test('what each lets through, where, and its value where your requests met it', () => {
    const shown = text(render([approved(), approved({ id: 'a1', kind: 'model', place: '/model', shown: null })]))
    expect(shown).toContain('minimal-fast')
    expect(shown).toContain('/reasoning/effort')
    expect(shown).toContain('chatgpt')
    expect(shown).toContain('ChatGPT Codex Responses API')
    expect(shown).toContain(say('newParts.kind.model'))
    expect(shown).toContain(say('approvedParts.issuedBy.you'))
  })

  const ENDS = day('2026-12-30T10:00:00+00:00')
  test.each([
    ['active', `In use until ${ENDS}`],
    ['suspended', 'Needs approval again (profile revised)'],
    ['declared', 'Now known to Latet'],
    ['revoked', 'Revoked'],
    ['ended', `Ended on ${ENDS}`],
    ['refused-for-you', 'Refused for you'],
  ] as const)('shows its state: %s', (state, words) => {
    const over: Partial<ApprovedView> = state === 'refused-for-you' ? { scope_kind: 'company', issued_by: 'security' } : {}
    const html = render([approved({ state, ...over })])
    expect(text(html)).toContain(words)
    expect(html).toContain(`data-state="${state}"`)
  })

  test('the buttons each state takes', () => {
    expect(buttons(render([approved()]))).toEqual(['Revoke', 'Renew'])
    expect(buttons(render([approved({ state: 'ended' })]))).toEqual(['Renew'])
    expect(buttons(render([approved({ state: 'suspended' })]))).toEqual(['Revoke'])
    expect(buttons(render([approved({ state: 'revoked' })]))).toEqual([])
    expect(buttons(render([approved({ state: 'declared' })]))).toEqual([])
    const company = approved({ scope_kind: 'company', issued_by: 'security', shown: null })
    expect(buttons(render([company]))).toEqual(['Refuse for me'])
    expect(text(render([company]))).toContain(say('approvedParts.issuedBy.security'))
    expect(text(render([company]))).toContain(say('approvedParts.scope.company'))
  })

  test('an approval of any text says so, with no value (notes/unknown-values-design.md §4a)', () => {
    const wide = render([approved({ kind: 'member', place: '/x_flag', shown: null, any_text: true })])
    expect(text(wide)).toContain(say('approvedParts.anyText'))
    expect(wide).toContain('data-any-text')
    expect(text(wide)).toContain('/x_flag')
    expect(render([approved()])).not.toContain('data-any-text')
  })

  test('with nothing approved: says so', () => {
    expect(text(render([]))).toContain(say('approvedParts.empty'))
  })

  test("an ID's shape in words", () => {
    expect(text(render([approved({ kind: 'id', shown: 'at_<uuid>' })]))).toContain('at_ followed by a UUID')
  })

  test('a value is text on the page, never in a tooltip or an accessibility name', () => {
    const html = render([approved(), approved({ id: 'a1', scope_kind: 'company', issued_by: 'security' })])
    for (const attribute of html.matchAll(/(?:title|aria-label|aria-description)="([^"]*)"/g)) {
      expect(attribute[1]).not.toContain('minimal-fast')
    }
  })

  test('in every language', async () => {
    for (const lang of ['it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(lang)
      expect(text(render([approved()]))).toContain(say('approvedParts.state.active', { date: day('2026-12-30T10:00:00+00:00') }))
      for (const key of [
        'approvedParts.title',
        'approvedParts.state.suspended',
        'approvedParts.state.declared',
        'approvedParts.state.revoked',
        'approvedParts.state.ended',
        'approvedParts.state.refused-for-you',
        'approvedParts.revoke',
        'approvedParts.renew',
        'approvedParts.refuseForMe',
      ]) {
        expect(i18n.t(key)).not.toBe(i18n.getFixedT('en')(key))
      }
    }
  })
})
