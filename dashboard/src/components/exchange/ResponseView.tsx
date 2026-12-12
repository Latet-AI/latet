import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExchangeResponse, Mode } from '../../api/types'
import { RESPONSE_TEXT_ID, responseToolId } from '../../lib/blocks'
import { leftoverCounts, LEFTOVER_HELP, LEFTOVER_LABEL } from '../../lib/leftovers'
import { useDeploymentKey } from '../../lib/me'
import { useFormat } from '../../lib/useFormat'
import { Tooltip } from '../Floating'
import { Icon } from '../Icon'
import { answerMarks, knownValues, RESPONSE_TEXT_SCOPE, toolScope } from '../masked/marks'
import { MaskedText } from '../masked/MaskedText'
import type { TextMark } from '../masked/types'

// The scopes of the response's marks (`response`, `tool0`...): a page that points at a value in it needs them.
export { RESPONSE_TEXT_SCOPE, toolScope }

interface ResponseViewProps {
  response: ExchangeResponse
  known: ReturnType<typeof knownValues>
  footnotes: boolean
  mode: Mode
  /** The places of the answer where a fake may be left, by reason (the summary's `leftovers`): said above it. */
  leftovers?: Record<string, number>
}

function Pair({
  masked,
  restored,
  marks,
  footnotes,
  leftLabel,
  rightLabel,
  emptyLabel,
}: {
  masked: string
  restored: string
  marks: { model: TextMark[]; agent: TextMark[]; aligned: boolean }
  footnotes: boolean
  leftLabel: string
  rightLabel: string
  emptyLabel: string
}) {
  const { t } = useTranslation()
  return (
    <>
      <div className="grid grid-cols-2 @max-[640px]:grid-cols-1">
        <div className="min-w-0 border-r border-line @max-[640px]:border-r-0 @max-[640px]:border-b">
          <p className="border-b border-line bg-surface px-3 py-1 text-meta text-ink-2">{leftLabel}</p>
          <MaskedText text={masked} marks={marks.model} footnotes={footnotes} label={leftLabel} className="bg-well" empty={emptyLabel} />
        </div>
        <div className="min-w-0">
          <p className="border-b border-line bg-surface px-3 py-1 text-meta text-ink-2">{rightLabel}</p>
          <MaskedText text={restored} marks={marks.agent} footnotes={footnotes} label={rightLabel} className="bg-well" empty={emptyLabel} />
        </div>
      </div>
      {!marks.aligned && marks.model.some((mark) => !mark.info.leftover) && (
        <p className="border-t border-line px-3 py-1.5 text-meta text-ink-3">{t('exchange.response.notAligned')}</p>
      )}
    </>
  )
}

/**
 * Where a fake may be left in the answer, above it: how many places, by reason, those the answer below does not mark
 * (`marked` of them are), and the parts that could not be checked. A warning in calm words, never proof: each place may
 * be an ordinary word or number too. Nothing when the answer has no count.
 */
export function LeftoverNotice({ leftovers, marked }: { leftovers: Record<string, number> | undefined; marked: number }) {
  const { t } = useTranslation()
  const fmt = useFormat()
  const of = leftoverCounts(leftovers, marked)
  if (of.places === 0 && of.notChecked === 0) return null
  return (
    <div role="note" className="mb-3 flex max-w-[110ch] items-start gap-2 rounded-md border border-warn/60 bg-warn/12 px-3 py-2.5 text-ui text-ink" data-leftovers>
      <Icon name="question" size={16} className="mt-0.5 flex-none text-ink-2" />
      <div className="min-w-0 space-y-1.5">
        <p>
          <strong className="font-semibold">
            {of.places > 0 ? t('exchange.leftovers.title', { count: of.places }) : t('exchange.leftovers.notCheckedTitle', { count: of.notChecked })}
          </strong>{' '}
          {of.places > 0 ? t('exchange.leftovers.body') : t('exchange.leftovers.notCheckedBody')}
        </p>
        {of.byReason.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label={t('exchange.leftovers.reasons')}>
            {of.byReason.map(({ reason, count }) => (
              <li key={reason}>
                <Tooltip content={t(LEFTOVER_HELP[reason])} focusable>
                  <span className="tag h-auto min-h-5 border-warn/60 py-0.5 leading-tight whitespace-normal text-ink">
                    {t(LEFTOVER_LABEL[reason])}
                    <span className="num text-ink-2">{fmt.number(count)}</span>
                  </span>
                </Tooltip>
              </li>
            ))}
          </ul>
        )}
        {of.unmarked > 0 && <p className="text-meta text-ink-2">{t('exchange.leftovers.unmarked', { count: of.unmarked })}</p>}
        {of.places > 0 && of.notChecked > 0 && (
          <p className="text-meta text-ink-2">{t('exchange.leftovers.notChecked', { count: of.notChecked })}</p>
        )}
      </div>
    </div>
  )
}

/** The answer as the model wrote it (surrogates) next to what the agent received (originals). */
export function ResponseView({ response, known, footnotes, mode, leftovers }: ResponseViewProps) {
  const { t } = useTranslation()
  const deploymentKey = useDeploymentKey()
  const empty = response.text_masked === '' && response.tool_calls.length === 0
  const marks = useMemo(
    () => ({
      text: answerMarks(response.text_masked, response.text_restored, response.text_spans, response.leftovers, known, RESPONSE_TEXT_SCOPE),
      tools: response.tool_calls.map((call, i) => answerMarks(call.args_masked, call.args_restored, call.spans, call.leftovers, known, toolScope(i))),
    }),
    [response, known],
  )
  // The places the answer below marks: a text not shown (none written) marks none.
  const marked = (response.text_masked !== '' ? marks.text.leftovers : 0) + marks.tools.reduce((sum, call) => sum + call.leftovers, 0)
  return (
    <div className="space-y-3">
      {mode === 'verify' && <p className="max-w-[90ch] text-ui text-ink-2">{t(deploymentKey('exchange.response.verifyNote'))}</p>}
      <LeftoverNotice leftovers={leftovers} marked={marked} />
      {empty ? (
        <div className="panel px-4 py-5 text-ui text-ink-3">{t('exchange.response.empty')}</div>
      ) : (
        <>
          {response.text_masked !== '' && (
            <article id={RESPONSE_TEXT_ID} className="panel @container overflow-hidden">
              <header className="border-b border-line px-3 py-2">
                <h3 className="text-ui font-semibold text-ink">{t('exchange.response.text')}</h3>
              </header>
              <Pair
                masked={response.text_masked}
                restored={response.text_restored}
                marks={marks.text}
                footnotes={footnotes}
                leftLabel={t('exchange.panes.model')}
                rightLabel={t('exchange.panes.agent')}
                emptyLabel={t('exchange.response.noText')}
              />
            </article>
          )}
          {response.tool_calls.map((call, i) => (
            <article key={i} id={responseToolId(i)} className="panel @container overflow-hidden">
              <header className="flex items-center gap-2 border-b border-line px-3 py-2">
                <Icon name="terminal" size={14} className="text-ink-3" />
                {/* A tool's input the Claude Code plugin restored is kept without its tool's name. */}
                {call.name ? (
                  <h3 className="text-ui font-semibold text-ink">
                    {t('exchange.response.toolCall')} <code className="mono font-normal">{call.name}</code>
                  </h3>
                ) : (
                  <h3 className="text-ui font-semibold text-ink">{t('exchange.response.toolCall')}</h3>
                )}
              </header>
              <Pair
                masked={call.args_masked}
                restored={call.args_restored}
                marks={marks.tools[i]!}
                footnotes={footnotes}
                leftLabel={t('exchange.panes.modelArgs')}
                rightLabel={t('exchange.panes.agentArgs')}
                emptyLabel={t('exchange.response.noArgs')}
              />
            </article>
          ))}
        </>
      )}
    </div>
  )
}
