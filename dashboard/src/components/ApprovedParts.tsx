// The approved new values, on Protected agents (0.16.0, notes/unknown-values-design.md §4 to §6): each approval made
// from a card, yours and your company's, with what it lets through (its kind and place, its value only where your own
// requests met it, or any text at a new field's place, §4a), on which destination's request profile, who approved it,
// and its state now. Yours can be revoked (at once) or renewed for 90 days, when you approved it; your company's can be
// refused for you alone. An approval is never written into your settings.

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError, api } from '../api/client'
import type { ApprovedState, ApprovedView } from '../api/types'
import { tk } from '../i18n'
import { approvedActions, profileWords } from '../lib/newParts'
import { useAsync } from '../lib/useAsync'
import { useFormat } from '../lib/useFormat'
import { DocsSectionLink } from './DocsLinks'
import { Icon, StatusGlyph } from './Icon'
import { PartWhat } from './NewPartsCard'
import { useToast } from './Toast'
import { EmptyState, ErrorState, errorText, Loading } from './ui'

const STATE_LABEL: Record<ApprovedState, string> = {
  active: tk('approvedParts.state.active'),
  suspended: tk('approvedParts.state.suspended'),
  declared: tk('approvedParts.state.declared'),
  revoked: tk('approvedParts.state.revoked'),
  ended: tk('approvedParts.state.ended'),
  'refused-for-you': tk('approvedParts.state.refused-for-you'),
}

const STATE_GLYPH: Record<ApprovedState, 'ok' | 'warn' | 'fail' | null> = {
  active: 'ok',
  suspended: 'fail',
  declared: 'ok',
  revoked: null,
  ended: 'warn',
  'refused-for-you': null,
}

const SCOPE: Record<ApprovedView['scope_kind'], string> = {
  identity: tk('approvedParts.scope.identity'),
  key: tk('approvedParts.scope.key'),
  company: tk('approvedParts.scope.company'),
}

const ISSUED_BY: Record<ApprovedView['issued_by'], string> = {
  you: tk('approvedParts.issuedBy.you'),
  security: tk('approvedParts.issuedBy.security'),
  administration: tk('approvedParts.issuedBy.administration'),
  controllers: tk('approvedParts.issuedBy.controllers'),
}

/** What is under way on one approval. */
interface Busy {
  id: string
  action: 'revoke' | 'renew' | 'refuse'
}

const REVOKE: Busy['action'] = 'revoke'
const RENEW: Busy['action'] = 'renew'
const REFUSE: Busy['action'] = 'refuse'

/** An approval's state now, with its end where the state names it (Company approvals' list says it the same way). */
export function StateCell({ item }: { item: Pick<ApprovedView, 'state' | 'ends'> }) {
  const { t } = useTranslation()
  const fmt = useFormat()
  const glyph = STATE_GLYPH[item.state]
  return (
    <span className="flex items-start gap-1.5" data-state={item.state}>
      <span className="mt-0.5">
        {glyph ? <StatusGlyph status={glyph} size={14} /> : <Icon name="minus" size={14} className="text-ink-3" />}
      </span>
      <span className="font-medium text-ink">{t(STATE_LABEL[item.state], { date: fmt.date(Date.parse(item.ends) / 1000) })}</span>
    </span>
  )
}

/** What an approval of any text lets through at its place (it keeps no value), as both lists of approvals say it. */
export function AnyText() {
  const { t } = useTranslation()
  return (
    <p className="mt-1 text-ui text-ink-2" data-any-text>
      {t('approvedParts.anyText')}
    </p>
  )
}

/** The list; each button acts on its row alone. */
export function ApprovedPartsList({
  items,
  busy,
  onRevoke,
  onRenew,
  onRefuse,
}: {
  items: readonly ApprovedView[]
  busy: Busy | null
  onRevoke: (id: string) => void
  onRenew: (id: string) => void
  onRefuse: (id: string) => void
}) {
  const { t } = useTranslation()
  if (items.length === 0) {
    return (
      <div className="panel">
        <EmptyState icon="shield" title={t('approvedParts.empty')} />
      </div>
    )
  }
  const label = (item: ApprovedView, action: Busy['action'], idle: string, working: string) =>
    busy?.id === item.id && busy.action === action ? working : idle
  return (
    <div className="panel overflow-x-auto">
      <table className="data-table">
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
            const can = approvedActions(item)
            return (
              <tr key={item.id}>
                <td className="min-w-[240px]">
                  <PartWhat part={item} />
                  {item.any_text && <AnyText />}
                </td>
                <td className="min-w-[160px]">
                  <span className="mono text-ink">{item.destination}</span>
                  <span className="block text-meta text-ink-3">{profileWords(t, item.profile_label)}</span>
                  <span className="block mono text-meta text-ink-3">{item.id}</span>
                </td>
                <td className="min-w-[160px] text-ink-2">
                  {t(SCOPE[item.scope_kind])}
                  <span className="block text-meta text-ink-3">{t(ISSUED_BY[item.issued_by])}</span>
                </td>
                <td className="min-w-[170px]">
                  <StateCell item={item} />
                </td>
                <td className="whitespace-nowrap text-right">
                  <span className="inline-flex flex-wrap justify-end gap-2">
                    {can.revoke && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy !== null}
                        aria-label={t('approvedParts.revokeOne', { id: item.id })}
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
                        title={t('approvedParts.renewHelp')}
                        onClick={() => onRenew(item.id)}
                      >
                        <Icon name="refresh" size={13} />
                        {label(item, RENEW, t('approvedParts.renew'), t('approvedParts.renewing'))}
                      </button>
                    )}
                    {can.refuseForMe && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy !== null}
                        aria-label={t('approvedParts.refuseOne', { id: item.id })}
                        onClick={() => onRefuse(item.id)}
                      >
                        <Icon name="ban" size={13} />
                        {label(item, REFUSE, t('approvedParts.refuseForMe'), t('approvedParts.refusing'))}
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

/** The section of Protected agents (`#approved`): the list, read again after each change. */
export function ApprovedPartsSection() {
  const { t } = useTranslation()
  const fmt = useFormat()
  const toast = useToast()
  const data = useAsync('approved-parts', (signal) => api.approvedParts(signal))
  const [busy, setBusy] = useState<Busy | null>(null)

  const act = async (id: string, action: Busy['action']) => {
    if (busy) return
    setBusy({ id, action })
    try {
      if (action === 'renew') {
        const renewed = await api.renewApprovedPart(id)
        toast.show(t('approvedParts.renewed', { date: fmt.date(Date.parse(renewed.ends) / 1000) }))
      } else {
        await api.revokeApprovedPart(id)
        toast.show(action === 'revoke' ? t('approvedParts.revoked') : t('approvedParts.refusedForYou'))
      }
    } catch (error) {
      // Someone else's, or gone meanwhile: the list read again says what it is now.
      const stale = error instanceof ApiError && (error.status === 409 || error.status === 404)
      toast.show(stale ? t('approvedParts.stale') : errorText(t, error), stale ? 'info' : 'fail')
    } finally {
      setBusy(null)
      data.reload()
    }
  }

  return (
    <section id="approved" aria-labelledby="approved-title" className="mt-8 scroll-mt-4">
      <div className="mb-1 flex items-center gap-1">
        <h2 id="approved-title" className="text-title font-semibold text-ink">
          {t('approvedParts.title')}
        </h2>
        <DocsSectionLink target="section.approvedParts" section={t('approvedParts.title')} />
      </div>
      <p className="mb-3 max-w-[80ch] text-ui text-ink-2">{t('approvedParts.help')}</p>
      {data.loading ? (
        <Loading />
      ) : !data.data ? (
        <ErrorState error={data.error} onRetry={data.reload} />
      ) : (
        <ApprovedPartsList
          items={data.data.approved}
          busy={busy}
          onRevoke={(id) => void act(id, REVOKE)}
          onRenew={(id) => void act(id, RENEW)}
          onRefuse={(id) => void act(id, REFUSE)}
        />
      )}
    </section>
  )
}
