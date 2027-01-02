import { startTransition, useEffect, useState } from 'react'
import { useLocation, useSearchParams, type To } from 'react-router'

/** What a link to the Vault carries beside its address: the text to search there. */
interface VaultState {
  search: string
}

/** A link that opens the Vault on `fake`: its `to` and its `state`, never the address. */
export function vaultLink(fake: string): { to: To; state: VaultState } {
  return { to: '/vault', state: { search: fake } }
}

/**
 * The Vault's search: what is typed (`draft`), and what the page asks the daemon for a moment after typing stops (`q`),
 * from the first page. It finds real values, so it lives in the page alone: never in the address, which the browser
 * keeps in its history, nor in the state of the history's entry. An address that holds one (`q`, a link from before)
 * loses it unread, and the text a link carries (`vaultLink`) leaves its entry once read.
 */
export function useVaultSearch(): { draft: string; setDraft: (text: string) => void; q: string } {
  const [params, setParams] = useSearchParams()
  const state = useLocation().state as VaultState | null
  const [draft, setDraft] = useState(state?.search ?? '')
  const [q, setQ] = useState(draft)

  useEffect(() => {
    if (!params.has('q') && state === null) return
    const next = new URLSearchParams(params)
    next.delete('q')
    setParams(next, { replace: true })
  }, [params, state, setParams])

  useEffect(() => {
    if (draft === q) return
    // One transition, as the router's own changes are: the search and its first page show together, and the daemon is
    // asked once, not first for the new search at the old page.
    const search = () => {
      setQ(draft)
      if (!params.has('page')) return
      const next = new URLSearchParams(params)
      next.delete('page')
      setParams(next, { replace: true })
    }
    const timer = setTimeout(() => startTransition(search), 250)
    return () => clearTimeout(timer)
  }, [draft, q, params, setParams])

  return { draft, setDraft, q }
}
