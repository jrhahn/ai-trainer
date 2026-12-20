import type { Translate } from '../i18n'

// A tapped answer is stored as `Asked "…", answered "…".` (backend
// athlete_inquiry): English around the athlete's own words, which a German
// screen showed as it was (ai-trainer-ops#391 U2). The frame is the app's, so
// it is worded here; the question and the answer go through the plan texts.
const ASKED_ANSWERED = /^Asked "([\s\S]*)", answered "([\s\S]*)"\.$/

/** A learned fact as the athlete reads it, in the interface language. */
export function shownFact(text: string, planText: (text: string) => string, t: Translate): string {
  const asked = ASKED_ANSWERED.exec(text)
  if (!asked) return planText(text)
  return t('Asked “{question}”, you answered “{answer}”.', {
    question: planText(asked[1]),
    answer: planText(asked[2]),
  })
}
