import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import i18n from '../i18n'
import { DataEditor, type DataDraft, type DataLayer } from './rules'

const draft: DataDraft = {
  data: 'strict',
  data_tools: [],
  data_files: ['*.json'],
  data_hosts: [],
  fields: [],
  dump_guard: null,
  images: null,
}

/** The headings of the production data editor in the layer `layer`, in order. */
function headings(layer: DataLayer): string[] {
  const html = renderToStaticMarkup(h(DataEditor, { value: draft, set: () => undefined, layer }))
  return [...html.matchAll(/<h3[^>]*>(.*?)<\/h3>/g)].map((match) => match[1] ?? '')
}

/** The new request members' selector of the global layer, with the company's lock at `atLeast`. */
function newMembers(value: DataDraft, atLeast: 'ask' | 'refuse' | null = null): string {
  const html = renderToStaticMarkup(h(DataEditor, { value, set: () => undefined, layer: 'global', newMembersAtLeast: atLeast }))
  const group = html.slice(html.indexOf(`aria-label="${i18n.t('data.newMembers.title')}"`))
  expect(group).not.toBe(html)
  return group
}

/** The selector of what a tool call where a fake may be left gets, in the global layer, `held` by the company's lock. */
function leftovers(value: DataDraft, held = false): string {
  const html = renderToStaticMarkup(h(DataEditor, { value, set: () => undefined, layer: 'global', leftoversHeld: held }))
  const group = html.slice(html.indexOf(`aria-label="${i18n.t('data.leftovers.title')}"`))
  expect(group).not.toBe(html)
  return group
}

/** The ways a tool call where a fake may be left is treated, in the order a selector offers them. */
function treated(group: string): string[] {
  return [...group.matchAll(/<input[^>]*value="(report|hold)"/g)].map((match) => match[1] ?? '')
}

/** The way a selector has chosen. */
function treatedAs(group: string): string | undefined {
  return (/<input[^>]*value="(report|hold)"[^>]*checked=""/.exec(group) ?? /<input[^>]*checked=""[^>]*value="(report|hold)"/.exec(group))?.[1]
}

/** The values a selector offers, in order. */
function offered(group: string): string[] {
  return [...group.matchAll(/<input[^>]*value="(check|ask|refuse)"/g)].map((match) => match[1] ?? '')
}

/** The value a selector has chosen. */
function chosen(group: string): string | undefined {
  return (/<input[^>]*value="(check|ask|refuse)"[^>]*checked=""/.exec(group) ?? /<input[^>]*checked=""[^>]*value="(check|ask|refuse)"/.exec(group))?.[1]
}

describe('DataEditor', () => {
  const t = i18n.t.bind(i18n)

  it('names the files, the web addresses, and the tools and MCP servers that count as data, in that order', () => {
    const shown = headings('global')
    const lists = [t('data.files.title'), t('data.hosts.title'), t('data.tools.title')]
    expect(shown.filter((heading) => lists.includes(heading))).toEqual(lists)
    expect(headings('personal').filter((heading) => lists.includes(heading))).toEqual(lists)
  })

  it('shows how new request members are read in your settings, the value in force chosen, and in no project layer', () => {
    for (const mode of ['check', 'ask', 'refuse'] as const) {
      const group = newMembers({ ...draft, unknown_members: mode })
      expect(chosen(group)).toBe(mode)
      expect(offered(group)).toEqual(['check', 'ask', 'refuse'])
      expect(group).toContain(t('data.newMembers.check'))
      expect(group).toContain(t('data.newMembers.ask'))
      expect(group).toContain(t('data.newMembers.refuse'))
    }
    expect(t('data.newMembers.ask')).toBe('Ask: stop the request until I approve it')
    expect(headings('global')).toContain(t('data.newMembers.title'))
    expect(headings('personal')).not.toContain(t('data.newMembers.title'))
    expect(headings('repo')).not.toContain(t('data.newMembers.title'))
  })

  it('offers refuse alone where the company locks it (Latet Enterprise)', () => {
    const group = newMembers({ ...draft, unknown_members: 'refuse' }, 'refuse')
    expect(offered(group)).toEqual(['refuse'])
  })

  it('offers ask and refuse where the company locks ask, your refuse kept (Latet Enterprise)', () => {
    for (const mode of ['ask', 'refuse'] as const) {
      const group = newMembers({ ...draft, unknown_members: mode }, 'ask')
      expect(offered(group)).toEqual(['ask', 'refuse'])
      expect(chosen(group)).toBe(mode)
    }
  })

  it('shows the locked value chosen while the company locks it, even where your own settings are looser (fix round 1, I-4)', () => {
    // GET /config answers your own value (what a save sends back); in use, the lock raises it.
    expect(chosen(newMembers({ ...draft, unknown_members: 'check' }, 'refuse'))).toBe('refuse')
    expect(chosen(newMembers({ ...draft, unknown_members: 'ask' }, 'refuse'))).toBe('refuse')
    expect(chosen(newMembers({ ...draft, unknown_members: 'check' }, 'ask'))).toBe('ask')
    expect(chosen(newMembers({ ...draft }, 'ask'))).toBe('ask')
  })

  it('shows what a tool call where a fake may be left gets in your settings, report by default, and in no project layer', () => {
    expect(treatedAs(leftovers(draft))).toBe('report') // an older daemon says nothing of it: the default
    for (const mode of ['report', 'hold'] as const) {
      const group = leftovers({ ...draft, leftovers: mode })
      expect(treatedAs(group)).toBe(mode)
      expect(treated(group)).toEqual(['report', 'hold'])
      expect(group).toContain(t('data.leftovers.report'))
      expect(group).toContain(t('data.leftovers.hold'))
    }
    expect(headings('global')).toContain(t('data.leftovers.title'))
    expect(headings('personal')).not.toContain(t('data.leftovers.title'))
    expect(headings('repo')).not.toContain(t('data.leftovers.title'))
  })

  it('offers hold alone, chosen, where the company locks it, your own report as it is (Latet Enterprise)', () => {
    for (const mode of ['report', 'hold'] as const) {
      const group = leftovers({ ...draft, leftovers: mode }, true)
      expect(treated(group)).toEqual(['hold'])
      expect(treatedAs(group)).toBe('hold')
    }
  })

  it('lets a repository file add files and web addresses, never choose the tools', () => {
    const shown = headings('repo')
    expect(shown).toContain(t('data.files.title'))
    expect(shown).toContain(t('data.hosts.title'))
    expect(shown).not.toContain(t('data.tools.title'))
  })
})
