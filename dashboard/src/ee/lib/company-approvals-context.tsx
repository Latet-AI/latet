// What waits for you to decide, for the whole app (Latet Enterprise), for the people who decide something only,
// through whichever instance answers: the queue asked every few seconds while the Company approvals page is open, the
// menu's count asked every half minute otherwise (R39), and a browser notification when something new arrives in a
// background tab. Once a trial ended nobody decides (the page is read, not changed): no count and no notification.

import { createContext, useCallback, useContext, useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { enterpriseView } from '../../lib/edition'
import { useMe } from '../../lib/me'
import { notifyInBackground } from '../../lib/notify'
import { approvalsApi } from '../api'
import type { CompanyQueue } from '../types'
import { arrivals, companyReads, companyWaiting, countDelay, menuCount, pollDelay, withoutItem } from './company-approvals'

/** The page's id in `/me`'s `edition.pages`: there for the people who decide something. */
export const COMPANY_PAGE = 'company-approvals'

export interface CompanyApprovalsState {
  /** Null until the first answer, while the page is closed, and for someone who decides nothing. */
  queue: CompanyQueue | null
  error: unknown
  reload: () => void
  /** Takes an item out at once, after you decided on it. */
  remove: (id: string) => void
  /** What waits for you to decide: the menu's count (none once a trial ended: nobody decides then). */
  waiting: number
  /** The page asks for the queue while it is open: called when it opens, it returns what stops it. */
  watch: () => () => void
}

const CompanyApprovalsContext = createContext<CompanyApprovalsState>({
  queue: null,
  error: undefined,
  reload: () => undefined,
  remove: () => undefined,
  waiting: 0,
  watch: () => () => undefined,
})

export function useCompanyApprovals(): CompanyApprovalsState {
  return useContext(CompanyApprovalsContext)
}

/** What a read that repeats is: what it asks, what is done with an answer and with a failure, and how long it waits
 * after each answer before it asks again (in milliseconds). */
interface Poll<T> {
  ask: (signal: AbortSignal) => Promise<T>
  answered: (answer: T) => void
  failed: (error: unknown) => void
  delay: () => number
}

/** While `active`, `poll` asks at once and again `delay()` after each answer, until `active` turns false or the provider
 * goes; a new `round` asks again at once. An answer or a failure that comes once it stopped is not handed on: a
 * queue answered as the page closes sets nothing and notifies of nothing. */
export function usePollEvery<T>(active: boolean, round: number, poll: Poll<T>): void {
  const ask = useEffectEvent(poll.ask)
  const answered = useEffectEvent(poll.answered)
  const failed = useEffectEvent(poll.failed)
  const delay = useEffectEvent(poll.delay)
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const next = () => {
      ask(controller.signal)
        .then(
          (answer) => {
            if (!controller.signal.aborted) answered(answer)
          },
          (error: unknown) => {
            if (!controller.signal.aborted) failed(error)
          },
        )
        .finally(() => {
          if (!controller.signal.aborted) timer = setTimeout(next, delay())
        })
    }
    next()
    return () => {
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [active, round])
}

export function CompanyApprovalsProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { me } = useMe()
  const view = enterpriseView(me, COMPANY_PAGE)
  const [queue, setQueue] = useState<CompanyQueue | null>(null)
  const [error, setError] = useState<unknown>(undefined)
  const [round, setRound] = useState(0)
  const [watchers, setWatchers] = useState(0)
  const [counted, setCounted] = useState(0)
  // Which reads run (companyReads): the queue while the page is open (read-only too), else the count while they
  // decide; a notification only while they decide.
  const reads = companyReads(view, watchers > 0)
  const watching = reads.queue
  const counting = reads.count
  const deciding = reads.notify
  const seen = useRef<Set<string> | null>(null)
  const lastCount = useRef<number | null>(null)

  /** While the page is closed, a browser notification when the count grows in a background tab: how many, no name. */
  const notifyCount = (next: number) => {
    const before = lastCount.current
    lastCount.current = next
    if (before === null || next <= before) return
    const body = t('nav.ee.companyWaiting', { count: next })
    notifyInBackground(t('ee.companyApprovals.notification.title'), body, COMPANY_PAGE, () => navigate('/company-approvals'))
  }

  // The menu's count while the page is closed: one small read every half minute (a minute in a background tab).
  usePollEvery(counting, round, {
    ask: (signal) => approvalsApi.count(signal),
    answered: ({ waiting }) => {
      setCounted(waiting)
      notifyCount(waiting)
    },
    failed: () => undefined, // the count stays as it was; the page says why when opened
    delay: () => countDelay(document.hidden),
  })

  /** A browser notification for what arrived, when this tab is in the background and you allowed them: who asked, and
   * whether it is a change or a text; never what it holds. */
  const notify = (next: CompanyQueue) => {
    const fresh = arrivals(seen.current, next)
    seen.current = new Set([...next.changes, ...next.batches].map((item) => item.id))
    const first = fresh[0]
    if (!deciding || !first) return
    const body =
      'loosened' in first
        ? t('ee.companyApprovals.notification.change', { name: first.identity.name })
        : t('ee.companyApprovals.notification.batch', { name: first.identity.name })
    notifyInBackground(t('ee.companyApprovals.notification.title'), body, first.id, () => navigate('/company-approvals'))
  }

  // The queue, only while the page is open (what it read while last open is cleared as it opens again: `watch`).
  useEffect(() => {
    if (!watching) seen.current = null
  }, [watching, round])
  usePollEvery(watching, round, {
    ask: (signal) => approvalsApi.queue(signal),
    answered: (next) => {
      setQueue(next)
      setError(undefined)
      notify(next)
      lastCount.current = companyWaiting(next)
      setCounted(lastCount.current) // the menu's count as the page closes, until the next count
    },
    failed: (err) => setError(err),
    delay: () => pollDelay(document.hidden),
  })

  const reload = useCallback(() => setRound((n) => n + 1), [])
  const remove = useCallback((id: string) => setQueue((current) => (current ? withoutItem(current, id) : current)), [])
  const watch = useCallback(() => {
    // What was read while the page was last open is not shown again: it waits for the first answer.
    setQueue(null)
    setError(undefined)
    setWatchers((n) => n + 1)
    return () => setWatchers((n) => n - 1)
  }, [])
  const current = watching ? queue : null
  const waiting = menuCount(view, current, counted)
  const value = useMemo<CompanyApprovalsState>(
    () => ({ queue: current, error: watching ? error : undefined, reload, remove, waiting, watch }),
    [current, watching, error, reload, remove, waiting, watch],
  )
  return <CompanyApprovalsContext.Provider value={value}>{children}</CompanyApprovalsContext.Provider>
}
