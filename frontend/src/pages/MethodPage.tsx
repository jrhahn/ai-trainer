import { useEffect, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { translate, type Language, type Translate } from '../i18n'
import { SOURCES } from '../method/sources'
import { GITHUB_URL, methodUrl } from '../utils/links'

const link = 'font-medium text-amber-700 underline hover:text-amber-800'

/** A titled card, as on the Settings page. */
function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="bg-white rounded-2xl shadow-xs border border-gray-100 p-6">
      {title && <h3 className="text-base font-semibold text-gray-900 mb-1">{title}</h3>}
      <div className="space-y-3 text-sm leading-6 text-gray-600">{children}</div>
    </div>
  )
}

/** A section of cards under its heading, as on the Settings page. */
function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-heading`} className="space-y-4 scroll-mt-6">
      <h2 id={`${id}-heading`} className="text-lg font-bold text-gray-900">
        {title}
      </h2>
      {children}
    </section>
  )
}

function Bullets({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1.5 pl-5 marker:text-gray-400">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  )
}

/** The cited works by their group, in the order sources.md keeps them. */
function sourceGroups(): [string, typeof SOURCES][] {
  const groups = new Map<string, (typeof SOURCES)[number][]>()
  for (const source of SOURCES) groups.set(source.group, [...(groups.get(source.group) ?? []), source])
  return [...groups.entries()]
}

function Sources({ t }: { t: Translate }) {
  return (
    <Card>
      <p>{t('Every work the knowledge base and the planning rules cite, by topic.')}</p>
      {sourceGroups().map(([group, sources]) => (
        <div key={group}>
          <h4 className="mt-5 font-semibold text-gray-900">{t(group)}</h4>
          <ul className="mt-2 space-y-2">
            {sources.map((source) => (
              <li key={source.doi ?? source.isbn} lang="en" className="break-words">
                {source.citation}{' '}
                {source.doi ? (
                  <a href={`https://doi.org/${source.doi}`} target="_blank" rel="noreferrer" className={link}>
                    doi:{source.doi}
                  </a>
                ) : (
                  <span>{`ISBN ${source.isbn}`}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </Card>
  )
}

/**
 * How the coach works, for anyone (ai-trainer-ops#374): /methodik in German,
 * /method in English, signed in or not, linked from the landing page's footer.
 *
 * The route sets the language, as on the setup guide, so a link carries it.
 * The text goes through the dictionary like the rest of the interface. Every
 * statement is read off the code: change the text when the code changes.
 * - training load: backend/domain/training_load.py
 * - fitness, fatigue, form: backend/domain/fitness_ledger.py
 * - performance estimate: backend/services/athlete_model_inference.py
 * - Efficiency Factor: backend/domain/efficiency_factor.py
 * - heart-rate zones: backend/domain/heart_rate_zones.py
 * - periodisation: backend/services/training_phase.py, season_plan.py
 * - model and guards: backend/config.py, backend/services/plan_pipeline.py
 * - hypotheses and predictions: services/hypothesis_engine.py, prediction_evaluation.py
 * - knowledge base: backend/services/rag.py, backend/knowledge/
 */
export default function MethodPage({ language }: { language: Language }) {
  const t: Translate = (text, vars) => translate(language, text, vars)

  // The router keeps the scroll position of the page before.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [language])

  return (
    <main className="min-h-screen bg-gray-100">
      <div lang={language} className="mx-auto max-w-2xl space-y-10 px-4 py-10 sm:px-6">
        <div>
          <Link to="/" className="inline-flex items-center gap-1.5 text-sm text-gray-500 hover:text-gray-800">
            <ArrowLeft size={16} aria-hidden="true" /> {t('Back')}
          </Link>
          <h1 className="mt-6 text-2xl font-bold text-gray-900">{t('How the coach works')}</h1>
          <p className="text-sm text-gray-500 mt-0.5">
            {t('What the app computes, what the language model writes, and where the limits are')}
          </p>
        </div>

        <Section id="short" title={t('In short')}>
          <Card>
            <Bullets
              items={[
                t(
                  'Every session gets a load figure. From these figures the app computes your fitness (CTL), your fatigue (ATL) and your form (TSB).',
                ),
                t(
                  'From your own activities the app estimates your performance, such as FTP and VO2max. Fixed rules compute it, not an AI.',
                ),
                t(
                  "A language model writes the plan, by default Google's Gemini. Rules in the code check every change and undo the ones that break them.",
                ),
                t(
                  'In the coach chat, the model can draw on short summaries of sports-science studies, written for this app.',
                ),
                t('All of this is an estimate from your data, not a medical assessment.'),
              ]}
            />
          </Card>
        </Section>

        <Section id="details" title={t('In detail')}>
          <Card title={t('Training load')}>
            <p>
              {t(
                'Each session gets one load figure, in TSS or a TSS equivalent. The app takes the first of these six sources that has a value:',
              )}
            </p>
            <ol className="list-decimal space-y-1.5 pl-5 marker:text-gray-400">
              <li>{t('Power, for rides: TSS = hours × IF² × 100, where IF is normalized power divided by FTP.')}</li>
              <li>
                {t(
                  'The load the import source computed itself, for example intervals.icu, if it can be right for the duration and the heart rate. For a ride without power, heart rate comes before it.',
                )}
              </li>
              <li>{t('Grade-adjusted pace, for runs: rTSS against your threshold pace, by the same formula.')}</li>
              <li>
                {t(
                  'Average heart rate: hrTSS. An hour at threshold heart rate counts 100. Threshold is taken as 87 % of your maximum heart rate, measured against your heart-rate reserve when your resting rate is known.',
                )}
              </li>
              <li>
                {t(
                  "Your reported effort (session RPE after Foster): an hour at the top of the app's 1–5 scale counts 110.",
                )}
              </li>
              <li>
                {t(
                  'Duration alone, times an assumed load per hour for the sport: for example 50 for cycling, 65 for running and 55 for strength training.',
                )}
              </li>
            </ol>
            <p>
              {t(
                'A lower source is used only when every source above it has nothing. Each figure keeps its source, so the coach can tell a measurement from an estimate. A session without even a duration gets no figure: it is left out, not counted as rest.',
              )}
            </p>
          </Card>

          <Card title={t('Fitness, fatigue and form')}>
            <p>
              {t(
                'Fitness (CTL) is an exponentially weighted average of your daily load with a time constant of 42 days, fatigue (ATL) the same with 7 days. Form (TSB) is fitness minus fatigue.',
              )}
            </p>
            <p>
              {t(
                "Fitness is kept per sport: running does not raise your cycling fitness. Fatigue is one figure across all sports, because yesterday's run tires the legs for today's ride too. Form is a sport's fitness minus that shared fatigue. Strength training adds to fatigue but has no form of its own.",
              )}
            </p>
          </Card>

          <Card title={t('Your performance estimate')}>
            <p>
              {t(
                'From your last 60 activities the app estimates, for the bike, FTP, maximal aerobic power (MAP), VO2max, fractional utilisation, aerobic endurance, fatigue resistance and anaerobic capacity; for running, critical speed, D′ and threshold pace.',
              )}
            </p>
            <p>
              {t(
                'FTP comes from your best efforts between 10 and 60 minutes, MAP from your best 4 to 6 minutes, VO2max from MAP per kilogram (10.8 × W/kg + 7). From these values the app names your likely limiter, such as threshold, VO2max or durability.',
              )}
            </p>
            <p>
              {t(
                'Every value carries a confidence and the evidence behind it. Where data are missing, it says unknown instead of guessing. Fixed rules compute all of this, with no language model, so the same data always give the same result.',
              )}
            </p>
          </Card>

          <Card title={t('Efficiency Factor')}>
            <p>
              {t(
                'The Efficiency Factor (EF) is your normalized power divided by your average heart rate: the power you produce per heartbeat, after Allen and Coggan. The app computes it only on comparable rides: endurance rides on the road bike, outdoors or virtual, of at least 45 minutes, with fairly even power (normalized power at most 20 % above average power), an intensity of 55 to 80 % of your FTP and a clean heart-rate recording. Mountain bike and gravel rides do not count, nor do rides whose type is unknown.',
              )}
            </p>
            <p>
              {t(
                'It compares the median of the last 28 days with the 28 days before, once each holds at least three such rides. A rising EF is a sign of aerobic progress; a clearly falling one makes the coach more careful, especially after an illness. It never stops a session on its own.',
              )}
            </p>
            <p>
              {t(
                'Heat, fuelling, fatigue, caffeine and heart rate measured optically at the wrist distort EF, so the coach takes EF as a hint, not as a measurement. Rides without a stored heart-rate check do not count.',
              )}
            </p>
          </Card>

          <Card title={t('Heart-rate zones')}>
            <p>
              {t(
                'On the bike your heart-rate zones come from your own rides: the comparable rides of the Efficiency Factor in the last twelve weeks, without hot rides and without rides on which your heart rate drifted away from the power. From six such rides over at least two weeks, the app takes the heart rate you have at the power of each zone.',
              )}
            </p>
            <p>
              {t(
                'Your rides measure the easy zones; the upper ones are worked out in a straight line towards your maximum heart rate. The zones move only when your heart rate at the same power has changed by three beats or more.',
              )}
            </p>
            <p>
              {t(
                'With fewer rides, without a power meter, or when the figures contradict each other, the zones are fixed shares of your maximum heart rate. They are rough, and the app and the coach say so. A heart rate you give the coach yourself, such as a limit from your doctor, comes first.',
              )}
            </p>
          </Card>

          <Card title={t('Periodisation')}>
            <p>
              {t(
                'The app works out where you are in the season: transition, base, build, race-specific phase or taper. It reads this from your next race and the calendar month, shifted by six months in the southern hemisphere. Build starts 14 weeks before a race, the race-specific phase 6 weeks before, the taper 10 days before. Without a race, the emphasis changes every four weeks.',
              )}
            </p>
            <p>
              {t(
                'Load follows a 3:1 rhythm: three loading weeks, then a lighter one, counted from the weeks you actually trained. A plan by week for the next 12 weeks sets the hours, the number of hard sessions and the key session. A week’s target grows by at most a tenth of your recent average. These targets guide the plan; they are not enforced.',
              )}
            </p>
            <p>{t('With the goal to stay healthy there is no season: the same steady week all year.')}</p>
          </Card>

          <Card title={t('The plan')}>
            <p>
              {t(
                'A language model writes your daily plan for the next 14 days and the coach’s replies. By default it is Google’s Gemini 3.5 Flash-Lite. It is given the values above: load, fitness, performance estimate, phase and week targets, together with your availability and what you told the coach.',
              )}
            </p>
            <p>{t('Before a plan is saved, rules in the code check it:')}</p>
            <Bullets
              items={[
                t('Sessions keep to the limits you set: none on a day you cannot train, none longer than you allow.'),
                t(
                  'When the plan is rewritten automatically, today and the days you edited, completed or trained on stay as they are.',
                ),
                t('Watts are removed where no FTP backs them, and the named zone and the watts are made to agree.'),
                t(
                  'A change that creates a new clash is undone: two strength days back to back, heavy strength work before intervals, or more running than your legs are used to.',
                ),
                t('After a warning sign such as chest pain, every session is rest until a doctor has cleared you.'),
                t(
                  'While you have a fever, every session is rest; while you are ill without one, hard sessions become easy. After glandular fever, hard sessions stay easy for about a month, or until a doctor has cleared you.',
                ),
              ]}
            />
            <p>
              {t(
                'The coach is not a doctor. These rules are caution for your training, not a diagnosis or treatment; for questions about your health, get medical advice.',
              )}
            </p>
          </Card>

          <Card title={t('Hypotheses and predictions')}>
            <p>
              {t(
                'After every session the app forms hypotheses from the performance estimate, such as “threshold is the limiter”, each with its evidence, a confidence and other possible explanations. A hypothesis the data no longer support loses confidence and is eventually dropped. Your first rides test what the coach assumed at the start, such as your weekly hours.',
              )}
            </p>
            <p>
              {t(
                'Once a week the language model proposes predictions about numbers the app computes: the fitness of a sport, the FTP or pace estimate, or the hours a week, each with a target and a due date. On the due date the app checks them itself; the model never grades its own predictions. Expert mode lists each one with what happened, and the hit rate from 20 checked predictions on.',
              )}
            </p>
          </Card>

          <Card title={t('The knowledge base')}>
            <p>
              {t(
                'In the coach chat, and only there, the app looks up passages from a small knowledge base when a question calls for sports science. Passages are found by the similarity of their text to the question, and only those above a fixed threshold reach the coach.',
              )}
            </p>
          </Card>

          <Card title={t('What the app fetches from the internet')}>
            <p>
              {t(
                'The coach does not search the web. Nothing is added to the knowledge base while the app runs: it is a fixed set of files that ships with the app.',
              )}
            </p>
            <p>{t('The app does talk to other services, each for one job:')}</p>
            <Bullets
              items={[
                t(
                  'the language model provider, Google by default, for the plan, the chat and the knowledge-base search;',
                ),
                t('intervals.icu for your activities (a direct Strava connection is switched off);'),
                t('Open-Meteo for the weather forecast and for finding your home location;'),
                t(
                  'a mail service for account emails, and a notification service that tells the operator about faults.',
                ),
              ]}
            />
          </Card>
        </Section>

        <Section id="limits" title={t('Limits')}>
          <Card>
            <Bullets
              items={[
                t(
                  'The time constants of 42 and 7 days are the common defaults. They are not fitted to you, although people adapt and recover at different rates.',
                ),
                t(
                  'Loads from heart rate, the import source, reported effort or duration are estimates. The load per hour for each sport is an assumption.',
                ),
                t('No transfer between sports is modelled: a long hike adds nothing to your cycling fitness here.'),
                t(
                  'The plan comes from a language model. The rules catch the errors they were written for, not every error.',
                ),
                t('The language model picks what to predict, so the hit rate measures its calls, not the coaching as a whole.'),
                t(
                  'The knowledge base holds summaries written for this app, partly drafted with an AI model, not the studies themselves. A summary can simplify or miss a nuance.',
                ),
                t(
                  'Every citation in it was checked against Europe PMC, or Crossref for the two works not indexed there, and every claim attributed to a study was compared with its abstract. Wrong references and the claims built on them were corrected.',
                ),
              ]}
            />
          </Card>
        </Section>

        <Section id="sources" title={t('Sources')}>
          <Sources t={t} />
        </Section>

        <p className="text-sm text-gray-500">
          <Link to={methodUrl(language === 'de' ? 'en' : 'de')} className={link}>
            {language === 'de' ? 'English version' : 'Deutsche Fassung'}
          </Link>
          {' · '}
          <a href={GITHUB_URL} target="_blank" rel="noreferrer" className={link}>
            {t('The source code')}
          </a>
        </p>
      </div>
    </main>
  )
}
