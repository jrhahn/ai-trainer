/**
 * Whether a coach message ends in a question: its last sentence ends in "?",
 * after any closing quote, bracket, markdown emphasis or trailing space
 * (ai-trainer-ops#346).
 */
export function endsWithQuestion(text: string): boolean {
  return /\?[\s"'”“»«)\]*_]*$/.test(text)
}
