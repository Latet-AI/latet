import { describe, expect, it } from 'vitest'
import de from '../locales/de.json'
import en from '../locales/en.json'
import es from '../locales/es.json'
import fr from '../locales/fr.json'
import it_ from '../locales/it.json'
import i18n from '../i18n'
import { copiesLeft, revealedText } from './vault'

describe('copiesLeft', () => {
  it('says what a Forget answers, and nothing when it leaves nothing behind', () => {
    expect(copiesLeft(null, {})).toBeNull()
    expect(copiesLeft(null, { copies: 'later' })).toBe('later')
    expect(copiesLeft('later', { copies: 'kept' })).toBe('kept')
  })

  it('says no more of a copy in use once a Forget cleans them all', () => {
    expect(copiesLeft('later', {})).toBeNull()
  })

  it('goes on saying that a copy may keep a value, whatever the next Forget leaves', () => {
    expect(copiesLeft('kept', {})).toBe('kept')
    expect(copiesLeft('kept', { copies: 'later' })).toBe('kept')
  })
})

describe('revealedText', () => {
  it('shows a value the vault reveals as it is', () => {
    expect(revealedText({ original: 'giulia.conti@pec-studio.it' }, i18n.t)).toBe('giulia.conti@pec-studio.it')
  })

  it("shows a plain label in place of Latet's own launch key, which is never revealed", () => {
    expect(revealedText({ original: null, launch_key: true }, i18n.t)).toBe(en.vault.reveal.launchKey)
    expect(en.vault.reveal.launchKey).toBe('Latet launch key')
  })

  it('has the label in every language', () => {
    for (const locale of [de, es, fr, it_]) {
      expect(locale.vault.reveal.launchKey).toBeTruthy()
      expect(locale.vault.reveal.launchKey).not.toBe(en.vault.reveal.launchKey)
    }
  })
})
