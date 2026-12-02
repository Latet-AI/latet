import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, test } from 'vitest'
import type { CardView, PartView, RefusedView } from '../api/types'
import i18n from '../i18n'
import type { NewPartsState } from '../lib/newParts'
import { NewPartsCard, NewPartsList, NewPartsPanel } from './NewPartsCard'

// A card on Approvals' "New in requests" (notes/unknown-values-design.md §3, §7): what a request carried that Latet
// does not know yet, part by part (its kind, its place, what was sent or what it is when that is not shown, how many
// people and requests met it), and the decision, which only the person it waits for makes. Mock data.

const VALUE = 'ultra-secret-mode'

function part(over: Partial<PartView> = {}): PartView {
  return {
    index: 0,
    kind: 'value',
    place: '/reasoning/effort',
    holder: '',
    leaf: 'string',
    shown: VALUE,
    example: null,
    length: VALUE.length,
    people: 1,
    requests: 3,
    alone: true,
    ...over,
  }
}

function card(over: Partial<CardView> = {}): CardView {
  return {
    id: 'c0123456789',
    label: 'Your agent',
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    scope_kind: 'identity',
    waiting_for: 'you',
    parts: [part()],
    others: 0,
    opened: '2026-10-12T10:20:00+00:00',
    ...over,
  }
}

const render = (of: CardView) =>
  renderToStaticMarkup(h(MemoryRouter, null, h(NewPartsCard, { card: of, busy: null, error: null, onDecide: () => {} })))

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
}

const say = (key: string, options?: Record<string, unknown>) => i18n.t(key, options).replace(/\s+/g, ' ')
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

afterEach(async () => {
  await i18n.changeLanguage('en')
})

describe('a card', () => {
  test('its title: what your agent sent, counted', () => {
    expect(text(render(card()))).toContain('Your agent sent 1 thing Latet does not know yet')
    const three = card({ parts: [part(), part({ index: 1, place: '/text/verbosity' }), part({ index: 2, place: '/model', kind: 'model' })] })
    expect(text(render(three))).toContain('Your agent sent 3 things Latet does not know yet')
    // An agent a launch named keeps its name, never translated.
    expect(text(render(card({ label: 'Codex' })))).toContain('Codex sent 1 thing Latet does not know yet')
  })

  test('shows its shown value, the text of an unshown value, and a number by its kind', () => {
    const shown = text(
      render(
        card({
          parts: [
            part(),
            part({ index: 1, place: '/text/format/name', shown: null, length: 41 }),
            part({ index: 2, kind: 'member', place: '/metadata/retries', leaf: 'number', shown: null, length: 1 }),
          ],
        }),
      ),
    )
    expect(shown).toContain(VALUE)
    expect(shown).toContain('/reasoning/effort')
    expect(shown).toContain('a text of 41 characters, checked, nothing found')
    expect(shown).toContain('a number, checked')
    expect(shown).toContain(say('newParts.kind.value'))
    expect(shown).toContain(say('newParts.kind.member'))
  })

  test('an ID by its shape, in words, with the example your own requests sent', () => {
    const shown = text(render(card({ parts: [part({ kind: 'id', place: '/metadata/trace_id', shown: 'at_<uuid>', example: 'at_0193…' })] })))
    expect(shown).toContain('at_ followed by a UUID')
    expect(shown).toContain('at_0193…')
    expect(text(render(card({ parts: [part({ kind: 'cache-key', shown: 'pcx_<hex:32>' })] })))).toContain('pcx_ followed by 32 hexadecimal digits')
    expect(text(render(card({ parts: [part({ kind: 'id', shown: 'x-<alnum:24>' })] })))).toContain('x- followed by 24 letters and digits')
  })

  test('a field that is an empty object or array: a new field, and no value or length', () => {
    const shown = text(render(card({ parts: [part({ kind: 'member', place: '/metadata/tags', leaf: 'object', shown: null, length: 2 })] })))
    expect(shown).toContain(say('newParts.kind.member'))
    expect(shown).not.toContain('characters')
    expect(shown).not.toContain(say('newParts.shown.number'))
  })

  test('with the history off: its kind and place alone', () => {
    const shown = text(render(card({ parts: [part({ shown: null, length: null })] })))
    expect(shown).toContain(say('newParts.kind.value'))
    expect(shown).toContain('/reasoning/effort')
    expect(shown).not.toContain('characters')
    expect(shown).not.toContain(VALUE)
  })

  test('how many people and requests met each part', () => {
    expect(text(render(card()))).toContain('met by 1 person in 3 requests')
    const shared = card({ scope_kind: 'company', parts: [part({ people: 4, requests: 9, alone: false })] })
    expect(text(render(shared))).toContain('met by 4 people in 9 requests')
  })

  test('on a card many people share, the mark on a part only one person met', () => {
    const shared = card({
      scope_kind: 'company',
      parts: [part({ people: 4, requests: 9, alone: false }), part({ index: 1, place: '/text/verbosity', shown: 'loud', alone: true })],
    })
    const html = render(shared)
    expect(html.match(/data-alone/g)).toHaveLength(1)
    expect(text(html)).toContain('Only one person met this')
    // Your own card: every part is yours alone, which no mark needs to say.
    expect(render(card())).not.toContain('data-alone')
  })

  test('its destination and request profile in Latet’s words', () => {
    const shown = text(render(card()))
    expect(shown).toContain('chatgpt')
    expect(shown).toContain('ChatGPT Codex Responses API')
    expect(text(render(card({ profile_label: 'a request profile' })))).toContain(say('newParts.unnamedProfile'))
  })

  test('the decision: Refuse and Approve for a card of one part; Approve all, and Approve for each part, for more', () => {
    expect(buttons(render(card()))).toEqual(['Refuse', 'Approve'])
    const two = card({ parts: [part(), part({ index: 1, place: '/text/verbosity', shown: 'loud' })] })
    expect(buttons(render(two))).toEqual(['Approve', 'Approve', 'Refuse', 'Approve all'])
    expect(text(render(two))).toContain(say('newParts.card.partlyHelp'))
  })

  test('a new field holding a text offers Approve any text here, and nothing else does (§4a)', () => {
    const field = part({ kind: 'member', place: '/x_flag', shown: 'ab12cd34', length: 8 })
    expect(buttons(render(card({ parts: [field] })))).toEqual([say('newParts.card.approveAnyText'), 'Refuse', 'Approve'])
    expect(text(render(card({ parts: [field] })))).toContain(say('newParts.card.anyTextHelp'))
    // A text no card shows offers it too; a value, an ID, a cache key, a model and a field of another leaf do not.
    expect(buttons(render(card({ parts: [part({ kind: 'member', shown: null, length: 41 })] })))).toContain(say('newParts.card.approveAnyText'))
    for (const other of [
      part(),
      part({ kind: 'id', shown: 'at_<uuid>' }),
      part({ kind: 'cache-key', shown: '<hex:32>' }),
      part({ kind: 'model', place: '/model', shown: 'gpt-6-codex' }),
      part({ kind: 'member', leaf: 'number', shown: null, length: 2 }),
      part({ kind: 'member', leaf: 'boolean', shown: null, length: null }),
    ]) {
      const html = render(card({ parts: [other] }))
      expect(buttons(html)).toEqual(['Refuse', 'Approve'])
      expect(html).not.toContain('data-any-text-help')
    }
    // On a card of several parts, beside each part's own Approve.
    const two = card({ parts: [part(), { ...field, index: 1 }] })
    expect(buttons(render(two))).toEqual(['Approve', 'Approve', say('newParts.card.approveAnyText'), 'Refuse', 'Approve all'])
    // A card that waits for someone else offers nothing.
    expect(render(card({ waiting_for: 'security', parts: [field] }))).not.toContain('<button')
  })

  test.each([
    ['security', 'Waiting for your security team'],
    ['administration', 'Waiting for the administration'],
    ['controllers', say('newParts.card.waitingControllers')],
  ] as const)('a card that waits for someone else (%s) has no buttons, and says whom it waits for', (waiting_for, words) => {
    const html = render(card({ waiting_for, parts: [part(), part({ index: 1, place: '/text/verbosity', shown: 'loud' })] }))
    expect(html).not.toContain('<button')
    expect(text(html)).toContain(words)
  })

  test('other people’s parts, counted, never shown', () => {
    expect(text(render(card({ scope_kind: 'company', others: 2 })))).toContain(say('newParts.card.others', { count: 2 }))
  })

  test('a value is text on the page, never in a tooltip or an accessibility name', () => {
    const html = render(card({ parts: [part(), part({ index: 1, kind: 'id', shown: 'at_<uuid>', example: 'at_0193…' })] }))
    for (const attribute of html.matchAll(/(?:title|aria-label|aria-description)="([^"]*)"/g)) {
      expect(attribute[1]).not.toContain(VALUE)
      expect(attribute[1]).not.toContain('at_0193')
    }
  })

  test('in every language', async () => {
    for (const lang of ['it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(lang)
      const shown = text(render(card({ parts: [part(), part({ index: 1, shown: null, length: 41 })] })))
      expect(shown).toContain(say('newParts.card.title', { agent: say('newParts.card.yourAgent'), count: 2 }))
      expect(shown).toContain(say('newParts.shown.text', { count: 41 }))
      for (const key of [
        'approvals.tabs.new',
        'newParts.card.yourAgent',
        'newParts.card.approveAll',
        'newParts.card.approve',
        'newParts.card.approveAnyText',
        'newParts.card.anyTextHelp',
        'newParts.decided.anyText',
        'approvedParts.anyText',
        'newParts.card.refuse',
        'newParts.card.waitingSecurity',
        'newParts.card.waitingAdministration',
        'newParts.kind.value',
        'newParts.kind.id',
        'newParts.kind.cache-key',
        'newParts.kind.model',
        'newParts.kind.member',
        'newParts.shown.number',
        'newParts.alone',
        'newParts.empty.title',
        'newParts.empty.body',
      ]) {
        expect(i18n.t(key)).not.toBe(i18n.getFixedT('en')(key))
      }
    }
  })
})

describe('the tab', () => {
  const refused = (over: Partial<RefusedView> = {}): RefusedView => ({
    id: 'r0123456789',
    kind: 'value',
    place: '/reasoning/summary',
    holder: '',
    shown: 'verbose-debug',
    destination: 'chatgpt',
    profile_label: 'ChatGPT Codex Responses API',
    refused: '2026-10-09T10:00:00+00:00',
    until: '2026-11-08T10:00:00+00:00',
    asked_again: false,
    refused_by: 'you',
    ...over,
  })
  const list = (cards: CardView[], records: RefusedView[] = []) =>
    renderToStaticMarkup(
      h(MemoryRouter, null, h(NewPartsList, { cards, refused: records, busy: null, errors: {}, onDecide: () => {}, onAskAgain: () => {} })),
    )

  test('with nothing waiting: says so, and what comes here', () => {
    const shown = text(list([]))
    expect(shown).toContain('Nothing new waits')
    expect(shown).toContain('When an agent sends something Latet does not know yet, it waits here for your approval.')
  })

  test('who refused each refused part: you, or on a server your security team', () => {
    const mine = text(list([], [refused()]))
    expect(mine).toContain('Refused until')
    expect(mine).toContain(say('newParts.refused.help'))
    const theirs = text(list([], [refused({ refused_by: 'security' })]))
    expect(theirs).toContain('Refused by your security team until')
    expect(theirs).toContain(say('newParts.refused.helpOthers'))
    expect(theirs).not.toContain(say('newParts.refused.help'))
    expect(text(list([], [refused({ refused_by: 'controllers' })]))).toContain('Refused by the people who control this API key until')
  })

  test('each card that waits', () => {
    const html = list([card(), card({ id: 'c00000000ab', label: 'Codex' })])
    expect(html.match(/data-new-parts-card=/g)).toHaveLength(2)
  })

  test('a first read that failed: the error and a way to try again, never "Nothing new waits"', () => {
    const failed: NewPartsState = {
      cards: [],
      refused: [],
      loaded: false,
      settled: true,
      error: new Error('the daemon could not be reached'),
      reload: () => {},
      stale: false,
      drop: () => {},
      asked: () => {},
    }
    const html = renderToStaticMarkup(h(MemoryRouter, null, h(NewPartsPanel, { state: failed })))
    expect(buttons(html)).toContain(say('common.retry'))
    expect(text(html)).not.toContain(say('newParts.empty.title'))
    const read = renderToStaticMarkup(h(MemoryRouter, null, h(NewPartsPanel, { state: { ...failed, loaded: true, error: undefined } })))
    expect(text(read)).toContain(say('newParts.empty.title'))
  })

  test('approving is said to stop the next try no longer for this, never to let it through', () => {
    expect(say('newParts.decided.approved')).toBe("Approved. The agent's next try is no longer stopped for this.")
  })

  test('a refused part: until when, and asked about again once', () => {
    const html = list([], [refused()])
    expect(text(html)).toContain('verbose-debug')
    expect(text(html)).toContain(say('newParts.refused.title'))
    expect(buttons(html)).toEqual([say('newParts.refused.askAgain')])
    const asked = list([], [refused({ asked_again: true })])
    expect(asked).not.toContain('<button')
    expect(text(asked)).toContain(say('newParts.refused.asked'))
  })
})
