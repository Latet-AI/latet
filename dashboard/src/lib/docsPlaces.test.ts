import { describe, expect, it } from 'vitest'
import { BLOCK_DOCS, FLAG_DOCS, LIVE_DOCS, PROJECT_DOCS, RULES_DOCS } from './docsPlaces'
import links from './docsLinks.json'
import { PROJECT_TABS, RULES_TABS } from './rulesTabs'

// Every section of the rules opens its documentation, and every notice that says why something happened says it
// with a link to where it is explained: the maps hold one for each, and only targets of the link table.

describe('the documentation of each place', () => {
  it('has a section for every section of the global rules and of a project’s', () => {
    expect(RULES_TABS.flatMap((tab) => tab.anchors).filter((anchor) => !(anchor in RULES_DOCS))).toEqual([])
    expect(PROJECT_TABS.flatMap((tab) => tab.anchors).filter((anchor) => !(anchor in PROJECT_DOCS))).toEqual([])
  })

  it('explains every way a request is stopped, the Live Reviewer’s four included', () => {
    expect(Object.keys(BLOCK_DOCS).sort()).toEqual(
      ['held', 'history', 'imagesMask', 'imagesSetting', 'leak', 'localReviewer', 'newParts', 'other', 'outbound', 'plugin', 'review', 'toolInput', 'uninspected'],
    )
    // An answer the rule hold stopped at a tool call: the section that says what hold does.
    expect(links[BLOCK_DOCS.held]).toEqual({ page: 'concepts/restoring-answers/', anchor: 'hold-a-tool-call' })
    // `changed`: approved by your company's security team, withheld as it left (Latet Enterprise), which the page of
    // central approvals explains.
    expect(Object.keys(LIVE_DOCS).sort()).toEqual(['abandoned', 'changed', 'expired', 'rejected'])
    expect(links[LIVE_DOCS.changed].page).toBe('enterprise/approvals/')
    // A value in a tool's parameter schema, which nothing masks in Claude Code: its own section of Troubleshooting.
    expect(links[BLOCK_DOCS.toolInput].anchor).toBe('an-mcp-tools-schema-stops-claude-codes-requests')
  })

  it('explains the flags that say what happened, not those with a notice of their own or nothing to explain', () => {
    // Blocked and Leak have the notice under them; Error is the provider's; Unknown route and another flag say all.
    expect(Object.keys(FLAG_DOCS).sort()).toEqual(
      ['auto-mode-review', 'degraded', 'history', 'image', 'outbound', 'project-off', 'route-bypass', 'uninspected', 'withheld'],
    )
  })

  it('names only targets of the link table', () => {
    const all = [RULES_DOCS, PROJECT_DOCS, BLOCK_DOCS, LIVE_DOCS, FLAG_DOCS].flatMap((map) => Object.values(map))
    expect(all.filter((target) => !(target in links))).toEqual([])
  })
})
