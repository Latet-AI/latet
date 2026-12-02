// Approvals' New in requests (0.16.0, notes/unknown-values-design.md §3, §7): the cards of what requests carried that
// Latet does not know yet, and the refused parts that last. Each card says what one request carried, part by part:
// its kind, its place, what was sent (a value as it was, an ID's or a cache key's shape in words, or what it is when
// nothing is shown), and how many people and requests met it. You approve it whole or part by part, or refuse it; a new
// field holding a text can be approved for any text there (§4a), so that a value that changes with each request waits
// no more; a card that waits for someone else (your security team, the administration) shows no decision. Values and
// names are text on the page, never in a tooltip or an accessibility name.

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError, api } from '../api/client'
import type { CardView, PartView, RefusedView } from '../api/types'
import { useApprovals } from '../lib/approvals-context'
import { DECIDE_AFTER_MS } from '../lib/approvalsView'
import { formatRelative } from '../lib/format'
import {
  agentWords,
  approveAllOf,
  approvingAnyText,
  offersAnyText,
  PART_KIND_LABEL,
  partShown,
  profileWords,
  shapeWords,
  type NewPartsState,
} from '../lib/newParts'
import { useFormat } from '../lib/useFormat'
import { tk } from '../i18n'
import { Icon } from './Icon'
import { useToast } from './Toast'
import { EmptyState, ErrorState, errorText, InlineCodeText, Loading } from './ui'

/** What a card's decision is: the card whole, or the parts of those indices alone; of the parts approved, those
 * approved for any text at their place (`any_text`). */
export interface CardDecision {
  action: 'approve' | 'refuse'
  parts?: number[]
  any_text?: number[]
}

const REFUSE_ALL: CardDecision = { action: 'refuse' }
/** One part approved alone: the card ends, its other parts wait again at their next request. */
const approvingPart = (index: number): CardDecision => ({ action: 'approve', parts: [index] })

const WAITING_FOR: Record<Exclude<CardView['waiting_for'], 'you'>, string> = {
  security: tk('newParts.card.waitingSecurity'),
  administration: tk('newParts.card.waitingAdministration'),
  controllers: tk('newParts.card.waitingControllers'),
}

/** What a part is and what was sent of it, as a card and the approvals list say it. A place that is null is not
 * shown: a new field on a company card whose values are not opened (Latet Enterprise), whose place can be names the
 * client chose. */
export function PartWhat({
  part,
}: {
  part: Pick<PartView, 'kind' | 'holder' | 'shown'> & { place: string | null } & Partial<Pick<PartView, 'leaf' | 'length' | 'example'>>
}) {
  const { t } = useTranslation()
  const shown = partShown({ kind: part.kind, shown: part.shown, leaf: part.leaf ?? 'string', length: part.length ?? null })
  return (
    <div className="min-w-0 space-y-1">
      <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-ui font-medium text-ink first-letter:uppercase">{t(PART_KIND_LABEL[part.kind])}</span>
        {part.place !== null && <code className="mono text-meta break-all text-ink-2">{part.place}</code>}
        {part.holder && <span className="tag mono">{part.holder}</span>}
      </p>
      {shown.kind === 'value' && (
        <p>
          <code className="mono rounded-xs bg-wash-2 px-1 py-px text-ui break-all text-ink">{shown.value}</code>
        </p>
      )}
      {shown.kind === 'shape' && (
        <p className="text-ui text-ink">
          <InlineCodeText text={shapeWords(t, shown.shape)} />
          {part.example && (
            <span className="text-meta text-ink-3">
              {' · '}
              {t('newParts.shown.example')} <code className="mono text-ink-2">{part.example}</code>
            </span>
          )}
        </p>
      )}
      {shown.kind === 'text' && <p className="text-ui text-ink-2">{t('newParts.shown.text', { count: shown.length })}</p>}
      {shown.kind === 'number' && <p className="text-ui text-ink-2">{t('newParts.shown.number')}</p>}
    </div>
  )
}

function PartRow({
  part,
  shared,
  onApprove,
  onApproveAnyText,
  busy,
}: {
  part: PartView
  /** The card is many people's (your company's): a part only one person met is marked so. */
  shared: boolean
  /** Approves this part alone (a card of several parts, decided by you); undefined: no button. */
  onApprove: (() => void) | undefined
  /** Approves any text at this part's place (a new field holding a text, decided by you); undefined: no button. */
  onApproveAnyText: (() => void) | undefined
  busy: boolean
}) {
  const { t } = useTranslation()
  const met = t('newParts.met', { people: t('newParts.people', { count: part.people }), requests: t('newParts.requests', { count: part.requests }) })
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-2 px-3 py-2.5">
      <div className="min-w-0 flex-1 space-y-1">
        <PartWhat part={part} />
        <p className="flex flex-wrap items-center gap-2 text-meta text-ink-3">
          <span>{met}</span>
          {shared && part.alone && (
            <span className="tag border-warn/60 bg-warn/12 text-ink" data-alone>
              {t('newParts.alone')}
            </span>
          )}
        </p>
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

/** One card. `busy`: a decision of this card under way (its words), or of another (`other`: nothing can be clicked). */
export function NewPartsCard({
  card,
  busy,
  error,
  onDecide,
}: {
  card: CardView
  busy: 'approve' | 'refuse' | 'other' | null
  error: string | null
  onDecide: (decision: CardDecision) => void
}) {
  const { t } = useTranslation()
  const fmt = useFormat()
  const waitingFor = card.waiting_for
  const mine = waitingFor === 'you'
  const several = card.parts.length > 1
  const anyText = mine && card.parts.some(offersAnyText)
  const opened = Date.parse(card.opened) / 1000
  // When the card was drawn: its time is said from then (the cards are read again every 30 seconds at most).
  const [now] = useState(() => Date.now() / 1000)
  const titleId = `new-parts-${card.id}`
  return (
    <article className="panel overflow-hidden" aria-labelledby={titleId} data-new-parts-card={card.id}>
      <header className="border-b border-line px-3 py-2.5">
        <h3 id={titleId} className="text-ui font-semibold text-ink">
          {t('newParts.card.title', { agent: agentWords(t, card.label), count: card.parts.length })}
        </h3>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-meta text-ink-3">
          <span className="mono text-ink-2">{card.destination}</span>
          <span className="text-ink-2">{profileWords(t, card.profile_label)}</span>
          <span className="tabular-nums">{t('approvals.arrived', { time: formatRelative(fmt.locale, Math.min(opened, now), now) })}</span>
        </p>
      </header>
      <ul className="divide-y divide-line">
        {card.parts.map((part) => (
          <PartRow
            key={part.index}
            part={part}
            shared={card.scope_kind === 'company'}
            busy={busy !== null}
            onApprove={mine && several ? () => onDecide(approvingPart(part.index)) : undefined}
            onApproveAnyText={mine && offersAnyText(part) ? () => onDecide(approvingAnyText(part.index)) : undefined}
          />
        ))}
      </ul>
      {card.others > 0 && <p className="border-t border-line px-3 py-2 text-meta text-ink-2">{t('newParts.card.others', { count: card.others })}</p>}
      <footer className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line bg-surface px-3 py-2.5">
        {waitingFor === 'you' ? (
          <>
            <div className="min-w-[12rem] flex-1 space-y-1 text-meta text-ink-2">
              {several && <p>{t('newParts.card.partlyHelp')}</p>}
              {anyText && <p data-any-text-help>{t('newParts.card.anyTextHelp')}</p>}
              {error && (
                <p role="alert" className="flex items-start gap-1.5 text-crit-ink">
                  <Icon name="ban" size={13} className="mt-px flex-none" />
                  {error}
                </p>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn" disabled={busy !== null} title={t('newParts.card.refuseHelp')} onClick={() => onDecide(REFUSE_ALL)}>
                <Icon name="ban" size={14} />
                {busy === 'refuse' ? t('newParts.card.refusing') : t('newParts.card.refuse')}
              </button>
              <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => onDecide(approveAllOf(card))}>
                <Icon name="check" size={14} />
                {busy === 'approve' ? t('newParts.card.approving') : several ? t('newParts.card.approveAll') : t('newParts.card.approve')}
              </button>
            </div>
          </>
        ) : (
          <p className="flex items-center gap-2 text-ui text-ink" data-waiting-for={waitingFor}>
            <Icon name="pause" size={14} className="text-warn" />
            {t(WAITING_FOR[waitingFor])}
          </p>
        )}
      </footer>
    </article>
  )
}

// Who refused it, as each record says (on a server, whom the list's cards go to), and until when.
const REFUSED_UNTIL: Record<RefusedView['refused_by'], string> = {
  you: tk('newParts.refused.until'),
  security: tk('newParts.refused.untilSecurity'),
  administration: tk('newParts.refused.untilAdministration'),
  controllers: tk('newParts.refused.untilControllers'),
}

/** The refused parts that last: who refused them and until when, and asked about again once. */
function RefusedParts({ items, busy, onAskAgain }: { items: readonly RefusedView[]; busy: string | null; onAskAgain: (id: string) => void }) {
  const { t } = useTranslation()
  const fmt = useFormat()
  if (items.length === 0) return null
  // Your own refusals, or (on a server) another's: your security team's, the administration's, a key's controllers'.
  const yours = items.every((record) => (record.refused_by ?? 'you') === 'you')
  return (
    <section aria-labelledby="refused-parts-title" className="mt-6">
      <h2 id="refused-parts-title" className="text-title font-semibold text-ink">
        {t('newParts.refused.title')}
      </h2>
      <p className="mt-1 mb-3 max-w-[80ch] text-ui text-ink-2">{yours ? t('newParts.refused.help') : t('newParts.refused.helpOthers')}</p>
      <ul className="panel divide-y divide-line" data-refused-parts>
        {items.map((record) => (
          <li key={record.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-3 py-2.5">
            <div className="min-w-0 flex-1 space-y-1">
              <PartWhat part={record} />
              <p className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-meta text-ink-3">
                <span className="mono text-ink-2">{record.destination}</span>
                <span className="text-ink-2">{profileWords(t, record.profile_label)}</span>
                <span>{t(REFUSED_UNTIL[record.refused_by ?? 'you'], { date: fmt.date(Date.parse(record.until) / 1000) })}</span>
              </p>
            </div>
            {record.asked_again ? (
              <p className="text-meta text-ink-2">{t('newParts.refused.asked')}</p>
            ) : (
              <button type="button" className="btn btn-sm" disabled={busy !== null} onClick={() => onAskAgain(record.id)}>
                <Icon name="refresh" size={13} />
                {busy === record.id ? t('newParts.refused.asking') : t('newParts.refused.askAgain')}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

/** A decision or a question under way: of a card (`approve`, `refuse`) or of a refused part (`ask`). */
export interface NewPartsBusy {
  id: string
  action: 'approve' | 'refuse' | 'ask'
}

/** The cards that wait, or the words for none, then the refused parts that last. */
export function NewPartsList({
  cards,
  refused,
  busy,
  errors,
  onDecide,
  onAskAgain,
}: {
  cards: readonly CardView[]
  refused: readonly RefusedView[]
  busy: NewPartsBusy | null
  errors: Readonly<Record<string, string>>
  onDecide: (card: CardView, decision: CardDecision) => void
  onAskAgain: (id: string) => void
}) {
  const { t } = useTranslation()
  const cardBusy = (card: CardView) =>
    busy === null ? null : busy.id === card.id && busy.action !== 'ask' ? busy.action : 'other'
  return (
    <>
      {cards.length === 0 ? (
        <div className="panel">
          <EmptyState icon="shield" title={t('newParts.empty.title')}>
            {t('newParts.empty.body')}
          </EmptyState>
        </div>
      ) : (
        <div className="grid gap-4" role="list" aria-label={t('newParts.label')}>
          {cards.map((card) => (
            <div role="listitem" key={card.id}>
              <NewPartsCard card={card} busy={cardBusy(card)} error={errors[card.id] ?? null} onDecide={(decision) => onDecide(card, decision)} />
            </div>
          ))}
        </div>
      )}
      <RefusedParts items={refused} busy={busy?.action === 'ask' ? busy.id : busy ? '' : null} onAskAgain={onAskAgain} />
    </>
  )
}

/** The code of a refusal of the daemon's (`403 {code: "not-yours"}`, `409 {code: "stale"}`), or null. */
function codeOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || typeof error.body !== 'object' || error.body === null) return null
  const code = (error.body as { code?: unknown }).code
  return typeof code === 'string' ? code : null
}

/**
 * The tab's panel: the cards and refused parts the page read (`state`, which it reads again after each decision), and
 * the decisions. A card is decided only once the list has shown DECIDE_AFTER_MS as it is, so that the second click of a
 * double click does not decide the card that moves up under it.
 */
export function NewPartsPanel({ state }: { state: NewPartsState }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [busy, setBusy] = useState<NewPartsBusy | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const shownAt = useRef(0)
  const order = state.cards.map((card) => card.id).join(' ')
  useEffect(() => {
    shownAt.current = performance.now()
  }, [order])
  const { reload, drop, asked } = state
  const { reloadCards } = useApprovals()

  const decide = async (card: CardView, decision: CardDecision) => {
    if (busy || performance.now() - shownAt.current < DECIDE_AFTER_MS) return
    setBusy({ id: card.id, action: decision.action })
    setErrors(({ [card.id]: _gone, ...rest }) => rest)
    try {
      const result = await api.decideCard(card.id, decision.action, decision.parts, decision.any_text)
      drop(card.id)
      if (decision.action === 'refuse') toast.show(t('newParts.decided.refused'), 'info')
      else if (result.state === 'approved' && decision.any_text?.length) toast.show(t('newParts.decided.anyText'))
      else if (result.state === 'approved') toast.show(t('newParts.decided.approved'))
      else if (result.state === 'partly') toast.show(t('newParts.decided.partly'))
      else toast.show(t('newParts.decided.nothingApproved'), 'info')
    } catch (error) {
      const code = codeOf(error)
      if (code === 'stale' || code === 'not-yours') {
        drop(card.id)
        toast.show(code === 'stale' ? t('newParts.errors.stale') : t('newParts.errors.notYours'), 'info')
      } else {
        setErrors((all) => ({ ...all, [card.id]: code === 'full' ? t('newParts.errors.full') : errorText(t, error) }))
      }
    } finally {
      setBusy(null)
      reload()
      reloadCards()
    }
  }

  const askAgain = async (id: string) => {
    if (busy) return
    setBusy({ id, action: 'ask' })
    try {
      await api.askAgain(id)
      asked(id)
      toast.show(t('newParts.decided.askedAgain'))
    } catch (error) {
      toast.show(codeOf(error) === 'already-asked' ? t('newParts.errors.asked') : errorText(t, error), 'info')
    } finally {
      setBusy(null)
      reload()
    }
  }

  if (!state.settled) {
    return (
      <div className="panel">
        <Loading />
      </div>
    )
  }
  // The first read failed: nothing is known of the cards, so nothing is said of them (never "Nothing new waits").
  if (!state.loaded) return <ErrorState error={state.error} onRetry={reload} />
  return (
    <div>
      {state.error !== undefined && (
        <p role="status" className="mb-3 text-meta text-crit-ink">
          {errorText(t, state.error)}
        </p>
      )}
      <NewPartsList
        cards={state.cards}
        refused={state.refused}
        busy={busy}
        errors={errors}
        onDecide={(card, decision) => void decide(card, decision)}
        onAskAgain={(id) => void askAgain(id)}
      />
    </div>
  )
}
