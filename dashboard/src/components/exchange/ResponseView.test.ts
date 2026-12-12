import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, test } from 'vitest'
import type { ExchangeResponse, ExchangeSummary, LeftoverPlace, Replacement } from '../../api/types'
import i18n from '../../i18n'
import { LEFTOVER_LABEL } from '../../lib/leftovers'
import { TransportStatus } from '../badges'
import { leftoverMarks } from '../masked/marks'
import { LeftoverNotice, ResponseView } from './ResponseView'

// The answer's places where a fake may be left (plan 2's Task 11): each marked in the text as your agent got it, with
// its reason's label, and beside it in the text as the model wrote it; the counts above, those not marked included.

// The model wrote a fake IBAN's last digits, and a fake e-mail address Latet put back.
const masked = 'Mail laura@contoso.example, the account ending in 9985.'
const restored = 'Mail emily.carter@northwind.com, the account ending in 9985.'
const value: Replacement = {
  start: 5,
  end: 31,
  masked_start: 5,
  masked_end: 26,
  type: 'EMAIL',
  class: 'PII',
  rule: 'pii:email',
  module: 'personal',
  via: 'restore',
  entity: 'e1',
  known: true,
}
const digits: LeftoverPlace = { type: 'IBAN', class: 'PII', reason: 'digits', masked_start: 50, masked_end: 54, start: 55, end: 59 }

const response = (extra: Partial<ExchangeResponse> = {}): ExchangeResponse => ({
  headers: [],
  text_masked: masked,
  text_restored: restored,
  text_spans: [value],
  tool_calls: [],
  leftovers: [digits],
  ...extra,
})

function render(of: ExchangeResponse, leftovers?: Record<string, number>): string {
  return renderToStaticMarkup(h(MemoryRouter, null, h(ResponseView, { response: of, known: [], footnotes: true, mode: 'rewrite', leftovers })))
}

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim()

/** The regions of the answer's panes, by their accessible name. */
function pane(html: string, name: string): string {
  const at = html.indexOf(`aria-label="${name.replace(/'/g, '&#x27;')}"`)
  expect(at, name).toBeGreaterThan(-1)
  return html.slice(at, html.indexOf('</div>', at))
}

describe('leftoverMarks', () => {
  test('marks each place on both sides, by its own offsets, with its reason', () => {
    const marks = leftoverMarks(masked, restored, [digits], 'response')
    const [model] = marks.model
    const [agent] = marks.agent
    expect(masked.slice(model!.start, model!.end)).toBe('9985')
    expect(restored.slice(agent!.start, agent!.end)).toBe('9985')
    expect([agent!.info.leftover, agent!.info.side, model!.info.side]).toEqual(['digits', 'agent', 'model'])
    expect(agent!.info.pair).toBe(model!.info.pair)
    expect([agent!.info.type, agent!.info.cls, agent!.info.footnote]).toEqual(['IBAN', 'PII', null])
  })

  test('reads code points, and leaves out a place outside its text, empty, or not checked', () => {
    const emoji = '🙂 ending in 9985'
    const places: LeftoverPlace[] = [
      { ...digits, masked_start: 12, masked_end: 16, start: 12, end: 16 },
      { ...digits, masked_start: 3, masked_end: 3, start: 3, end: 3 },
      { ...digits, masked_start: 12, masked_end: 99, start: 12, end: 99 },
      { ...digits, type: '', class: '', reason: 'not-checked', masked_start: 0, masked_end: 16, start: 0, end: 16 },
    ]
    const marks = leftoverMarks(emoji, emoji, places, 'r')
    expect(marks.agent.map((mark) => emoji.slice(mark.start, mark.end))).toEqual(['9985'])
  })

  test('an unknown reason is other, an unknown class UNKNOWN', () => {
    const [mark] = leftoverMarks(masked, restored, [{ ...digits, reason: 'new-one', class: '' }], 'r').agent
    expect([mark!.info.leftover, mark!.info.cls]).toEqual(['other', 'UNKNOWN'])
  })
})

describe('ResponseView', () => {
  test("marks each place in the text as your agent got it with its reason's label, and in the model's text too", () => {
    const html = render(response(), { digits: 1 })
    const agent = pane(html, i18n.t('exchange.panes.agent'))
    const label = i18n.t(LEFTOVER_LABEL.digits)
    expect(agent).toMatch(/<mark[^>]*class="[^"]*mask-leftover[^"]*"[^>]*>9985<\/mark>/)
    expect(text(agent)).toContain(`9985 ${label}`)
    expect(agent).toContain(`aria-label="${i18n.t('masked.leftoverLabel', { reason: label, value: '9985' }).replace(/'/g, '&#x27;')}"`)
    const model = pane(html, i18n.t('exchange.panes.model'))
    expect(model).toMatch(/<mark[^>]*mask-leftover[^>]*>9985<\/mark>/)
    expect(text(model)).not.toContain(label) // the label once, where the place is left
    // The value Latet put back is marked as before, and is no place.
    expect(agent).toMatch(/<mark[^>]*>emily\.carter@northwind\.com<\/mark>/)
    expect(agent.match(/mask-leftover/g)).toHaveLength(1)
  })

  test("marks a tool call's places in its arguments, and names a call whose name was not kept as a tool call", () => {
    const args = '{"command":"grep -rn 089985 test"}'
    const call = { name: '', args_masked: args, args_restored: args, spans: [], leftovers: [{ ...digits, masked_start: 21, masked_end: 27, start: 21, end: 27 }] }
    const html = render(response({ text_masked: '', text_restored: '', text_spans: [], leftovers: undefined, tool_calls: [call] }), { digits: 1 })
    const agent = pane(html, i18n.t('exchange.panes.agentArgs'))
    expect(agent).toMatch(/<mark[^>]*mask-leftover[^>]*>089985<\/mark>/)
    expect(html).toContain(`>${i18n.t('exchange.response.toolCall')}</h3>`)
  })

  test('says how many places may be left, by reason, above the answer', () => {
    const notice = text(renderToStaticMarkup(h(LeftoverNotice, { leftovers: { digits: 1 }, marked: 1 })))
    expect(notice).toContain(i18n.t('exchange.leftovers.title', { count: 1 }))
    expect(notice).toContain(i18n.t(LEFTOVER_LABEL.digits))
    expect(notice).not.toContain(i18n.t('exchange.leftovers.unmarked', { count: 1 }))
  })

  test('says so of places counted and not marked, and of parts not checked: never a clean answer', () => {
    const notice = text(renderToStaticMarkup(h(LeftoverNotice, { leftovers: { ambiguous: 2, 'not-checked': 1 }, marked: 0 })))
    expect(notice).toContain(i18n.t('exchange.leftovers.title', { count: 2 }))
    expect(notice).toContain(i18n.t('exchange.leftovers.unmarked', { count: 2 }))
    expect(notice).toContain(i18n.t('exchange.leftovers.notChecked', { count: 1 }))
    const only = text(renderToStaticMarkup(h(LeftoverNotice, { leftovers: { 'not-checked': 1 }, marked: 0 })))
    expect(only).toContain(i18n.t('exchange.leftovers.notCheckedTitle', { count: 1 }))
  })

  test('shows nothing of the kind for an answer with no count', () => {
    expect(renderToStaticMarkup(h(LeftoverNotice, { leftovers: {}, marked: 0 }))).toBe('')
    expect(renderToStaticMarkup(h(LeftoverNotice, { leftovers: undefined, marked: 0 }))).toBe('')
    expect(render(response({ leftovers: undefined }))).not.toContain('mask-leftover')
  })

  test('is said in every language', async () => {
    try {
      for (const lang of ['it', 'de', 'fr', 'es']) {
        await i18n.changeLanguage(lang)
        const html = render(response(), { digits: 1 })
        expect(text(html)).toContain(i18n.t('exchange.leftovers.title', { count: 1 }))
        expect(text(pane(html, i18n.t('exchange.panes.agent')))).toContain(`9985 ${i18n.t(LEFTOVER_LABEL.digits)}`)
        expect(i18n.t('exchange.leftovers.title', { count: 1 })).not.toBe(i18n.getFixedT('en')('exchange.leftovers.title', { count: 1 }))
      }
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})

describe("a tool's input the Claude Code plugin restored", () => {
  test('is shown as a tool input in the lists, never as a request stopped in Claude Code', () => {
    const summary = { transport: 'plugin', path: '/plugin/tool-input', status: null } as ExchangeSummary
    const html = text(renderToStaticMarkup(h(TransportStatus, { summary })))
    expect(html).toBe(i18n.t('transport.toolInput'))
    const stopped = text(renderToStaticMarkup(h(TransportStatus, { summary: { ...summary, path: '/plugin/final-check' } })))
    expect(stopped).toBe(i18n.t('transport.plugin'))
  })
})
