// Company approvals' New in requests (Latet Enterprise, 0.16.0, notes/unknown-values-design.md §4 and §6): the cards of
// what requests carried that Latet does not know yet, which the security team decides for everyone (a person's own
// destination's for that person alone), and an API key's, which its controllers decide for that key alone. The list
// says kinds, places and counts; a new field has no place there (its place, its parent's too, can be names the client
// chose). The security team opens a company card's values one card at a time, in a session the company's sign-in
// opened alone, each opening written in the administration log first; a key's card never shows them. A part the decider
// met themselves, which two other people have not, is not theirs to approve (the requesters' rule). A new field holding
// a text can be approved for any text there (§4a), under the same rules. Below the cards, the security team's
// approvals, each revoked for everyone, and renewed for 90 days while in use and central approvals are on (under the
// requesters' rule), those that end within 7 days counted above them and marked on their rows. Values are text on the
// page, never a tooltip.

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/client'
import { AnyText, StateCell } from '../../components/ApprovedParts'
import { Icon, StatusGlyph } from '../../components/Icon'
import { PartWhat } from '../../components/NewPartsCard'
import { useToast } from '../../components/Toast'
import { EmptyState, ErrorState, errorText, Loading } from '../../components/ui'
import { tk } from '../../i18n'
import { DECIDE_AFTER_MS } from '../../lib/approvalsView'
import { formatRelative } from '../../lib/format'
import { useMe } from '../../lib/me'
import {
  approvingAnyText,
  companyApprovalActions,
  endingSoon,
  offersAnyText,
  PART_KIND_LABEL,
  profileWords,
  usePolled,
} from '../../lib/newParts'
import { companySignInNeeded } from '../../lib/refused'
import type { AsyncState } from '../../lib/useAsync'
import { useFormat } from '../../lib/useFormat'
import { approvalsApi } from '../api'
import { approvableWhole, approveShown, NOBODY_MAY, partsAnswer, renewAnswer, withValues } from '../lib/company-approvals'
import type { CompanyApproval, DeciderCard, DeciderPart } from '../types'
import { CompanySignInWay } from './CompanyWay'
import { useEnterpriseReadOnly } from './TrialEnded'

/** A card's decision: the card whole (`parts` left out: refused whole), or the parts of those indices alone; of the
 * parts approved, those approved for any text at their place (`any_text`). */
export interface PartsDecision {
  action: 'approve' | 'refuse'
  parts?: number[]
  any_text?: number[]
}

const REFUSE_ALL: PartsDecision = { action: 'refuse' }
/** One part approved alone: the card ends, its other parts wait again at their next request. */
const approvingPart = (index: number): PartsDecision => ({ action: 'approve', parts: [index] })

/** Whom a card's approval reaches, as its header says it. */
function scopeWords(t: (key: string, options?: Record<string, unknown>) => string, card: DeciderCard): string {
  const name = card.owner_name ?? card.owner ?? ''
  if (card.scope_kind === 'company') return t('ee.companyApprovals.parts.forEveryone')
  if (card.scope_kind === 'key') return t('ee.companyApprovals.parts.forKey', { name })
  return t('ee.companyApprovals.parts.forPerson', { name })
}

function DeciderPartRow({
  part,
  card,
  onApprove,
  onApproveAnyText,
  busy,
}: {
  part: DeciderPart
  card: DeciderCard
  /** Approves this part alone (a card of several parts, which you may approve); undefined: no button. */
  onApprove: (() => void) | undefined
  /** Approves any text at this part's place (a new field holding a text, which you may approve); undefined: none. */
  onApproveAnyText: (() => void) | undefined
  busy: boolean
}) {
  const { t } = useTranslation()
  const met = t('newParts.met', { people: t('newParts.people', { count: part.people }), requests: t('newParts.requests', { count: part.requests }) })
  // A new field's name and place show with the card's values alone, which only the security team opens.
  const hidden = part.kind === 'member' && part.place === null && card.waiting_for === 'security'
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-2 px-3 py-2.5" data-decider-part={part.index}>
      <div className="min-w-0 flex-1 space-y-1">
        <PartWhat part={{ ...part, shown: part.shown ?? null, length: null }} />
        {hidden && <p className="text-meta text-ink-3">{t('ee.companyApprovals.parts.fieldHidden')}</p>}
        <p className="flex flex-wrap items-center gap-2 text-meta text-ink-3">
          <span>{met}</span>
          {card.scope_kind === 'company' && part.alone && (
            <span className="tag border-warn/60 bg-warn/12 text-ink" data-alone>
              {t('newParts.alone')}
            </span>
          )}
        </p>
        {!part.may_approve && !part.nobody && (
          <p className="flex items-start gap-1.5 text-meta text-ink-2" data-requesters>
            <Icon name="info" size={13} className="mt-px flex-none" />
            {t('ee.companyApprovals.parts.requesters')}
          </p>
        )}
      </div>
      {(onApprove || onApproveAnyText) && (
        <div className="flex flex-wrap justify-end gap-2">
          {onApprove && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onApprove}>
              <Icon name="check" size={13} />
              {t('newParts.card.approve')}
            </button>
          )}
          {onApproveAnyText && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onApproveAnyText} data-any-text={part.index}>
              <Icon name="check" size={13} />
              {t('newParts.card.approveAnyText')}
            </button>
          )}
        </div>
      )}
    </li>
  )
}

/**
 * One card. `busy`: a decision or an opening of this card under way (its words), or of another (`other`: nothing can be
 * clicked). `signIn`: its values were asked for from a session the company's sign-in did not open. `readOnly`: a trial
 * ended, nothing is decided nor opened.
 */
export function CompanyPartsCard({
  card,
  busy,
  error,
  signIn,
  readOnly,
  onOpen,
  onDecide,
}: {
  card: DeciderCard
  busy: 'approve' | 'refuse' | 'open' | 'other' | null
  error: string | null
  signIn: boolean
  readOnly: boolean
  onOpen: () => void
  onDecide: (decision: PartsDecision) => void
}) {
  const { t } = useTranslation()
  const fmt = useFormat()
  const several = card.parts.length > 1
  const whole = approvableWhole(card)
  const opened = Date.parse(card.opened) / 1000
  const [now] = useState(() => Date.now() / 1000)
  const titleId = `company-parts-${card.id}`
  const security = card.waiting_for === 'security'
  // Any text where the server says this decider may: weighed over everyone who met the field, whatever the value.
  const mayAnyText = (part: DeciderPart) => part.may_any_text && offersAnyText(part)
  const anyText = !readOnly && card.parts.some(mayAnyText)
  return (
    <article className="panel overflow-hidden" aria-labelledby={titleId} data-company-parts-card={card.id} data-values={card.values}>
      <header className="border-b border-line px-3 py-2.5">
        <h3 id={titleId} className="text-ui font-semibold text-ink">
          {t('ee.companyApprovals.parts.cardTitle', { count: card.parts.length })}
        </h3>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-meta text-ink-3">
          <span className="mono text-ink-2">{card.destination}</span>
          <span className="text-ink-2">{profileWords(t, card.profile_label)}</span>
          <span className="tag">{scopeWords(t, card)}</span>
          <span className="tabular-nums">{t('approvals.arrived', { time: formatRelative(fmt.locale, Math.min(opened, now), now) })}</span>
        </p>
      </header>
      {card.values && (
        <p role="status" className="flex items-start gap-2 border-b border-line bg-warn/10 px-3 py-2 text-meta text-ink">
          <Icon name="eye" size={13} className="mt-px flex-none" />
          {t('ee.companyApprovals.parts.valuesShown')}
        </p>
      )}
      <ul className="divide-y divide-line">
        {card.parts.map((part) => (
          <DeciderPartRow
            key={part.index}
            part={part}
            card={card}
            busy={busy !== null}
            onApprove={!readOnly && several && part.may_approve ? () => onDecide(approvingPart(part.index)) : undefined}
            onApproveAnyText={!readOnly && mayAnyText(part) ? () => onDecide(approvingAnyText(part.index)) : undefined}
          />
        ))}
      </ul>
      {card.others > 0 && <p className="border-t border-line px-3 py-2 text-meta text-ink-2">{t('ee.companyApprovals.parts.others', { count: card.others })}</p>}
      {card.nobody === 'nobody-may' && (
        <p role="note" className="flex items-start gap-2 border-t border-line px-3 py-2 text-meta text-ink" data-nobody>
          <Icon name="people" size={13} className="mt-px flex-none" />
          {t(NOBODY_MAY)}
        </p>
      )}
      {signIn && (
        <div className="border-t border-line px-3 pt-3">
          <CompanySignInWay text={t('ee.companyApprovals.parts.companySignIn')} />
        </div>
      )}
      <footer className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line bg-surface px-3 py-2.5">
        <div className="min-w-[12rem] flex-1 space-y-1 text-meta text-ink-2">
          {security && !card.values && !readOnly && (
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <button type="button" className="btn btn-sm" disabled={busy !== null} onClick={onOpen}>
                <Icon name="eye" size={13} />
                {busy === 'open' ? t('ee.companyApprovals.parts.opening') : t('ee.companyApprovals.parts.showValues')}
              </button>
              <span>{t('ee.companyApprovals.parts.valuesHelp')}</span>
            </p>
          )}
          {several && !readOnly && <p>{t('newParts.card.partlyHelp')}</p>}
          {anyText && <p data-any-text-help>{t('newParts.card.anyTextHelp')}</p>}
          {error && (
            <p role="alert" className="flex items-start gap-1.5 text-crit-ink">
              <Icon name="ban" size={13} className="mt-px flex-none" />
              {error}
            </p>
          )}
        </div>
        {!readOnly && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="btn"
              disabled={busy !== null}
              title={security ? t('ee.companyApprovals.parts.refuseHelp') : t('newParts.card.refuseHelp')}
              onClick={() => onDecide(REFUSE_ALL)}
            >
              <Icon name="ban" size={14} />
              {busy === 'refuse' ? t('newParts.card.refusing') : t('newParts.card.refuse')}
            </button>
            {whole && (
              <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => onDecide(approveShown(card))}>
                <Icon name="check" size={14} />
                {busy === 'approve' ? t('newParts.card.approving') : several ? t('newParts.card.approveAll') : t('newParts.card.approve')}
              </button>
            )}
          </div>
        )}
      </footer>
    </article>
  )
}

/** What is under way: a decision or an opening of one card. */
interface Busy {
  id: string
  action: 'approve' | 'refuse' | 'open'
}

/** What a card's buttons say of what is under way: its own action, another card's (`other`), or nothing. */
function busyOf(busy: Busy | null, card: string): Busy['action'] | 'other' | null {
  if (busy === null) return null
  return busy.id === card ? busy.action : 'other'
}

/** The cards that wait for you, as the page reads them: as it opens, after each decision and at most every 30 seconds
 * while it is in sight (each read runs every detector on what it lists, so never more often). */
export function useCompanyNewParts(): AsyncState<{ cards: DeciderCard[] }> {
  return usePolled(true, 'ee.approvals.new-parts', (signal) => approvalsApi.newParts(signal))
}

/** Whether the cards are not this person's to see: answered 403 (an administrator who controls no key and is not of
 * the security team). Then the page shows nothing of them. */
export function notOurs(list: Pick<AsyncState<unknown>, 'error'>): boolean {
  return list.error instanceof ApiError && list.error.status === 403
}

/**
 * The cards that wait for you (`list`: `useCompanyNewParts`), the values you opened (kept until the card leaves the
 * list), and the decisions. A card is decided only once the list has shown DECIDE_AFTER_MS as it is. `quiet`: the page
 * says nothing waits already, so no card's absence is said again here.
 */
export function CompanyNewParts({ list, quiet = false }: { list: AsyncState<{ cards: DeciderCard[] }>; quiet?: boolean }) {
  const { t } = useTranslation()
  const toast = useToast()
  const readOnly = useEnterpriseReadOnly()
  const { reload: reloadMe } = useMe()
  const [opened, setOpened] = useState<Record<string, DeciderCard>>({})
  const [busy, setBusy] = useState<Busy | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [signIn, setSignIn] = useState<string | null>(null)
  const [approvedRound, setApprovedRound] = useState(0)
  const cards = list.data?.cards ?? []
  const order = cards.map((card) => card.id).join(' ')
  const shownAt = useRef(0)
  useEffect(() => {
    shownAt.current = performance.now()
  }, [order])
  // A card that left the list leaves what was opened of it.
  useEffect(() => {
    const listed = new Set(order.split(' '))
    setOpened((all) => Object.fromEntries(Object.entries(all).filter(([id]) => listed.has(id))))
  }, [order])
  const { reload } = list

  const said = (error: unknown) => {
    const answer = partsAnswer(error)
    if (answer?.reread) reloadMe() // a trial ended meanwhile: the page turns read-only
    return answer ? t(answer.key) : errorText(t, error)
  }

  const open = async (card: DeciderCard) => {
    if (busy) return
    setBusy({ id: card.id, action: 'open' })
    setSignIn(null)
    setErrors(({ [card.id]: _gone, ...rest }) => rest)
    try {
      const values = await approvalsApi.newPartValues(card.id)
      setOpened((all) => ({ ...all, [card.id]: values }))
    } catch (error) {
      if (companySignInNeeded(error)) setSignIn(card.id)
      else if (partsAnswer(error)?.ended) {
        toast.show(said(error), 'info')
        reload()
      } else setErrors((all) => ({ ...all, [card.id]: said(error) }))
    } finally {
      setBusy(null)
    }
  }

  const decide = async (card: DeciderCard, decision: PartsDecision) => {
    if (busy || performance.now() - shownAt.current < DECIDE_AFTER_MS) return
    setBusy({ id: card.id, action: decision.action })
    setErrors(({ [card.id]: _gone, ...rest }) => rest)
    try {
      const result = await approvalsApi.decideNewPart(card.id, decision)
      if (decision.action === 'refuse') toast.show(t('ee.companyApprovals.parts.refused'), 'info')
      else if (result.state === 'approved' && decision.any_text?.length) toast.show(t('ee.companyApprovals.parts.approvedAnyText'))
      else if (result.state === 'approved') toast.show(t('ee.companyApprovals.parts.approved'))
      else if (result.state === 'partly') toast.show(t('newParts.decided.partly'))
      else toast.show(t('newParts.decided.nothingApproved'), 'info')
      setApprovedRound((round) => round + 1)
    } catch (error) {
      if (companySignInNeeded(error)) setSignIn(card.id)
      else if (partsAnswer(error)?.ended) toast.show(said(error), 'info')
      else setErrors((all) => ({ ...all, [card.id]: said(error) }))
    } finally {
      setBusy(null)
      reload()
    }
  }

  let body
  if (!list.data) body = list.error ? <ErrorState error={list.error} onRetry={reload} /> : <Loading />
  else if (cards.length === 0 && quiet) body = null // the page says nothing waits already
  else if (cards.length === 0) {
    body = (
      <div className="panel">
        <EmptyState icon="shield" title={t('ee.companyApprovals.parts.empty.title')}>
          {t('ee.companyApprovals.parts.empty.body')}
        </EmptyState>
      </div>
    )
  } else {
    body = (
      <div className="grid gap-4" role="list" aria-label={t('ee.companyApprovals.parts.label')}>
        {cards.map((card) => {
          const values = opened[card.id]
          const shown = values ? withValues(card, values) : card
          const mine = busyOf(busy, card.id)
          return (
            <div role="listitem" key={card.id}>
              <CompanyPartsCard
                card={shown}
                busy={mine}
                error={errors[card.id] ?? null}
                signIn={signIn === card.id}
                readOnly={readOnly}
                onOpen={() => void open(card)}
                onDecide={(decision) => void decide(card, decision)}
              />
            </div>
          )
        })}
      </div>
    )
  }
  return (
    <section aria-labelledby="company-new-parts" className="mb-6" data-company-new-parts>
      <h2 id="company-new-parts" className="text-title font-semibold text-ink">
        {t('ee.companyApprovals.parts.title')}
      </h2>
      <p className="mt-1 mb-3 max-w-[80ch] text-ui text-ink-2">{t('ee.companyApprovals.parts.help')}</p>
      {list.data && list.error !== undefined && (
        <p role="status" className="mb-3 text-meta text-crit-ink">
          {errorText(t, list.error)}
        </p>
      )}
      {body}
      <CompanyApprovedParts round={approvedRound} />
    </section>
  )
}

const SCOPE_OF: Record<CompanyApproval['scope_kind'], string> = {
  company: tk('ee.companyApprovals.parts.forEveryone'),
  identity: tk('ee.companyApprovals.parts.forPerson'),
  key: tk('ee.companyApprovals.parts.forKey'),
}

/** What is under way on one of the security team's approvals. */
export interface ApprovedBusy {
  id: string
  action: 'revoke' | 'renew'
}

const REVOKE: ApprovedBusy['action'] = 'revoke'
const RENEW: ApprovedBusy['action'] = 'renew'

/**
 * The security team's approvals, newest first, each revoked for everyone while it could let something through, and
 * renewed for 90 days while it is in use and the company's cards go to the security team (`renewable`, as the list
 * says). Those in use that end within 7 days of `now` (milliseconds since the epoch), where they can be renewed, are
 * counted above the list and marked on their rows, as exceptions that end soon are.
 */
export function CompanyApprovedList({
  items,
  busy,
  readOnly,
  renewable,
  now,
  onRevoke,
  onRenew,
}: {
  items: readonly CompanyApproval[]
  busy: ApprovedBusy | null
  readOnly: boolean
  renewable: boolean
  now: number
  onRevoke: (id: string) => void
  onRenew: (id: string) => void
}) {
  const { t } = useTranslation()
  if (items.length === 0) return <p className="px-4 py-3 text-ui text-ink-3">{t('approvedParts.empty')}</p>
  const soon = !readOnly && renewable ? endingSoon(items.filter((item) => item.renewable), now) : []
  const endsSoon = new Set(soon.map((item) => item.id))
  const label = (item: CompanyApproval, action: ApprovedBusy['action'], idle: string, working: string) =>
    busy?.id === item.id && busy.action === action ? working : idle
  return (
    <div className="overflow-x-auto">
      {soon.length > 0 && (
        <p role="status" className="flex items-start gap-2 border-b border-line bg-warn/12 px-4 py-2 text-ui text-ink" data-ending-soon>
          <StatusGlyph status="warn" size={16} />
          <span>{t('ee.companyApprovals.parts.endingSoon', { count: soon.length })}</span>
        </p>
      )}
      <table className="data-table w-full">
        <thead>
          <tr>
            <th scope="col">{t('exceptions.columns.what')}</th>
            <th scope="col">{t('exceptions.columns.where')}</th>
            <th scope="col">{t('exceptions.columns.who')}</th>
            <th scope="col">{t('exceptions.columns.state')}</th>
            <th scope="col">
              <span className="sr-only">{t('approvedParts.actions')}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const can = readOnly ? { revoke: false, renew: false } : companyApprovalActions(item, renewable)
            return (
              <tr key={item.id}>
                <td className="min-w-[200px]">
                  <span className="block text-ui font-medium text-ink first-letter:uppercase">{t(PART_KIND_LABEL[item.kind])}</span>
                  {item.place !== null && <code className="mono block text-meta break-all text-ink-2">{item.place}</code>}
                  {item.any_text && <AnyText />}
                </td>
                <td className="min-w-[160px]">
                  <span className="mono text-ink">{item.destination}</span>
                  <span className="block text-meta text-ink-3">{profileWords(t, item.profile_label)}</span>
                  <span className="block mono text-meta text-ink-3">{item.id}</span>
                </td>
                <td className="min-w-[160px] text-ink-2">
                  {t(SCOPE_OF[item.scope_kind], { name: item.owner_name ?? item.owner ?? '' })}
                  {item.refused_by > 0 && (
                    <span className="block text-meta text-ink-3">{t('ee.companyApprovals.parts.refusedBy', { count: item.refused_by })}</span>
                  )}
                </td>
                <td className="min-w-[170px]">
                  <StateCell item={item} />
                  {endsSoon.has(item.id) && (
                    <span className="mt-1 flex items-center gap-1.5 text-meta text-ink-2" data-ends-soon>
                      <StatusGlyph status="warn" size={13} />
                      {t('ee.companyApprovals.parts.endsSoon')}
                    </span>
                  )}
                </td>
                <td className="whitespace-nowrap text-right">
                  <span className="inline-flex flex-wrap justify-end gap-2">
                    {can.revoke && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy !== null}
                        aria-label={t('approvedParts.revokeOne', { id: item.id })}
                        title={t('ee.companyApprovals.parts.revokeHelp')}
                        onClick={() => onRevoke(item.id)}
                      >
                        <Icon name="x" size={13} />
                        {label(item, REVOKE, t('approvedParts.revoke'), t('approvedParts.revoking'))}
                      </button>
                    )}
                    {can.renew && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy !== null}
                        aria-label={t('approvedParts.renewOne', { id: item.id })}
                        title={t('ee.companyApprovals.parts.renewHelp')}
                        onClick={() => onRenew(item.id)}
                      >
                        <Icon name="refresh" size={13} />
                        {label(item, RENEW, t('approvedParts.renew'), t('approvedParts.renewing'))}
                      </button>
                    )}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** The security team's approvals (`round`: read again after each decision here); none shown to whoever is not of it.
 * Those that end within 7 days are counted from when the list was read (`read`), so that a page left open marks a row
 * entering its last 7 days at its next read. */
export function CompanyApprovedParts({ round }: { round: number }) {
  const { t } = useTranslation()
  const fmt = useFormat()
  const toast = useToast()
  const readOnly = useEnterpriseReadOnly()
  const approved = usePolled(true, 'ee.approvals.new-parts.approved', async (signal) => ({
    ...(await approvalsApi.companyApproved(signal)),
    read: Date.now(),
  }))
  const [busy, setBusy] = useState<ApprovedBusy | null>(null)
  const { reload } = approved
  const first = useRef(true)
  useEffect(() => {
    if (first.current) {
      first.current = false
      return
    }
    reload()
  }, [round, reload])
  // A key's controller, not of the security team, is answered 403: the section is the security team's alone.
  if (notOurs(approved)) return null

  const revoke = async (id: string) => {
    if (busy) return
    setBusy({ id, action: REVOKE })
    try {
      await approvalsApi.revokeCompanyApproval(id)
      toast.show(t('ee.companyApprovals.parts.revoked'))
    } catch (error) {
      const answer = partsAnswer(error)
      toast.show(answer ? t(answer.key) : errorText(t, error), 'fail')
    } finally {
      setBusy(null)
      reload()
    }
  }

  // Renewed for 90 days from now, for everyone it applies to; one that changed meanwhile is shown as it is now.
  const renew = async (id: string) => {
    if (busy) return
    setBusy({ id, action: RENEW })
    try {
      const renewed = await approvalsApi.renewCompanyApproval(id)
      toast.show(t('approvedParts.renewed', { date: fmt.date(Date.parse(renewed.ends) / 1000) }))
    } catch (error) {
      const answer = renewAnswer(error)
      toast.show(answer ? t(answer.key) : errorText(t, error), answer?.tone ?? 'fail')
    } finally {
      setBusy(null)
      reload()
    }
  }

  let body
  if (!approved.data) body = approved.error ? <ErrorState error={approved.error} onRetry={reload} /> : <Loading />
  else {
    body = (
      <CompanyApprovedList
        items={approved.data.approved}
        busy={busy}
        readOnly={readOnly}
        renewable={approved.data.renewable}
        now={approved.data.read}
        onRevoke={(id) => void revoke(id)}
        onRenew={(id) => void renew(id)}
      />
    )
  }
  return (
    <section aria-labelledby="company-approved-parts" className="panel mt-4" data-company-approved>
      <h3 id="company-approved-parts" className="border-b border-line px-4 py-2.5 text-title font-semibold text-ink">
        {t('ee.companyApprovals.parts.approvedTitle')}
      </h3>
      <p className="border-b border-line px-4 py-2 text-meta text-ink-2">{t('ee.companyApprovals.parts.approvedHelp')}</p>
      {body}
    </section>
  )
}
