import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api } from '../../api/client'
import type { AutoModeReview, ExchangeDetail } from '../../api/types'
import { tk } from '../../i18n'
import {
  explainBlock,
  heldUnread,
  outboundTools,
  outboundValues,
  waitedForTeam,
  type BlockExplanation,
  type BlockKind,
  type OutboundValue,
  type PartsDecider,
  type PartsEnd,
  type PartsLimit,
} from '../../lib/blocks'
import { BLOCK_DOCS, LIVE_DOCS } from '../../lib/docsPlaces'
import { LEFTOVER_LABEL } from '../../lib/leftovers'
import { DocsWhyLink } from '../DocsLinks'
import { flagDetail, REVIEW_DETAIL_LABEL } from '../../lib/labels'
import { useFormat } from '../../lib/useFormat'
import { useDeploymentKey, useMe } from '../../lib/me'
import { savedChangePending } from '../../lib/refused'
import { Icon } from '../Icon'
import { ANCHORS } from '../rules'
import { useToast } from '../Toast'
import { errorText } from '../ui'
import { chooseValue } from '../ValueScope'

// Where in Rules each kind of block can be changed.
const RULES_AT: Partial<Record<BlockKind, string>> = {
  review: ANCHORS.identity,
  uninspected: ANCHORS.profile,
  imagesSetting: ANCHORS.profile,
  imagesMask: ANCHORS.profile,
  localReviewer: ANCHORS.reviewer,
  live: ANCHORS.live,
  held: ANCHORS.data,
}

// `unmarked`: what to do when the page cannot mark the values in the request (the history keeps no texts).
const COPY: Record<
  Exclude<BlockKind, 'live' | 'outbound' | 'newParts'>,
  { title: string; happened: string; meant: string; todo: string; unmarked?: string }
> = {
  review: {
    title: tk('exchange.why.review.title'),
    happened: tk('exchange.why.review.happened'),
    meant: tk('exchange.why.review.meant'),
    todo: tk('exchange.why.review.todo'),
  },
  history: {
    title: tk('exchange.why.history.title'),
    happened: tk('exchange.why.history.happened'),
    meant: tk('exchange.why.history.meant'),
    todo: tk('exchange.why.history.todo'),
  },
  plugin: {
    title: tk('exchange.why.plugin.title'),
    happened: tk('exchange.why.plugin.happened'),
    meant: tk('exchange.why.plugin.meant'),
    todo: tk('exchange.why.plugin.todo'),
    unmarked: tk('exchange.why.plugin.todoUnmarked'),
  },
  uninspected: {
    title: tk('exchange.why.uninspected.title'),
    happened: tk('exchange.why.uninspected.happened'),
    meant: tk('exchange.why.uninspected.meant'),
    todo: tk('exchange.why.uninspected.todo'),
  },
  imagesSetting: {
    title: tk('exchange.why.imagesSetting.title'),
    happened: tk('exchange.why.imagesSetting.happened'),
    meant: tk('exchange.why.imagesSetting.meant'),
    todo: tk('exchange.why.imagesSetting.todo'),
  },
  imagesMask: {
    title: tk('exchange.why.imagesMask.title'),
    happened: tk('exchange.why.imagesMask.happened'),
    meant: tk('exchange.why.imagesMask.meant'),
    todo: tk('exchange.why.imagesMask.todo'),
  },
  localReviewer: {
    title: tk('exchange.why.localReviewer.title'),
    happened: tk('exchange.why.localReviewer.happened'),
    meant: tk('exchange.why.localReviewer.meant'),
    todo: tk('exchange.why.localReviewer.todo'),
  },
  leak: {
    title: tk('exchange.why.leak.title'),
    happened: tk('exchange.why.leak.happened'),
    meant: tk('exchange.why.leak.meant'),
    todo: tk('exchange.why.leak.todo'),
    unmarked: tk('exchange.why.leak.todoUnmarked'),
  },
  toolInput: {
    title: tk('exchange.why.toolInput.title'),
    happened: tk('exchange.why.toolInput.happened'),
    meant: tk('exchange.why.toolInput.meant'),
    todo: tk('exchange.why.toolInput.todo'),
    unmarked: tk('exchange.why.toolInput.todoUnmarked'),
  },
  held: {
    title: tk('exchange.why.held.title'),
    happened: tk('exchange.why.held.happened'),
    meant: tk('exchange.why.held.meant'),
    todo: tk('exchange.why.held.todo'),
  },
  other: {
    title: tk('exchange.why.other.title'),
    happened: tk('exchange.why.other.happened'),
    meant: tk('exchange.why.other.meant'),
    todo: tk('exchange.why.other.todo'),
  },
}

// An answer the rule hold stopped because Latet could not read it, or a tool call of it, whole to check it: no fake was
// seen, so neither a tool call that holds one nor places to look at.
const HELD_UNREAD_COPY = {
  title: tk('exchange.why.heldUnread.title'),
  happened: tk('exchange.why.heldUnread.happened'),
  meant: tk('exchange.why.heldUnread.meant'),
  todo: tk('exchange.why.heldUnread.todo'),
}

// A text your company's security team approved, withheld as it left: masked then, it was not what they approved
// (Latet Enterprise). Theirs to decide always, whatever the reason names.
const CHANGED_COPY = {
  title: tk('exchange.why.live.changedTeam.title'),
  happened: tk('exchange.why.live.changedTeam.happened'),
  meant: tk('exchange.why.live.meant'),
  todo: tk('exchange.why.live.changedTeam.todo'),
}

const LIVE_COPY = {
  rejected: {
    title: tk('exchange.why.live.rejected.title'),
    happened: tk('exchange.why.live.rejected.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.rejected.todo'),
  },
  expired: {
    title: tk('exchange.why.live.expired.title'),
    happened: tk('exchange.why.live.expired.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.expired.todo'),
  },
  abandoned: {
    title: tk('exchange.why.live.abandoned.title'),
    happened: tk('exchange.why.live.abandoned.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.abandoned.todo'),
  },
  changed: CHANGED_COPY,
}

// A text that waited for your company's security team (Latet Enterprise): they stopped it, or it waited too long for
// them, or the agent gave it up while it waited for them.
const LIVE_TEAM_COPY = {
  rejected: {
    title: tk('exchange.why.live.rejectedTeam.title'),
    happened: tk('exchange.why.live.rejectedTeam.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.rejectedTeam.todo'),
  },
  expired: {
    title: tk('exchange.why.live.expiredTeam.title'),
    happened: tk('exchange.why.live.expiredTeam.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.expiredTeam.todo'),
  },
  abandoned: {
    title: tk('exchange.why.live.abandoned.title'),
    happened: tk('exchange.why.live.abandonedTeam.happened'),
    meant: tk('exchange.why.live.meant'),
    todo: tk('exchange.why.live.abandoned.todo'),
  },
  changed: CHANGED_COPY,
}

/** Why a request was stopped, in plain words: what happened, what it meant for you, what you can do. */
export function WhyBlocked({ detail }: { detail: ExchangeDetail }) {
  const why = explainBlock(detail)
  if (!why) return null
  if (why.kind === 'outbound') return <OutboundCard detail={detail} blocked />
  if (why.kind === 'newParts' && why.parts) return <PartsCard end={why.parts} by={why.partsBy} limit={why.partsLimit} />
  return <WhyCard why={why} leakTypes={[...new Set(detail.leaks.map((leak) => leak.type))]} />
}

const PARTS_COPY: Record<PartsEnd, { title: string; detail: string }> = {
  waiting: { title: tk('newParts.exchange.waiting'), detail: tk('newParts.exchange.waitingDetail') },
  refused: { title: tk('newParts.exchange.refused'), detail: tk('newParts.exchange.refusedDetail') },
  limit: { title: tk('newParts.exchange.limit'), detail: tk('newParts.exchange.limitDetail') },
}

// On a server, where someone else decides: whom it waits for, and who refused it.
const PARTS_WAITING_FOR: Record<PartsDecider, string> = {
  security: tk('newParts.card.waitingSecurity'),
  administration: tk('newParts.card.waitingAdministration'),
  controllers: tk('newParts.card.waitingControllers'),
}
const PARTS_REFUSED_BY: Record<PartsDecider, string> = {
  security: tk('newParts.exchange.refusedSecurity'),
  administration: tk('newParts.exchange.refusedAdministration'),
  controllers: tk('newParts.exchange.refusedControllers'),
}
// Too many wait for someone else: never "decide some", which is not the person's to do.
const PARTS_LIMIT_FOR: Record<PartsDecider, string> = {
  security: tk('newParts.exchange.limitSecurity'),
  administration: tk('newParts.exchange.limitAdministration'),
  controllers: tk('newParts.exchange.limitControllers'),
}
// No card opened past the hour's new cards, or for a request too large: lifted the same way whoever decides, and never
// by deciding some. The words not kept: each cause with what lifts it.
const PARTS_LIMIT_BY: Record<Exclude<PartsLimit, 'full'> | 'unknown', { title: string; detail: string }> = {
  hour: { title: tk('newParts.exchange.limitHour'), detail: tk('newParts.exchange.limitHourDetail') },
  request: { title: tk('newParts.exchange.limitRequest'), detail: tk('newParts.exchange.limitRequestDetail') },
  unknown: { title: tk('newParts.exchange.limitUnknown'), detail: tk('newParts.exchange.limitUnknownDetail') },
}

/** The words of what became of it: by who decides its card when it is not you (`by`), and why no card could be opened
 * for it (`limit`), both from its agent's words. */
export function partsCopy(end: PartsEnd, by: PartsDecider | null, limit: PartsLimit | null = null): { title: string; detail: string } {
  if (end === 'limit' && limit !== 'full') return PARTS_LIMIT_BY[limit ?? 'unknown']
  const copy = PARTS_COPY[end]
  if (by === null) return copy
  if (end === 'waiting') return { ...copy, title: PARTS_WAITING_FOR[by] }
  if (end === 'refused') return { title: PARTS_REFUSED_BY[by], detail: tk('newParts.exchange.refusedOthersDetail') }
  return { title: PARTS_LIMIT_FOR[by], detail: tk('newParts.exchange.limitOthersDetail') }
}

/**
 * What the exchange says first of a request that carried something Latet does not know yet: it waits for approval on
 * its card, you refused part of it, or no card could be opened for it. A refusal is said undated: the exchange names
 * none of its parts, so which refusal stopped it is not known here; Approvals lists each refused part with its day.
 */
export function PartsCard({
  end,
  by = null,
  limit = null,
}: {
  end: PartsEnd
  by?: PartsDecider | null
  limit?: PartsLimit | null
}) {
  const { t } = useTranslation()
  const copy = partsCopy(end, by, limit)
  const waiting = end === 'waiting'
  const title = t(copy.title)
  return (
    <section
      aria-labelledby="why-title"
      className={`max-w-[110ch] rounded-lg border p-4 ${waiting ? 'border-warn/60 bg-warn/10' : 'border-crit/50 bg-crit/6'}`}
      data-parts={end}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="why-title" className="flex items-center gap-2 text-title font-semibold text-ink">
          <Icon name={waiting ? 'pause' : 'ban'} className={waiting ? 'text-warn' : 'text-crit-ink'} />
          {title}
        </h2>
        <span className="text-ui">
          <DocsWhyLink target={BLOCK_DOCS.newParts} />
        </span>
      </div>
      <p className="mt-2 text-ui text-ink-2">{t(copy.detail)}</p>
      <Link to="/approvals#new" className="link mt-1.5 inline-block text-ui">
        {t('coverage.remedy.approvals')}
      </Link>
    </section>
  )
}

function WhyCard({ why, leakTypes }: { why: BlockExplanation; leakTypes: string[] }) {
  const { t } = useTranslation()
  const key = useDeploymentKey()
  const fmt = useFormat()
  const { me } = useMe()
  // The Live Reviewer's words by who it waited for: you, or your company's security team (its reason says; for a text
  // the agent gave up on, where your texts go now).
  const team = waitedForTeam(why, me?.edition?.approvals?.live_review === 'security')
  const live = team ? LIVE_TEAM_COPY : LIVE_COPY
  const copy =
    why.kind === 'live'
      ? live[why.live ?? 'rejected']
      : heldUnread(why)
        ? HELD_UNREAD_COPY
        : COPY[why.kind as Exclude<BlockKind, 'live' | 'outbound' | 'newParts'>]
  const values = {
    details: fmt.list(why.details.map((d) => t(REVIEW_DETAIL_LABEL[d]))),
    others: fmt.list(why.others),
    types: fmt.list(leakTypes),
    what: fmt.list(why.uninspected.map((d) => flagDetail({ key: 'uninspected', detail: d, raw: d }, t))),
    reason: why.given ?? t('common.none'),
    reasons: fmt.list(why.held.map((reason) => t(LEFTOVER_LABEL[reason]))),
  }
  // Values that stopped the request are marked in it, to click: Not sensitive is there. Without the texts, in Rules.
  const unmarked = !why.marked && 'unmarked' in copy ? copy.unmarked : undefined
  const anchor = unmarked ? ANCHORS.allow : RULES_AT[why.kind]
  return (
    <section aria-labelledby="why-title" className="max-w-[110ch] rounded-lg border border-crit/50 bg-crit/6 p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="why-title" className="flex items-center gap-2 text-title font-semibold text-ink">
          <Icon name="ban" className="text-crit-ink" />
          {t(copy.title, values)}
        </h2>
        <span className="text-ui">
          <DocsWhyLink target={why.kind === 'live' ? LIVE_DOCS[why.live ?? 'rejected'] : BLOCK_DOCS[why.kind as Exclude<BlockKind, 'live'>]} />
        </span>
      </div>
      <dl className="mt-3 grid gap-x-6 gap-y-3 text-ui sm:grid-cols-[170px_minmax(0,1fr)]">
        <Row label={t('exchange.why.happened')}>
          {why.kind === 'review' && why.details.length === 0 ? t('exchange.why.review.happenedOthers', values) : t(key(copy.happened), values)}
          {why.kind === 'review' && why.details.length > 0 && why.others.length > 0 && <> {t('exchange.why.review.alsoOthers', values)}</>}
        </Row>
        <Row label={t('exchange.why.meant')}>{t(key(copy.meant), values)}</Row>
        <Row label={t('exchange.why.todo')}>
          <p>{why.kind === 'review' && why.details.length === 0 ? t('exchange.why.review.todoOthers') : t(key(unmarked ?? copy.todo), values)}</p>
          {why.kind === 'review' && why.details.length > 0 && (
            <ChangeReview
              change={allowed(why)}
              label={t('exchange.why.review.allow', { details: values.details })}
              done={t('exchange.why.review.done', { details: values.details })}
            />
          )}
          {why.kind === 'review' && fakeNameHelps(why) && (
            <>
              <p className="mt-3">{t('exchange.why.review.surrogate')}</p>
              <ChangeReview
                change={FAKE_NAME}
                label={t('exchange.why.review.surrogateAllow')}
                done={t('exchange.why.review.surrogateDone')}
                note={t('exchange.why.review.surrogateNote')}
              />
            </>
          )}
          {anchor && (
            <Link to={`/rules#${anchor}`} className="link mt-1.5 inline-block text-meta">
              {t('exchange.why.inRules')}
            </Link>
          )}
        </Row>
      </dl>
      {why.given && (
        <details className="mt-3">
          <summary className="cursor-pointer text-meta text-ink-3">{t('exchange.why.given')}</summary>
          <blockquote className="mt-1 border-l-2 border-crit/60 pl-3 text-meta break-words text-ink-2">{why.given}</blockquote>
        </details>
      )}
    </section>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="font-medium text-ink">{label}</dt>
      <dd className="text-ink-2">{children}</dd>
    </>
  )
}

/** Every identity detail the review carried, let through. */
function allowed(why: BlockExplanation): Partial<AutoModeReview> {
  const out: Partial<AutoModeReview> = {}
  for (const detail of why.details) out[detail] = 'allow'
  return out
}

/** The reviewer is told the user name's surrogate, and your user folder in paths goes through. */
const FAKE_NAME: Partial<AutoModeReview> = { user_name: 'surrogate', paths: 'allow' }

/** A fake user name helps when the review carried your user name, and nothing else but your user folder. */
function fakeNameHelps(why: BlockExplanation): boolean {
  return why.details.includes('user_name') && why.details.every((d) => d === 'user_name' || d === 'paths')
}

/** Auto mode's reviewer: change what of your identity reaches it, from now on. */
function ChangeReview({ change, label, done, note }: { change: Partial<AutoModeReview>; label: string; done: string; note?: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const { reloadConfig } = useMe()
  const [state, setState] = useState<'idle' | 'busy' | 'done' | 'pending'>('idle')
  if (state === 'done') return <p className="mt-2 text-ink">{done}</p>
  if (state === 'pending') return <p className="mt-2 text-warn-ink">{t('errors.settingsSavedChangePending')}</p>
  const apply = async () => {
    setState('busy')
    try {
      await api.changeConfig((config) => ({ auto_mode_review: { ...config.auto_mode_review, ...change } }))
      setState('done')
    } catch (error) {
      toast.show(errorText(t, error), 'fail')
      const pending = savedChangePending(error)
      setState(pending ? 'pending' : 'idle')
      if (pending) reloadConfig()
    }
  }
  return (
    <>
      <button type="button" className="btn mt-2" disabled={state === 'busy'} onClick={() => void apply()}>
        <Icon name="check" size={14} />
        {label}
      </button>
      {note && <p className="mt-1 text-meta text-ink-3">{note}</p>}
    </>
  )
}

/** A connector's tool as people know it: "Gmail send_message", not its full name. */
function toolName(tool: string): string {
  return tool.replace(/^mcp__claude_ai_/, '').replaceAll('__', ' ')
}

/**
 * A tool that runs outside this computer and got (or would have got) a stand-in: stopped by the
 * Claude Code plugin before it ran (`blocked`), or run by the provider already.
 */
export function OutboundCard({ detail, blocked }: { detail: ExchangeDetail; blocked: boolean }) {
  const { t } = useTranslation()
  const key = useDeploymentKey()
  const fmt = useFormat()
  const values = outboundValues(detail.request.slots)
  const tools = fmt.list(outboundTools(detail.summary.flags).map(toolName))
  const types = fmt.list([...new Set(values.map((v) => v.type))])
  const vars = { tools, types: types || t('exchange.why.outbound.aValue') }
  const tone = blocked ? 'border-crit/50 bg-crit/6' : 'border-warn/60 bg-warn/10'
  return (
    <section aria-labelledby="why-title" className={`max-w-[110ch] rounded-lg border p-4 ${tone}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="why-title" className="flex items-center gap-2 text-title font-semibold text-ink">
          <Icon name={blocked ? 'ban' : 'external'} className={blocked ? 'text-crit-ink' : 'text-warn'} />
          {blocked ? t('exchange.why.outbound.title', vars) : t(key('exchange.why.outbound.ranTitle'), vars)}
        </h2>
        <span className="text-ui">
          <DocsWhyLink target={BLOCK_DOCS.outbound} />
        </span>
      </div>
      <dl className="mt-3 grid gap-x-6 gap-y-3 text-ui sm:grid-cols-[170px_minmax(0,1fr)]">
        <Row label={t('exchange.why.happened')}>
          {blocked ? t(key('exchange.why.outbound.happened'), vars) : t('exchange.why.outbound.ranHappened', vars)}
        </Row>
        <Row label={t('exchange.why.meant')}>{blocked ? t('exchange.why.outbound.meant') : t(key('exchange.why.outbound.ranMeant'))}</Row>
        <Row label={t('exchange.why.todo')}>
          <p>{blocked ? t(key('exchange.why.outbound.todo')) : t('exchange.why.outbound.ranTodo')}</p>
          <ul className="mt-2 space-y-1.5">
            {values.map((value) => (
              <NotSensitive key={value.value} value={value} projectId={detail.summary.project?.id ?? null} />
            ))}
          </ul>
        </Row>
      </dl>
    </section>
  )
}

function NotSensitive({ value, projectId }: { value: OutboundValue; projectId: string | null }) {
  const { t } = useTranslation()
  const toast = useToast()
  const { reloadConfig } = useMe()
  const [state, setState] = useState<'idle' | 'busy' | 'done' | 'pending'>('idle')
  if (state === 'done') return <li className="text-ink">{t('exchange.why.outbound.allowed', { value: value.value })}</li>
  if (state === 'pending') return <li className="text-warn-ink">{t('errors.settingsSavedChangePending')}</li>
  const allow = async () => {
    setState('busy')
    try {
      await chooseValue({ kind: 'allow', value: value.value }, projectId)
      setState('done')
    } catch (error) {
      toast.show(errorText(t, error), 'fail')
      const pending = savedChangePending(error)
      setState(pending ? 'pending' : 'idle')
      if (pending) reloadConfig()
    }
  }
  return (
    <li className="flex flex-wrap items-center gap-2">
      <button type="button" className="btn" disabled={state === 'busy'} onClick={() => void allow()}>
        <Icon name="check" size={14} />
        {t('exchange.why.outbound.allowValue', { value: value.value })}
      </button>
      <span className="text-meta text-ink-3">{t('exchange.why.outbound.sentAs', { sent: value.sent })}</span>
    </li>
  )
}
