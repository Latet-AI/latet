import { act, createElement as h, useEffect } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider, useSearchParams, type InitialEntry } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useVaultSearch, vaultLink } from './useVaultSearch'

// What is typed in the Vault's search is a real value: these cases check that no address the router is given, and no
// state of an entry of the browser's history, ever holds it, not even for a moment. React and the router are the real
// ones, so that what the page asks is asked when it would be; the tests run in Node, where there is no document, and the
// page here draws nothing: all React needs of it is an element to hang on.
const element = () => ({
  nodeType: 1,
  nodeName: 'DIV',
  tagName: 'DIV',
  namespaceURI: 'http://www.w3.org/1999/xhtml',
  ownerDocument: { nodeType: 9, activeElement: null, addEventListener: () => undefined },
  textContent: '',
  addEventListener: () => undefined,
})

const TYPED = 'giulia.conti@pec-studio.it'
let root: Root

/** The Vault opened at an address: its search as it shows, every entry the router was given since, and what was asked. */
async function opened(at: InitialEntry) {
  const router = createMemoryRouter([{ path: '/vault', Component: Page }], { initialEntries: [at] })
  const given: { search: string; state: unknown; how: string }[] = []
  const asked: string[] = []
  router.subscribe(({ location, historyAction }) =>
    given.push({ search: location.search, state: location.state, how: historyAction }),
  )
  const page = { search: {} as ReturnType<typeof useVaultSearch>, given, asked }
  function Page() {
    const [params] = useSearchParams()
    const search = useVaultSearch()
    const request = `${search.q}|${params.get('page') ?? 1}` // as the Vault page asks: once for each that differs
    useEffect(() => {
      page.search = search
    })
    useEffect(() => {
      asked.push(request)
    }, [request])
    return null
  }
  await act(async () => root.render(h(RouterProvider, { router })))
  return page
}

describe("the Vault's search", () => {
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('window', { HTMLIFrameElement: class {} }) // React looks for the focused element in frames
    vi.useFakeTimers()
    root = createRoot(element() as unknown as Element)
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('finds what is typed a moment after typing stops, and no address nor state is ever given it', async () => {
    const page = await opened('/vault?type=EMAIL&class=pii&page=3')
    await act(async () => page.search.setDraft(TYPED))
    expect(page.search).toMatchObject({ draft: TYPED, q: '' })
    await act(async () => vi.advanceTimersByTime(250))
    expect(page.search).toMatchObject({ draft: TYPED, q: TYPED })
    expect(page.given).toEqual([{ search: '?type=EMAIL&class=pii', state: null, how: 'REPLACE' }]) // the other filters stay
  })

  it('asks for a search typed on a later page once, from the first', async () => {
    const page = await opened('/vault?page=3')
    await act(async () => page.search.setDraft(TYPED))
    await act(async () => vi.advanceTimersByTime(250))
    expect(page.asked).toEqual(['|3', `${TYPED}|1`])
  })

  it('opens an old link that holds a search without it, and takes it out of the address', async () => {
    const page = await opened('/vault?q=giulia.conti%40pec-studio.it&type=EMAIL&page=2')
    expect(page.search).toMatchObject({ draft: '', q: '' })
    expect(page.given).toEqual([{ search: '?type=EMAIL&page=2', state: null, how: 'REPLACE' }])
    expect(page.asked).toEqual(['|2'])
  })

  it("opens on the Inspector's fake, which the address and the history's entry do not keep", async () => {
    const { to, state } = vaultLink('sara.serra@example.com')
    const page = await opened({ pathname: String(to), state })
    expect(page.search).toMatchObject({ draft: 'sara.serra@example.com', q: 'sara.serra@example.com' })
    expect(page.given).toEqual([{ search: '', state: null, how: 'REPLACE' }])
    expect(page.asked).toEqual(['sara.serra@example.com|1'])
  })
})
