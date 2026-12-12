import { describe, expect, it } from 'vitest'
import type { ExchangeSummary } from '../api/types'
import i18n, { LANGUAGES } from '../i18n'
import { FILTER_FLAGS, FLAG_HELP, FLAG_LABEL } from './labels'
import { parseFlag } from './flags'
import { isToolInput, LEFTOVER_HELP, LEFTOVER_LABEL, LEFTOVER_REASONS, leftoverReason, leftoversOf } from './leftovers'

// What the dashboard says of the places of an answer where a fake may be left (plan 2's Task 11): the flag `leftover`,
// each reason of the guard, and the counts an exchange carries with or without a place marked in its answer.

const summary = (leftovers: Record<string, number> | undefined, extra: Partial<ExchangeSummary> = {}) =>
  ({ leftovers, flags: leftovers && Object.keys(leftovers).length ? ['leftover'] : [], path: '/v1/messages', ...extra }) as ExchangeSummary

/** Every key under `prefix` of a language's strings, flattened. */
function keysUnder(lang: string, prefix: string): string[] {
  const out: string[] = []
  const walk = (node: unknown, path: string) => {
    if (typeof node === 'string') out.push(path)
    else if (node && typeof node === 'object') for (const [key, value] of Object.entries(node)) walk(value, path ? `${path}.${key}` : key)
  }
  const bundle = i18n.getResourceBundle(lang, 'translation') as Record<string, unknown>
  const head = prefix.split('.').reduce<unknown>((node, key) => (node as Record<string, unknown> | undefined)?.[key], bundle)
  walk(head, prefix)
  return out.sort()
}

/** A key's string in one language, without falling back to English. */
const inLanguage = (lang: string, key: string) => i18n.getResource(lang, 'translation', key) as string | undefined

describe('the flag leftover', () => {
  it('is known, a warning, and offered as a filter of Live', () => {
    const flag = parseFlag('leftover')
    expect([flag.key, flag.severity, flag.detail]).toEqual(['leftover', 'warning', null])
    expect(FILTER_FLAGS).toContain('leftover')
  })

  it('has a label and a help of its own in every language, the translations written in their language', () => {
    for (const key of [FLAG_LABEL.leftover, FLAG_HELP.leftover]) {
      const english = inLanguage('en', key)
      expect(english, key).toBeTruthy()
      for (const lang of LANGUAGES) {
        const text = inLanguage(lang, key)
        expect(text, `${lang}: ${key}`).toBeTruthy()
        if (lang !== 'en') expect(text, `${lang}: ${key}`).not.toBe(english)
      }
    }
  })

  it('says a fake may be left, never that one is', () => {
    expect(i18n.getFixedT('en')(FLAG_LABEL.leftover)).toMatch(/may be left/)
    expect(i18n.getFixedT('en')(FLAG_HELP.leftover)).toMatch(/may /)
  })
})

describe('the reasons a fake may be left', () => {
  it("are the guard's, and other for a reason the history does not know", () => {
    expect(LEFTOVER_REASONS).toEqual(['ambiguous', 'name-part', 'digits', 'number', 'accents', 'translated', 'not-checked', 'other'])
    expect(leftoverReason('digits')).toBe('digits')
    expect(leftoverReason('something-new')).toBe('other')
    expect(leftoverReason('')).toBe('other')
  })

  it('each has a label and a help in every language, written in it', () => {
    for (const reason of LEFTOVER_REASONS) {
      for (const key of [LEFTOVER_LABEL[reason], LEFTOVER_HELP[reason]]) {
        const english = inLanguage('en', key)
        expect(english, key).toBeTruthy()
        for (const lang of LANGUAGES) {
          const text = inLanguage(lang, key)
          expect(text, `${lang}: ${key}`).toBeTruthy()
          if (lang !== 'en') expect(text, `${lang}: ${key}`).not.toBe(english)
        }
      }
    }
    // Two reasons never read alike.
    const labels = LEFTOVER_REASONS.map((reason) => i18n.getFixedT('en')(LEFTOVER_LABEL[reason]))
    expect(new Set(labels).size).toBe(labels.length)
  })
})

describe('the new strings', () => {
  it('are the same keys in the five languages', () => {
    for (const prefix of ['leftovers', 'exchange.leftovers', 'flags.leftover']) {
      const english = keysUnder('en', prefix).map((key) => key.replace(/_(one|many|other)$/, ''))
      expect(english.length, prefix).toBeGreaterThan(0)
      for (const lang of LANGUAGES) {
        const keys = keysUnder(lang, prefix).map((key) => key.replace(/_(one|many|other)$/, ''))
        expect([...new Set(keys)], `${lang}: ${prefix}`).toEqual([...new Set(english)])
      }
    }
    for (const key of [
      'transport.toolInput',
      'transport.toolInputHelp',
      'exchange.toolInputTitle',
      'exchange.verdict.toolInput',
      'exchange.verdict.toolInputDetail',
      'masked.leftoverLabel',
      'inspector.leftover.title',
      'inspector.leftover.note',
      'inspector.leftover.written',
    ]) {
      for (const lang of LANGUAGES) {
        expect(inLanguage(lang, key), `${lang}: ${key}`).toBeTruthy()
        if (lang !== 'en') expect(inLanguage(lang, key), `${lang}: ${key}`).not.toBe(inLanguage('en', key))
      }
    }
  })
})

describe('leftoversOf', () => {
  it('counts the places by reason in the order of the reasons, an unknown one as other, not checked apart', () => {
    const of = leftoversOf(summary({ digits: 1, 'name-part': 2, 'not-checked': 1, weird: 1, other: 1 }), 3)
    expect(of.byReason).toEqual([
      { reason: 'name-part', count: 2 },
      { reason: 'digits', count: 1 },
      { reason: 'other', count: 2 },
    ])
    expect([of.places, of.notChecked, of.unmarked]).toEqual([5, 1, 2])
  })

  it('keeps the counts when no place is marked: never an answer said clean', () => {
    // A place in Gemini's partial arguments, a shell call's, a history that keeps no texts: counted, not placed.
    const of = leftoversOf(summary({ ambiguous: 2 }), 0)
    expect([of.places, of.unmarked]).toEqual([2, 2])
  })

  it('has nothing where the summary has no count, or an older record none at all', () => {
    expect(leftoversOf(summary({}), 0).places).toBe(0)
    expect(leftoversOf(summary(undefined), 0)).toEqual({ byReason: [], places: 0, notChecked: 0, unmarked: 0 })
  })

  it('reads only counts that are whole numbers above zero', () => {
    const of = leftoversOf(summary({ digits: -1, accents: 1.5, translated: 0, number: 1 }), 0)
    expect(of.byReason).toEqual([{ reason: 'number', count: 1 }])
  })
})

describe('isToolInput', () => {
  it("is a tool's input the Claude Code plugin restored, by its path", () => {
    expect(isToolInput(summary({ ambiguous: 1 }, { path: '/plugin/tool-input' }))).toBe(true)
    expect(isToolInput(summary({ ambiguous: 1 }, { path: '/plugin/final-check' }))).toBe(false)
  })
})
