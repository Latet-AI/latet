// A change to your settings made by one button (allow a value, always mask it, keep a field in clear, what auto mode's
// reviewer is told): the button's state, and the one rule for a change a Latet server kept whose approval it could not
// refresh.

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast'
import { errorText } from '../components/ui'
import { useMe } from './me'
import { savedChangePending } from './refused'

/** Not made yet, under way, made, or kept while the approval it waits for could not be refreshed (`pending`). */
export type ActionState = 'idle' | 'busy' | 'done' | 'pending'

/**
 * The button's state, and `run`, which makes its change: `done`, when given, is said once it is made. A failure is
 * said as its error words it; a change that was kept all the same (`pending`) leaves the button there, and the
 * settings in use are read again, since they changed.
 */
export function useSettingsAction(): [ActionState, (action: () => Promise<unknown>, done?: string) => Promise<void>] {
  const { t } = useTranslation()
  const toast = useToast()
  const { reloadConfig } = useMe()
  const [state, setState] = useState<ActionState>('idle')
  const run = async (action: () => Promise<unknown>, done?: string) => {
    setState('busy')
    try {
      await action()
      setState('done')
      if (done !== undefined) toast.show(done)
    } catch (error) {
      const pending = savedChangePending(error)
      setState(pending ? 'pending' : 'idle')
      if (pending) reloadConfig()
      toast.show(errorText(t, error), 'fail')
    }
  }
  return [state, run]
}
