/** German for the interface, keyed by the English source text (ai-trainer-ops#103 Q27).
 *
 * A missing entry shows the English text, so a surface can be translated one
 * string at a time without breaking. */
export const DE: Record<string, string> = {
  // Dashboard
  'Good morning': 'Guten Morgen',
  'Good afternoon': 'Guten Tag',
  'Good evening': 'Guten Abend',
  'Add activity': 'Aktivität hinzufügen',
  'Coach Timeline': 'Coach-Verlauf',
  'Your recent training summary': 'Dein Trainingsüberblick',
  'Preparing your training summary…': 'Dein Überblick wird vorbereitet …',
  'Your first summary lands once a ride has been analysed.':
    'Dein erster Überblick erscheint, sobald eine Einheit ausgewertet ist.',
  'Needs your answer': 'Braucht deine Antwort',
  Guide: 'Anleitung',
  'Training calendar': 'Trainingskalender',
  'Entered by you': 'Von dir eingetragen',
  Activity: 'Aktivität',
  'No planned workout found': 'Keine geplante Einheit gefunden',
  'How did your legs feel?': 'Wie haben sich deine Beine angefühlt?',
  'Legs: {feel}': 'Beine: {feel}',
  Legs: 'Beine',
  'Legs felt {feel}': 'Beine fühlten sich {feel} an',
  Fresh: 'frisch',
  Normal: 'normal',
  Heavy: 'schwer',
  'planned:': 'geplant:',
  // The four rating levels (ai-trainer-ops#391 U11): calm, no grade.
  'As planned': 'Wie geplant',
  'Close to plan': 'Nah dran',
  'Different from plan': 'Anders als geplant',
  'Very different': 'Ganz anders',
  'no rating': 'keine Bewertung',
  '· {score}%': '· {score} %',
  // Session words, not ratings: a session type and a done session.
  Recovery: 'Erholung',
  Done: 'Erledigt',
  // Today and the week
  Today: 'Heute',
  'No session planned for today': 'Für heute ist keine Einheit geplant',
  'No session planned for {day}': 'Für {day} ist keine Einheit geplant',
  'Ask your coach below to put one in.': 'Frag unten deinen Coach, dann plant er eine ein.',
  'Log {session}': '{session} eintragen',
  'Log it': 'Eintragen',
  'Translation on its way …': 'Übersetzung folgt …',
  Rest: 'Ruhetag',
  Endurance: 'Ausdauer',
  Tempo: 'Tempo',
  Intervals: 'Intervalle',
  Strength: 'Kraft',
  Race: 'Rennen',
  Session: 'Einheit',
  // The week's day cards (owner, 2026-12-14): a word that fits 44 px.
  Bike: 'Rad',
  // One name for a rest day everywhere (ai-trainer-ops#391 U2).
  'Rest day': 'Ruhetag',
  Cycling: 'Radfahren',
  Running: 'Laufen',
  Walking: 'Gehen',
  'Key Focus Points': 'Worauf es ankommt',
  'Goal of this workout': 'Ziel dieser Einheit',
  'Interval Breakdown': 'Intervalle im Detail',
  Lifts: 'Übungen',
  'Your week': 'Deine Woche',
  Calendar: 'Kalender',
  'Calendar & season': 'Kalender & Saison',
  // Thumbs up and down under a reply or a day (owner, 2026-12-04).
  'How was this?': 'Wie war das?',
  'Good answer': 'Gute Antwort',
  'This session fits': 'Die Einheit passt',
  'Something is off': 'Da stimmt etwas nicht',
  Thanks: 'Danke',
  'thumbs up': 'Daumen hoch',
  'A look at your training lately:': 'Ein Blick auf dein Training der letzten Tage:',
  'Add an activity or a race': 'Aktivität oder Rennen eintragen',
  'Show fewer': 'Weniger anzeigen',
  'Show all {count}': 'Alle {count} anzeigen',
  'nothing planned': 'nichts geplant',
  'kept free': 'bewusst frei',
  'a training day, kept free': 'ein Trainingstag, bewusst frei',
  // Coach chat
  'Still needs an answer': 'Wartet noch auf deine Antwort',
  'Answers to tap': 'Antworten zum Antippen',
  'Question for you': 'Frage an dich',
  'Type your answer...': 'Deine Antwort …',
  'Answer: {question}': 'Antwort: {question}',
  Send: 'Senden',
  'Skip for now': 'Später',
  'Saved to your plan: 1 day changed.': 'Im Plan eingetragen: 1 Tag geändert.',
  'Saved to your plan: {count} days changed.': 'Im Plan eingetragen: {count} Tage geändert.',
  // A plan change the coach only offered (ai-trainer-ops#391 C8).
  'Suggested, not in your plan yet': 'Vorschlag, noch nicht eingetragen',
  'Add to plan': 'Eintragen',
  'This change no longer fits your plan. Nothing was changed.':
    'Diese Änderung passt nicht mehr zu deinem Plan. Es wurde nichts geändert.',
  'Could not add it to your plan. Please try again.':
    'Das konnte nicht eingetragen werden. Bitte versuch es noch einmal.',
  Sources: 'Quellen',
  // The app's own note under a coach reply (ai-trainer-ops#262).
  'From the app': 'Von der App',
  // The box of the app's words on a health topic (ai-trainer-ops#391 U4).
  'About your health': 'Zu deiner Gesundheit',
  'Changed in the plan': 'Geändert im Plan',
  'Retry coach response': 'Antwort des Coaches erneut anfordern',
  Retry: 'Erneut versuchen',
  'Coach memory': 'Gedächtnis des Coaches',
  Memory: 'Gedächtnis',
  'Clear chat history': 'Chatverlauf löschen',
  "Couldn't refresh coach state — data may be slightly out of date.":
    'Der Stand des Coaches ließ sich nicht aktualisieren — die Daten sind eventuell nicht ganz aktuell.',
  'Ask your coach...': 'Frag deinen Coach …',
  'Message to coach': 'Nachricht an den Coach',
  'Send message': 'Nachricht senden',
  'Coach chat messages': 'Nachrichten im Coach-Chat',
  Newest: 'Neueste',
  "Hey, good to see you. Let's look at today's {title} session together. How are you feeling about it?":
    'Hey, schön, dass du da bist. Schauen wir uns die heutige Einheit „{title}“ gemeinsam an. Wie fühlst du dich damit?',
  'Hey, good to see you. How are you feeling about training today? We can talk plan, recovery, nutrition, or technique.':
    'Hey, schön, dass du da bist. Wie fühlst du dich heute fürs Training? Wir können über Plan, Erholung, Ernährung oder Technik sprechen.',
  // The empty chat's welcome, with the opening message's examples (ai-trainer-ops#224).
  'I have not seen a ride of yours yet, so the first week starts easy: the first sessions measure where you are.':
    'Ich kenne noch keine Fahrt von dir, deshalb startet die erste Woche locker: Die ersten Einheiten messen erst einmal, wo du stehst.',
  'Just write to me here, for example:': 'Schreib mir hier einfach, zum Beispiel:',
  'I have no time on Saturday.': 'Samstag habe ich keine Zeit.',
  "I'm tired today, can we go easier?": 'Ich bin heute müde, können wir es lockerer machen?',
  'I have a race on 12 May.': 'Am 12. Mai habe ich ein Rennen.',
  "Clear the whole conversation? Your coach's messages will be gone.":
    'Den ganzen Verlauf löschen? Die Nachrichten deines Coaches sind dann weg.',
  // Season plan
  'This week': 'Diese Woche',
  Base: 'Grundlage',
  Build: 'Aufbau',
  Peak: 'Spitze',
  Taper: 'Tapering',
  Transition: 'Übergang',
  Maintenance: 'Erhaltung',
  'Steady week': 'Gleichmäßige Woche',
  // The week's focus, as backend/services/season_plan.py and training_phase.py send it.
  'rest and unstructured riding': 'Pause und lockeres Fahren ohne Plan',
  'aerobic endurance': 'aerobe Ausdauer',
  'moderate activity on most days, strength on two': 'an den meisten Tagen moderat bewegen, an zwei Tagen Kraft',
  'race-specific efforts': 'rennspezifische Belastungen',
  'freshness for the race': 'Frische fürs Rennen',
  'threshold and sweet spot': 'Schwelle und Sweet Spot',
  'VO2max and race intensity': 'VO2max und Renntempo',
  'aerobic endurance and long, steady climbs': 'aerobe Ausdauer und lange, gleichmäßige Anstiege',
  'VO2max and short, hard efforts': 'VO2max und kurze, harte Belastungen',
  'Recovery week': 'Erholungswoche',
  'Load week {n} of 3': 'Belastungswoche {n} von 3',
  '1 hard session': '1 harte Einheit',
  '{count} hard sessions': '{count} harte Einheiten',
  'no hard sessions': 'keine harten Einheiten',
  'at most {sessions}': 'höchstens {sessions}',
  '{min}–{max} hard sessions': '{min}–{max} harte Einheiten',
  'The next week': 'Die nächste Woche',
  'The next {count} weeks': 'Die nächsten {count} Wochen',
  'The weeks ahead could not be loaded.': 'Die kommenden Wochen ließen sich nicht laden.',
  'The weeks ahead could not be updated.': 'Die kommenden Wochen ließen sich nicht aktualisieren.',
  'Writing the week goals…': 'Die Wochenziele werden geschrieben …',
  'The week goals follow on your next visit.': 'Die Wochenziele folgen bei deinem nächsten Besuch.',
  // Flags, provenance, day board
  'Thanks. We see what you flagged, and your note.': 'Danke. Wir sehen, was du markiert hast, und deine Notiz.',
  'Thanks. We see what you flagged.': 'Danke. Wir sehen, was du markiert hast.',
  Dismiss: 'Ausblenden',
  'Tell your coach too': 'Auch deinem Coach sagen',
  'Thanks. Your note went to your coach as well.': 'Danke. Deine Notiz ist auch an deinen Coach gegangen.',
  'About {title} on {date}: {note}': 'Zu {title} am {date}: {note}',
  'About your answer “{quote}”: {note}': 'Zu deiner Antwort „{quote}“: {note}',
  'It could not be sent.': 'Das ließ sich nicht senden.',
  'What is wrong? (optional)': 'Was stimmt nicht? (optional)',
  Cancel: 'Abbrechen',
  'What the coach saw': 'Was der Coach gesehen hat',
  'Which kind of day suits you today': 'Welche Art von Tag passt heute zu dir',
  // Not "the board": a word a tester could not place (ai-trainer-ops#222).
  'Nothing to weigh yet: the coach does not know yet what you train for. Tell it in the chat.':
    'Noch nichts abzuwägen: Der Coach weiß noch nicht, wofür du trainierst. Sag es ihm im Chat.',
  'Could not load it. Try again later.': 'Konnte nicht geladen werden. Versuch es später noch einmal.',
  'score {score} (value {value}': 'Punkte {score} (Wert {value}',
  ', −{n} heat': ', −{n} Hitze',
  ', −{n} freshness for {what}': ', −{n} Frische für {what}',
  'A hot day is coming, but your heat tolerance is not measured yet, so nothing is deducted for heat.':
    'Ein heißer Tag kommt, aber deine Hitzeverträglichkeit ist noch nicht gemessen, also wird für die Hitze nichts abgezogen.',
  'How this is computed: {symbol} in {file}': 'So wird das berechnet: {symbol} in {file}',
  // The kinds of day and what they compete with, as the backend names them
  // (freshness_allocation: the archetypes and _DEMAND_LABEL).
  'structured key session (threshold/VO₂max intervals)': 'strukturierte Schlüsseleinheit (Schwellen- oder VO₂max-Intervalle)',
  'steady aerobic endurance ride': 'gleichmäßige Grundlagenfahrt',
  'off-road riding for terrain and handling, not for a power target': 'Fahren im Gelände für Technik und Fahrgefühl, ohne Wattziel',
  'upper-body and core strength with a mobility emphasis': 'Kraft für Oberkörper und Rumpf, mit Mobilität',
  'easy spin or a full rest day': 'lockeres Ausrollen oder ein ganzer Ruhetag',
  'the long off-road days they ride for': 'die langen Tage im Gelände, für die du fährst',
  'the next structured key session': 'die nächste strukturierte Schlüsseleinheit',
  'an event on the calendar': 'einen Termin im Kalender',
  'Each kind of day, scored on what you said matters to you, minus what it costs in the heat and in freshness you want for something else. The coach still places the sessions: your calendar, races and rest days come first.':
    'Jede Art von Tag, bewertet nach dem, was dir wichtig ist, abzüglich dessen, was sie bei Hitze und an Frische kostet, die du für anderes brauchst. Die Einheiten legt weiter der Coach: Kalender, Rennen und Ruhetage gehen vor.',
  'Each kind of day, scored on what you said matters to you, minus what it costs in freshness you want for something else. The coach still places the sessions: your calendar, races and rest days come first.':
    'Jede Art von Tag, bewertet nach dem, was dir wichtig ist, abzüglich dessen, was sie an Frische kostet, die du für anderes brauchst. Die Einheiten legt weiter der Coach: Kalender, Rennen und Ruhetage gehen vor.',
  // Navigation
  Coach: 'Coach',
  Progress: 'Fortschritt',
  'How your fitness and your efficiency develop over months':
    'Wie sich deine Fitness und deine Effizienz über Monate entwickeln',
  Settings: 'Einstellungen',
  'Expert mode ON — click to turn off': 'Expertenmodus AN — zum Ausschalten klicken',
  'Turn on Expert mode': 'Expertenmodus einschalten',
  Expert: 'Experte',
  'Sign out': 'Abmelden',
  // Sign in and registration
  'That code did not work. Please sign in again.': 'Der Code hat nicht funktioniert. Bitte melde dich erneut an.',
  'Welcome back': 'Willkommen zurück',
  'Your coach kept up while you were out.': 'Dein Coach war dran, während du weg warst.',
  'Rides synced, plan adjusted. Pick up the conversation wherever you left it.':
    'Fahrten synchronisiert, Plan angepasst. Mach im Gespräch weiter, wo du aufgehört hast.',
  'Two-Factor Code': 'Code für die Zwei-Faktor-Anmeldung',
  'Sign In': 'Anmelden',
  'Open your authenticator app and enter the current 6-digit code.':
    'Öffne deine Authenticator-App und gib den aktuellen 6-stelligen Code ein.',
  "Back to your coach, your plan and tomorrow's session.": 'Zurück zu deinem Coach, deinem Plan und der Einheit von morgen.',
  'Lost your phone? Enter one of your recovery codes instead.':
    'Handy verloren? Gib stattdessen einen deiner Wiederherstellungscodes ein.',
  'Trust this device for 30 days': 'Diesem Gerät 30 Tage vertrauen',
  'Verifying...': 'Wird geprüft …',
  Verify: 'Prüfen',
  'Back to sign in': 'Zurück zur Anmeldung',
  Email: 'E-Mail',
  Password: 'Passwort',
  'Your password': 'Dein Passwort',
  'Forgot your password?': 'Passwort vergessen?',
  'Login failed': 'Anmeldung fehlgeschlagen',
  'Signing in...': 'Anmeldung läuft …',
  'Need an account?': 'Noch kein Konto?',
  Register: 'Registrieren',
  'Free · No subscription': 'Kostenlos · kein Abo',
  'Closed test · by invitation only': 'Geschlossene Testphase · nur mit Einladung',
  'Invitations': 'Einladungen',
  'Sign-up is open on this server, so nobody needs a code. Set SIGNUP_INVITE_ONLY to make it a closed round.': 'Die Anmeldung ist auf diesem Server offen, niemand braucht einen Code. Setze SIGNUP_INVITE_ONLY, um eine geschlossene Runde daraus zu machen.',
  'For whom (only you see this)': 'Für wen (siehst nur du)',
  'e.g. Anna': 'z. B. Anna',
  'How many': 'Wie viele',
  'Create invitation': 'Einladung erstellen',
  'No invitations yet.': 'Noch keine Einladungen.',
  'Used {when}': 'Benutzt am {when}',
  'Not used yet': 'Noch nicht benutzt',
  'Link copied': 'Link kopiert',
  'Copy link': 'Link kopieren',
  'Withdraw invitation {code}': 'Einladung {code} zurückziehen',
  'Withdraw': 'Zurückziehen',
  'Could not load the invitations.': 'Die Einladungen ließen sich nicht laden.',
  'Could not create the invitations.': 'Die Einladungen ließen sich nicht erstellen.',
  'Could not withdraw the invitation.': 'Die Einladung ließ sich nicht zurückziehen.',
  'Could not copy the link. Select it and copy it by hand.': 'Der Link ließ sich nicht kopieren. Markiere ihn und kopiere ihn von Hand.',
  'Invitation code': 'Einladungscode',
  'Privacy policy': 'Datenschutz',
  'Legal notice': 'Impressum',
  'Legal': 'Rechtliches',
  'I have read the privacy policy and agree that my training and health data (heart rate, effort, how I feel) are processed to make my plan.': 'Ich habe die Datenschutzerklärung gelesen und willige ein, dass meine Trainings- und Gesundheitsdaten (Herzfrequenz, Anstrengung, wie es mir geht) für meinen Plan verarbeitet werden.',
  'Enter your name.': 'Gib deinen Namen ein.',
  'Enter your email address.': 'Gib deine E-Mail-Adresse ein.',
  'Choose a password that meets the rules under the field.': 'Wähle ein Passwort, das die Regeln unter dem Feld erfüllt.',
  'Enter the same password twice.': 'Gib zweimal dasselbe Passwort ein.',
  'Enter your invitation code.': 'Gib deinen Einladungscode ein.',
  'Please agree to the privacy policy.': 'Bitte stimme der Datenschutzerklärung zu.',
  'Read the privacy policy': 'Datenschutzerklärung lesen',
  'Report a problem': 'Problem melden',
  'Problem with Train Like a Pro': 'Problem mit Train Like a Pro',
  'From the invitation you were sent.': 'Aus der Einladung, die du bekommen hast.',
  'Start with the date you are training for.': 'Fang mit dem Datum an, für das du trainierst.',
  'Tell your coach what you are training for and how your weeks really look. The first plan lands a couple of minutes later.':
    'Erzähl deinem Coach, wofür du trainierst und wie deine Wochen wirklich aussehen. Der erste Plan kommt ein paar Minuten später.',
  'Create Account': 'Konto erstellen',
  'One account, and your training stays in sync on every device.':
    'Ein Konto, und dein Training ist auf jedem Gerät auf dem gleichen Stand.',
  Name: 'Name',
  'Your name': 'Dein Name',
  'Strong password': 'Sicheres Passwort',
  'Hold to show password': 'Gedrückt halten, um das Passwort zu zeigen',
  'Hold to show key': 'Gedrückt halten, um den Schlüssel zu zeigen',
  'At least 10 characters (a short phrase works)': 'Mindestens 10 Zeichen (ein kurzer Satz geht auch)',
  'Not just a few repeated characters': 'Nicht nur ein paar wiederholte Zeichen',
  'No common words, name, or email': 'Keine gängigen Wörter, kein Name, keine E-Mail',
  'Not “{part}” from your name or email': 'Nicht „{part}“ aus deinem Namen oder deiner E-Mail',
  'Password must be at least 10 characters.': 'Das Passwort muss mindestens 10 Zeichen lang sein.',
  'Password must not repeat a few characters.': 'Das Passwort darf nicht nur aus wenigen wiederholten Zeichen bestehen.',
  'Password must avoid common or app-related words.': 'Das Passwort darf keine gängigen oder app-bezogenen Wörter enthalten.',
  'Password must not include “{part}” from your name or email.': 'Das Passwort darf „{part}“ aus deinem Namen oder deiner E-Mail nicht enthalten.',
  'Your profile could not be loaded': 'Dein Profil konnte nicht geladen werden',
  'Try again': 'Erneut versuchen',
  // ai-trainer-ops#267
  'No connection to the server': 'Keine Verbindung zum Server',
  'Your coach is still thinking…': 'Dein Coach denkt noch nach …',
  'Stop waiting': 'Nicht mehr warten',
  'Stopped waiting. If your coach answers after all, the reply is here the next time the page loads.':
    'Nicht mehr gewartet. Antwortet dein Coach doch noch, steht die Antwort beim nächsten Laden der Seite hier.',
  'This is taking longer than usual. Check your connection and try again.':
    'Das dauert länger als sonst. Prüfe deine Verbindung und versuch es noch einmal.',
  'This page could not be loaded': 'Diese Seite konnte nicht geladen werden',
  'Nothing was changed. Try again, and if it happens again, check the connection.': 'Es wurde nichts geändert. Versuche es erneut, und wenn es wieder passiert, prüfe die Verbindung.',
  'Nothing was changed: your plan, races and settings are as you left them. This usually passes within a minute, for example during an update.': 'Es wurde nichts geändert: Plan, Rennen und Einstellungen sind, wie du sie verlassen hast. Das geht meist innerhalb einer Minute vorbei, etwa während eines Updates.',
  'Confirm password': 'Passwort bestätigen',
  'Repeat your password': 'Passwort wiederholen',
  'Hold to show confirmation password': 'Gedrückt halten, um die Wiederholung zu zeigen',
  'The two passwords do not match.': 'Die beiden Passwörter stimmen nicht überein.',
  'Passwords match.': 'Die Passwörter stimmen überein.',
  'Registration failed': 'Registrierung fehlgeschlagen',
  'Creating account...': 'Konto wird erstellt …',
  'Already have an account?': 'Schon ein Konto?',
  'Sign in': 'Anmelden',
  'Coaching built on your season': 'Coaching, das auf deiner Saison aufbaut',
  'Rides come in through intervals.icu': 'Fahrten kommen über intervals.icu',
  'Free, no subscription': 'Kostenlos, kein Abo',
  // Planning-rule notes (ai-trainer-ops#87)
  'Planning rule not met:': 'Planungsregel nicht eingehalten:',
  'the race week cuts too little volume': 'die Rennwoche nimmt zu wenig Umfang heraus',
  'no intensity is left before the race': 'vor dem Rennen bleibt keine Intensität',
  'a long session just before the race': 'eine lange Einheit kurz vor dem Rennen',
  'two hard days in a row': 'zwei harte Tage hintereinander',
  'a ride well beyond your longest recent one': 'eine Fahrt weit über deiner längsten der letzten Zeit',
  'intensity while you are ill or just getting back from it':
    'Intensität, während du krank bist oder gerade wieder einsteigst',
  'a session while you have a fever or are ill below the neck': 'eine Einheit, obwohl du Fieber hast oder unterhalb des Halses krank bist',
  'a session before a doctor has checked your warning sign': 'eine Einheit, bevor ein Arzt dein Warnzeichen abgeklärt hat',
  'hard work in the two-week build-up after a long fever':
    'harte Einheiten im zweiwöchigen Wiedereinstieg nach langem Fieber',
  'hard work in the month after glandular fever': 'harte Einheiten im Monat nach Pfeifferschem Drüsenfieber',
  // The fixed state chips under a reply (athlete_states).
  'Not ill: the illness is removed': 'Doch nicht krank: Die Krankheit ist gelöscht',
  'Cleared by a doctor: the plan goes on': 'Ärztlich freigegeben: Der Plan geht weiter',
  'Glandular fever cleared by a doctor: build up gradually':
    'Pfeiffersches Drüsenfieber ärztlich freigegeben: Steig langsam wieder ein',
  'intensity while you have been tired for days': 'Intensität, obwohl du seit Tagen müde bist',
  'intensity on a day you said you have less to give':
    'Intensität an einem Tag, an dem du weniger Kraft hast',
  'a recovery week with more hours than it should have': 'eine Erholungswoche mit mehr Stunden als vorgesehen',
  'more hours than there should be in the last two weeks before the race':
    'mehr Stunden als vorgesehen in den letzten zwei Wochen vor dem Rennen',
  'the week holds more hours than you said you have':
    'die Woche hat mehr Stunden, als du angegeben hast',
  // Confirming an address (#687)
  'Confirm your email address': 'Bestätige deine E-Mail-Adresse',
  'We sent a link to {email}.': 'Wir haben einen Link an {email} geschickt.',
  'Look for the subject "Confirm your Train Like a Pro account".':
    'Such nach dem Betreff „Bestätige dein Konto bei Train Like a Pro“.',
  'Not in your inbox? Look in the spam folder.': 'Nicht im Posteingang? Schau im Spam-Ordner nach.',
  "I've confirmed it, sign in": 'Bestätigt – jetzt anmelden',
  'Welcome': 'Willkommen',
  'Your coach is ready.': 'Dein Coach ist bereit.',
  'Sign in to see your first plan and meet your coach.':
    'Melde dich an, um deinen ersten Plan zu sehen und deinen Coach kennenzulernen.',
  'Your address is confirmed? Then sign in with it.': 'Adresse bestätigt? Dann melde dich damit an.',
  'Your address is confirmed. Sign in to meet your coach.':
    'Deine Adresse ist bestätigt. Melde dich an, um deinen Coach kennenzulernen.',
  'Please try again in a minute.': 'Bitte versuch es in einer Minute noch einmal.',
  'Send the link again': 'Link erneut senden',
  'This link is incomplete. Open it from the mail again.': 'Dieser Link ist unvollständig. Öffne ihn noch einmal aus der Mail.',
  'This link is no longer valid.': 'Dieser Link ist nicht mehr gültig.',
  'Confirm your address': 'Adresse bestätigen',
  'Address confirmed': 'Adresse bestätigt',
  'One click, then your coach.': 'Ein Klick, dann dein Coach.',
  'Confirming the address keeps the account yours and lets you reset its password.':
    'Mit der bestätigten Adresse bleibt das Konto deins, und du kannst sein Passwort zurücksetzen.',
  'Confirm your email': 'E-Mail bestätigen',
  'Email confirmed': 'E-Mail bestätigt',
  'Checking your link…': 'Dein Link wird geprüft …',
  'Your address is confirmed.': 'Deine Adresse ist bestätigt.',
  'to meet your coach.': ', um deinen Coach kennenzulernen.',
  'Send a new link to': 'Neuen Link senden an',
  'Send a new link': 'Neuen Link senden',
  // Plan history and the coach timeline
  'Your edit': 'Deine Änderung',
  'From our chat': 'Aus unserem Chat',
  'Suggestion for your next ride': 'Vorschlag für deine nächste Fahrt',
  'Your new plan': 'Dein neuer Plan',
  'Automatic adjustment': 'Automatische Anpassung',
  'Nightly plan check': 'Nächtliche Planprüfung',
  'After your ride': 'Nach deiner Fahrt',
  'Look at your imported rides': 'Blick auf deine importierten Fahrten',
  'Rebuilt from your imported rides': 'Neu aufgebaut aus deinen importierten Fahrten',
  // The headings of the coach's notes (ai-trainer-ops#258); "Recurring issues"
  // is with the learned traits below.
  'Schedule constraints': 'Zeitliche Rahmenbedingungen',
  'Fatigue & intensity response': 'Ermüdung und Reaktion auf Intensität',
  'Hydration, fueling & heat response': 'Trinken, Verpflegung und Hitze',
  'Preferred workout types': 'Bevorzugte Einheiten',
  'Psychological training tendencies': 'Psychologische Neigungen im Training',
  'FTP & target context': 'FTP und Zielwerte',
  'Race & event priorities': 'Rennen und Prioritäten',
  'Goals & motivations': 'Ziele und Motivation',
  'Race calendar': 'Rennkalender',
  'After a synced activity': 'Nach einer synchronisierten Aktivität',
  'Match you confirmed': 'Von dir bestätigte Zuordnung',
  'Activity you logged': 'Von dir eingetragene Aktivität',
  'Heart-rate targets removed': 'Herzfrequenz-Ziele entfernt',
  'Heart-rate targets follow your zones': 'Herzfrequenz-Ziele an deine Zonen angepasst',
  'Sessions back after the illness': 'Einheiten nach der Krankheit zurück',
  'Paused until a doctor has checked it': 'Pausiert bis zur ärztlichen Abklärung',
  'Eased or paused while you are ill': 'Lockerer oder pausiert, solange du krank bist',
  "Sessions back after the doctor's all-clear": 'Einheiten nach der ärztlichen Freigabe zurück',
  // A medication that blunts the heart rate, said in chat (ai-trainer-ops#184)
  'Heart-rate targets are off: your plan steers by effort and power':
    'Herzfrequenz-Ziele sind aus: Dein Plan richtet sich nach Anstrengung und Leistung',
  // A heart rate the athlete gives to train by, said in chat (ai-trainer-ops#449)
  'Your own heart-rate figures come first: the app sets none of its own':
    'Deine eigenen Pulswerte gehen vor: Die App setzt keine eigenen',
  'Heart-rate targets can come back in new sessions': 'Neue Einheiten dürfen wieder Herzfrequenz-Ziele haben',
  'Added {kind}{title}': 'Hinzugefügt: {kind}{title}',
  'Removed {kind}{title}': 'Entfernt: {kind}{title}',
  'No change': 'Keine Änderung',
  // A change in plain words (ai-trainer-ops#391 U5): "Ruhetag statt Ausdauer".
  '{to} instead of {from}': '{to} statt {from}',
  'now {to}': 'jetzt {to}',
  'no longer {from}': 'nicht mehr {from}',
  '“{title}”': '„{title}“',
  'marked as done': 'als erledigt markiert',
  'Minor adjustment': 'Kleine Anpassung',
  '{source}: suggested {change}, your version stayed': '{source}: vorgeschlagen war {change}, deine Version bleibt',
  'kept your version': 'deine Version blieb',
  '{n} changed': '{n} geändert',
  '{n} new': '{n} neu',
  '{n} dropped': '{n} gestrichen',
  'Your plan changed on {count} days ({parts})': 'Dein Plan hat sich an {count} Tagen geändert ({parts})',
  'Open question': 'Offene Frage',
  // The opening message says "Annahme": one word for one thing (ops#338 T7).
  'Coach hypothesis': 'Annahme des Coaches',
  'Suggested experiment': 'Vorgeschlagenes Experiment',
  // Raw session types, as stored
  endurance: 'Ausdauer',
  rest: 'Ruhetag',
  intervals: 'Intervalle',
  tempo: 'Tempo',
  race: 'Rennen',
  recovery: 'Erholung',
  strength: 'Kraft',
  workout: 'Einheit',
  // Forgotten password
  'The link could not be sent. Please try again.': 'Der Link ließ sich nicht senden. Bitte versuch es noch einmal.',
  'Back on the bike in a minute.': 'In einer Minute wieder auf dem Rad.',
  'We mail a link to the address you signed up with. It sets a new password and works once.':
    'Wir mailen einen Link an die Adresse, mit der du dich registriert hast. Er setzt ein neues Passwort und funktioniert einmal.',
  'Reset your password': 'Passwort zurücksetzen',
  'Resetting it by email is not possible on this server. Ask the person who invited you; they can reset it for you.':
    'Zurücksetzen per E-Mail geht auf diesem Server nicht. Frag die Person, die dich eingeladen hat; sie kann es für dich zurücksetzen.',
  'Check your spam folder if it does not arrive.': 'Schau in deinen Spam-Ordner, falls sie nicht ankommt.',
  'Send the link': 'Link senden',
  'The password could not be changed.': 'Das Passwort ließ sich nicht ändern.',
  'New password': 'Neues Passwort',
  'Choose a new password. Every device signed in to your account is signed out.':
    'Wähle ein neues Passwort. Jedes angemeldete Gerät wird abgemeldet.',
  'Set a new password': 'Neues Passwort setzen',
  'This link is incomplete. Open it from the mail again, or': 'Dieser Link ist unvollständig. Öffne ihn noch einmal aus der Mail, oder',
  'ask for a new one': 'fordere einen neuen an',
  'Your password is changed, and every session is signed out.': 'Dein Passwort ist geändert, und jede Sitzung ist abgemeldet.',
  'with the new one.': 'mit dem neuen.',
  'Confirm new password': 'Neues Passwort bestätigen',
  'Current password': 'Aktuelles Passwort',
  'Change password': 'Passwort ändern',
  'Sign in with the new password': 'Mit dem neuen Passwort anmelden',
  'The two new passwords differ.': 'Die beiden neuen Passwörter unterscheiden sich.',
  'A new password signs you out of every browser and device, including this one.': 'Ein neues Passwort meldet dich in jedem Browser und auf jedem Gerät ab, auch hier.',
  'Ask for a new link': 'Neuen Link anfordern',
  'Set the new password': 'Neues Passwort setzen',
  // Settings
  'Settings sections': 'Bereiche der Einstellungen',
  Profile: 'Profil',
  Activities: 'Aktivitäten',
  'Coach & AI': 'Coach & KI',
  'Account & security': 'Konto & Sicherheit',
  'Your data': 'Deine Daten',
  Language: 'Sprache',
  'Automatic (browser)': 'Automatisch (Browser)',
  English: 'English',
  Deutsch: 'Deutsch',
  'The interface follows your browser unless you choose here. Your coach answers in the language you write in.':
    'Die Oberfläche folgt deinem Browser, außer du wählst hier. Der Coach antwortet in der Sprache, in der du schreibst.',
  // Onboarding
  'Question {position} of {total}': 'Frage {position} von {total}',
  'Welcome, {name}!': 'Willkommen, {name}!',
  'Welcome, athlete!': 'Willkommen!',
  'Starting import …': 'Import startet …',
  // "Coach", as everywhere else in the app (#211; review of 2026-11-01, ai-trainer-ops#338 F11).
  'We have 4 short questions to get you started. No worries if you are unsure: talk to your coach later to adapt it, or change it in your settings.':
    'Wir haben 4 kurze Fragen für den Start. Keine Sorge, wenn du unsicher bist: Sprich später einfach mit deinem Coach, um etwas anzupassen, oder ändere es in den Einstellungen.',
  'Which sports should your plan include?': 'Welche Sportarten soll dein Plan enthalten?',
  Sports: 'Sportarten',
  'What are you training for?': 'Wofür trainierst du?',
  'Race prep adds a target date.': 'Mit Rennvorbereitung bekommt dein Plan ein Zieldatum.',
  'Race Prep': 'Rennvorbereitung',
  'Be ready for a specific race': 'Bereit für ein bestimmtes Rennen',
  'General Fitness': 'Allgemeine Fitness',
  'This can take a minute or two. Keep this page open.': 'Das kann ein, zwei Minuten dauern. Lass diese Seite offen.',
  'This is taking longer than usual. Keep this page open, your plan is still being written.':
    'Das dauert länger als üblich. Lass diese Seite offen, dein Plan wird noch geschrieben.',
  'Get fitter, without a race': 'Fitter werden, ohne Rennen',
  'Stay Healthy': 'Gesund bleiben',
  'Your goal without a race': 'Dein Ziel ohne Rennen',
  'Move regularly, without performance goals': 'Regelmäßig bewegen, ohne Leistungsziel',
  'Race Description': 'Beschreibung des Rennens',
  // Settings: the onboarding answers (ai-trainer-ops#202)
  'Your training': 'Dein Training',
  'What you answered when you started. Change it here or tell the coach in the chat; your plan follows.':
    'Was du zum Start angegeben hast. Ändere es hier oder sag es dem Coach im Chat; dein Plan zieht nach.',
  Level: 'Niveau',
  'Training for a race': 'Ich trainiere für ein Rennen',
  'No race': 'Kein Rennen',
  'Keep at least one sport.': 'Lass mindestens eine Sportart ausgewählt.',
  'Keep at least one training day.': 'Lass mindestens einen Trainingstag ausgewählt.',
  'Enter the race date.': 'Gib das Renndatum ein.',
  'Please sign in again.': 'Bitte melde dich erneut an.',
  'e.g. 80km gran fondo with 2000m climbing': 'z. B. 80-km-Gran-Fondo mit 2000 Höhenmetern',
  'When can you train?': 'Wann kannst du trainieren?',
  'A starting point, not a fixed rule: the coach plans on these days and learns from your training how much time you have. Tell the coach if a day generally works better for you than another, for example Monday rather than Tuesday, or if a week looks different.':
    'Ein Startpunkt, keine feste Regel: Der Coach plant an diesen Tagen und lernt aus deinem Training, wie viel Zeit du hast. Sag ihm, wenn dir ein Tag generell besser passt als ein anderer, zum Beispiel Montag statt Dienstag, oder wenn eine Woche anders aussieht.',
  'Training days': 'Trainingstage',
  'Days you can train': 'Tage, an denen du trainieren kannst',
  Mon: 'Mo',
  Tue: 'Di',
  Wed: 'Mi',
  Thu: 'Do',
  Fri: 'Fr',
  Sat: 'Sa',
  Sun: 'So',
  'Pick at least one day.': 'Wähle mindestens einen Tag.',
  'Optional: level, FTP, max heart rate': 'Optional: Niveau, FTP, maximale Herzfrequenz',
  'Skip these if you are not sure. The coach estimates them from your first sessions.':
    'Lass sie weg, wenn du unsicher bist. Der Coach schätzt sie aus deinen ersten Einheiten.',
  'Fitness Level': 'Fitnessniveau',
  Beginner: 'Einstieg',
  Intermediate: 'Fortgeschritten',
  Advanced: 'Erfahren',
  'Training < 1 year': 'Training < 1 Jahr',
  '1-3 years experience': '1–3 Jahre Erfahrung',
  '3+ years, racing or structured training': '3+ Jahre, Rennen oder strukturiertes Training',
  'Current FTP (watts)': 'Aktuelle FTP (Watt)',
  'Max Heart Rate (bpm)': 'Maximale Herzfrequenz (Schläge/min)',
  'e.g. {example}': 'z. B. {example}',
  'Analysing rides and generating your plan…': 'Fahrten werden ausgewertet, dein Plan wird erstellt …',
  'This takes about 30 seconds.': 'Das dauert etwa 30 Sekunden.',
  'How should we assess your fitness?': 'Wie sollen wir deine Fitness einschätzen?',
  'Choose one. Both lead to your plan.': 'Wähl eins von beiden. Beide führen zu deinem Plan.',
  'Connect intervals.icu': 'intervals.icu verbinden',
  'Imports your rides of the last six months and builds your plan from them.':
    'Importiert deine Fahrten der letzten sechs Monate und baut deinen Plan daraus.',
  'Continue the import': 'Import fortsetzen',
  'This runs by itself, so you can go on. Your coach tells you in the chat when your rides are in.':
    'Das läuft von allein, du kannst weitermachen. Dein Coach sagt dir im Chat, wenn deine Fahrten da sind.',
  'On Strava? Connect your Garmin, Wahoo or other device to intervals.icu (free) as well: rides that come only through Strava do not reach us.':
    'Bei Strava? Verbinde auch dein Garmin, Wahoo oder anderes Gerät mit intervals.icu (kostenlos): Fahrten, die nur über Strava kommen, erreichen uns nicht.',
  'Connect with Strava': 'Mit Strava verbinden',
  'Analyses your last 7 rides to estimate FTP and training zones.':
    'Wertet deine letzten 7 Fahrten aus, um FTP und Trainingszonen zu schätzen.',
  'Without for now': 'Erst mal ohne',
  'The coach starts from your answers and learns from the sessions you log.':
    'Der Coach startet mit deinen Antworten und lernt aus den Einheiten, die du einträgst.',
  'You can connect intervals.icu later in Settings.': 'intervals.icu kannst du später in den Einstellungen verbinden.',
  'Connect intervals.icu to continue, or choose “Without for now”.':
    'Verbinde intervals.icu, um weiterzumachen, oder wähl „Erst mal ohne“.',
  'Choose a way to continue.': 'Wähl einen Weg, um weiterzumachen.',
  'Connect Strava to continue with automatic activity analysis.': 'Verbinde Strava, um mit automatischer Auswertung weiterzumachen.',
  'Add your Gemini key': 'Füge deinen Gemini-Schlüssel hinzu',
  'This deployment does not provide a model, so your coach runs on your own Google Gemini key. It stays on this server, encrypted at rest, and is used only for your own plans and chats.':
    'Dieser Server stellt kein Modell bereit, deshalb läuft dein Coach mit deinem eigenen Google-Gemini-Schlüssel. Er bleibt verschlüsselt auf diesem Server und wird nur für deine eigenen Pläne und Chats verwendet.',
  'Get a key — it takes about two minutes': 'Schlüssel holen — das dauert etwa zwei Minuten',
  'Gemini API key': 'Gemini-API-Schlüssel',
  'The key works.': 'Der Schlüssel funktioniert.',
  'Testing…': 'Wird getestet …',
  'Test key': 'Schlüssel testen',
  'Saving…': 'Wird gespeichert …',
  'The session was not saved.': 'Die Einheit wurde nicht gespeichert.',
  'Save and continue': 'Speichern und weiter',
  'You can change or remove it later under Settings → AI Provider.':
    'Du kannst ihn später unter Einstellungen → Coach & KI ändern oder entfernen.',
  'Your coach needs a model to write a plan. Add your Gemini key below and we will carry on from here.':
    'Dein Coach braucht ein Modell, bevor er einen Plan schreiben kann. Füge unten deinen Gemini-Schlüssel hinzu, dann geht es hier weiter.',
  'The free coaching on this server is used up for now. Add your own Gemini key below and we will carry on from here.':
    'Das kostenlose Coaching auf diesem Server ist vorerst aufgebraucht. Füge unten deinen eigenen Gemini-Schlüssel hinzu, dann geht es hier weiter.',
  'Could not check the key.': 'Der Schlüssel ließ sich nicht prüfen.',
  'Saved, but this deployment still cannot reach a model with it.': 'Gespeichert, aber dieser Server erreicht damit noch kein Modell.',
  'Could not save the key.': 'Der Schlüssel ließ sich nicht speichern.',
  'Failed to generate plan.': 'Der Plan ließ sich nicht erstellen.',
  'Ready to Go!': 'Startklar!',
  'Review your inputs and generate your first 14-day plan.': 'Prüfe deine Angaben und erstelle deinen ersten 14-Tage-Plan.',
  Goal: 'Ziel',
  Time: 'Zeit',
  Assessment: 'Einschätzung',
  'Race Date': 'Renndatum',
  'Max HR': 'Max. HF',
  'intervals.icu (last 6 months)': 'intervals.icu (letzte 6 Monate)',
  'Strava (last 7 rides)': 'Strava (letzte 7 Fahrten)',
  Manual: 'Manuell',
  cycling: 'Radfahren',
  running: 'Laufen',
  'general fitness': 'allgemeine Fitness',
  beginner: 'Einstieg',
  intermediate: 'Fortgeschritten',
  advanced: 'Erfahren',
  'Generating your plan...': 'Dein Plan wird erstellt …',
  'Generate My 14-Day Training Plan': 'Meinen 14-Tage-Trainingsplan erstellen',
  Back: 'Zurück',
  'Analyse & Generate Plan': 'Auswerten & Plan erstellen',
  Continue: 'Weiter',
  // Connecting intervals.icu and Strava
  'Strava is not connected directly here. Connect your device to intervals.icu, then intervals.icu to this app: rides that reach intervals.icu only from Strava are not passed on.':
    'Strava wird hier nicht direkt verbunden. Verbinde dein Gerät mit intervals.icu und dann intervals.icu mit dieser App: Fahrten, die intervals.icu nur von Strava bekommt, gibt es nicht weiter.',
  'Could not start the Strava connection. Please try again.':
    'Die Verbindung zu Strava ließ sich nicht starten. Bitte versuch es noch einmal.',
  'Connected to Strava': 'Mit Strava verbunden',
  Disconnect: 'Trennen',
  'Connect Strava': 'Strava verbinden',
  'The key works, but there are no activities from the last month yet.':
    'Der Schlüssel funktioniert, aber aus dem letzten Monat gibt es noch keine Aktivitäten.',
  'The key works, but none of your rides from the last month can reach the coach yet.':
    'Der Schlüssel funktioniert, aber noch keine deiner Fahrten aus dem letzten Monat kommt beim Coach an.',
  '1 ride from the last month came to intervals.icu from Strava.':
    '1 Fahrt aus dem letzten Monat kam über Strava zu intervals.icu.',
  '{count} rides from the last month came to intervals.icu from Strava.':
    '{count} Fahrten aus dem letzten Monat kamen über Strava zu intervals.icu.',
  'Strava does not let intervals.icu pass those on, so the coach cannot see them.':
    'Strava erlaubt intervals.icu nicht, sie weiterzugeben, deshalb sieht der Coach sie nicht.',
  'New rides: in your intervals.icu settings, connect the device or app that records them (Garmin, Wahoo, Zwift, COROS, Suunto …). Strava can stay connected.':
    'Neue Fahrten: Verbinde in deinen intervals.icu-Einstellungen das Gerät oder die App, die sie aufzeichnet (Garmin, Wahoo, Zwift, COROS, Suunto …). Strava kann verbunden bleiben.',
  "Older rides: request your archive from Strava (Settings → My Account → Download or Delete Your Account). Then, in intervals.icu under Settings → Connections, choose Import All Strava Data and paste the download link from Strava's mail. The file is too big to upload.":
    'Ältere Fahrten: Fordere bei Strava dein Archiv an (Einstellungen → Mein Konto → Konto herunterladen oder löschen). Wähle dann in intervals.icu unter Einstellungen → Verbindungen „Alle Strava-Daten importieren“ und füge den Download-Link aus Stravas Mail ein. Hochladen lässt sich die Datei nicht, sie ist zu groß.',
  'In intervals.icu, connect the device or app that records your rides (Garmin, Wahoo, Zwift, COROS, Suunto …). Strava alone is not enough: intervals.icu may not pass on rides it gets from Strava.':
    'Verbinde in intervals.icu das Gerät oder die App, die deine Fahrten aufzeichnet (Garmin, Wahoo, Zwift, COROS, Suunto …). Strava allein reicht nicht: Fahrten, die intervals.icu von Strava bekommt, darf es nicht weitergeben.',
  'The key works: {count} activities from the last month found.':
    'Der Schlüssel funktioniert: {count} Aktivitäten aus dem letzten Monat gefunden.',
  'Enter an intervals.icu API key.': 'Gib einen intervals.icu-API-Schlüssel ein.',
  'Could not save the intervals.icu connection. Please check the credentials and try again.':
    'Die Verbindung zu intervals.icu ließ sich nicht speichern. Prüf die Zugangsdaten und versuch es noch einmal.',
  'Could not disconnect intervals.icu. Please try again.': 'intervals.icu ließ sich nicht trennen. Bitte versuch es noch einmal.',
  'Connected to intervals.icu': 'Mit intervals.icu verbunden',
  'intervals.icu did not accept this key. Disconnect, copy the whole API key again and reconnect.':
    'intervals.icu hat diesen Schlüssel nicht angenommen. Trenne die Verbindung, kopiere den ganzen API-Schlüssel noch einmal und verbinde neu.',
  'intervals.icu did not accept this key. Copy the whole API key again and paste it here.':
    'intervals.icu hat diesen Schlüssel nicht angenommen. Kopiere den ganzen API-Schlüssel noch einmal und füge ihn hier ein.',
  'The key is saved, but intervals.icu did not answer just now, so it is not checked yet. Your rides will sync once it is back.':
    'Der Schlüssel ist gespeichert, aber intervals.icu hat gerade nicht geantwortet, deshalb ist er noch nicht geprüft. Deine Fahrten kommen, sobald es wieder erreichbar ist.',
  'Step-by-step guide with screenshots': 'Anleitung mit Screenshots',
  'Open {link} and scroll down to {section}.': 'Öffne {link} und scroll nach unten zu {section}.',
  'your intervals.icu settings': 'deine intervals.icu-Einstellungen',
  'Copy the {field}. If the field is empty, generate one there.': 'Kopiere den {field}. Ist das Feld leer, erzeuge dort einen.',
  'Paste it below and connect. That is all: the key knows whose account it is.':
    'Füge ihn unten ein und verbinde. Das ist alles: Der Schlüssel weiß, wessen Konto es ist.',
  'API Key': 'API-Schlüssel',
  'Developer Settings': 'Entwicklereinstellungen',
  'Athlete ID and name (optional)': 'Konto-ID und Name (optional)',
  'Athlete ID': 'Konto-ID',
  'Athlete Name': 'Kontoname',
  'Leave blank for your own account': 'Leer lassen für dein eigenes Konto',
  'Saving...': 'Wird gespeichert …',
  // Workout page and day view
  'Change history': 'Änderungsverlauf',
  'Loading history…': 'Verlauf wird geladen …',
  'No recorded changes for this day yet.': 'Für diesen Tag sind noch keine Änderungen erfasst.',
  'Sessions on this day': 'Einheiten an diesem Tag',
  'This day': 'Dieser Tag',
  // The page is called "Coach" in the menu (ai-trainer-ops#391 U2).
  'Back to Coach': 'Zurück zum Coach',
  // A German example address in the e-mail fields (ai-trainer-ops#391 U2).
  'you@example.com': 'du@example.com',
  'This day is no longer part of your current plan, but its change history is still available.':
    'Dieser Tag gehört nicht mehr zu deinem aktuellen Plan, sein Änderungsverlauf ist aber noch da.',
  'Your Workout Log': 'Dein Trainingseintrag',
  'Duration: {minutes} min': 'Dauer: {minutes} min',
  'Avg Power: {watts}W': 'Ø Leistung: {watts} W',
  'Avg HR: {bpm} bpm': 'Ø HF: {bpm} Schläge/min',
  'Distance: {km} km': 'Distanz: {km} km',
  'NP: {watts} W': 'NP: {watts} W',
  'Your plan does not cover this day.': 'Dein Plan umfasst diesen Tag nicht.',
  'Peak Power: {watts}W': 'Spitzenleistung: {watts} W',
  'Effort: {level}/5 ({label})': 'Anstrengung: {level}/5 ({label})',
  'Coach is reviewing your session…': 'Der Coach sieht sich deine Einheit an …',
  "Coach's Feedback": 'Rückmeldung des Coaches',
  'Coach wants to know:': 'Der Coach möchte wissen:',
  'Log how it went': 'Eintragen, wie es lief',
  'Log Completed Workout': 'Absolvierte Einheit eintragen',
  'Rides your coach has a question about on this day': 'Fahrten an diesem Tag, zu denen dein Coach eine Frage hat',
  'A ride your coach has a question about on this day': 'Eine Fahrt an diesem Tag, zu der dein Coach eine Frage hat',
  'What you did this day': 'Was du an diesem Tag gemacht hast',
  'Edit the {sport} you entered on {date}': 'Deinen Eintrag ({sport}) vom {date} bearbeiten',
  'Delete the {sport} you entered on {date}': 'Deinen Eintrag ({sport}) vom {date} löschen',
  // The effort scale
  Easy: 'Locker',
  Moderate: 'Moderat',
  Hard: 'Hart',
  'Very Hard': 'Sehr hart',
  Max: 'Maximal',
  Controlled: 'Kontrolliert',
  Challenging: 'Fordernd',
  // Sport types as intervals.icu and Strava name them, lowercased
  ride: 'Radfahrt',
  virtualride: 'virtuelle Radfahrt',
  gravelride: 'Gravelfahrt',
  mountainbikeride: 'MTB-Fahrt',
  ebikeride: 'E-Bike-Fahrt',
  emountainbikeride: 'E-MTB-Fahrt',
  run: 'Lauf',
  trailrun: 'Traillauf',
  virtualrun: 'virtueller Lauf',
  walk: 'Spaziergang',
  hike: 'Wanderung',
  swim: 'Schwimmen',
  weighttraining: 'Krafttraining',
  yoga: 'Yoga',
  // The calendar and race events
  'Previous month': 'Voriger Monat',
  'Next month': 'Nächster Monat',
  'Calendar day {date}': 'Kalendertag {date}',
  missed: 'verpasst',
  'Add race': 'Rennen hinzufügen',
  // The chat's race offer where it asks (ai-trainer-ops#432).
  'You have a race on {from}. Is this the same one, now on {to}?':
    'Du hast ein Rennen am {from}. Ist es dasselbe, jetzt am {to}?',
  'Another race': 'Ein weiteres Rennen',
  'Remove this race': 'Dieses Rennen entfernen',
  'Removed. Your plan is rebuilt without it.': 'Entfernt. Dein Plan wird ohne das Rennen neu gebaut.',
  // The race form and what it stores (ai-trainer-ops#429).
  'Save race': 'Rennen speichern',
  'Delete race': 'Rennen löschen',
  'Race on {date}': 'Rennen am {date}',
  'Delete this race? Your plan is rebuilt without it.': 'Dieses Rennen löschen? Dein Plan wird ohne das Rennen neu gebaut.',
  'Your plan follows the change. Done and logged sessions stay.':
    'Dein Plan folgt der Änderung. Erledigte und erfasste Einheiten bleiben.',
  'Start (optional)': 'Start (optional)',
  'The race goes over': 'Das Rennen geht über',
  'a distance': 'eine Distanz',
  'a fixed time': 'eine feste Zeit',
  'Distance (optional)': 'Distanz (optional)',
  'Climb (optional)': 'Höhenmeter (optional)',
  'Expected time (optional)': 'Erwartete Zeit (optional)',
  'Expected distance (optional)': 'Erwartete Distanz (optional)',
  'Discipline (optional)': 'Disziplin (optional)',
  'Not given': 'Keine Angabe',
  'Still missing: {fields}': 'Es fehlt noch: {fields}',
  'about {duration}': 'etwa {duration}',
  '{elevation} m climbing': '{elevation} Höhenmeter',
  'Road race': 'Straßenrennen',
  Criterium: 'Kriterium',
  'Time trial': 'Zeitfahren',
  'Hill climb': 'Bergzeitfahren',
  Cyclocross: 'Cyclocross',
  'MTB cross-country (XC)': 'MTB Cross-Country (XC)',
  'MTB marathon': 'MTB-Marathon',
  'Road run': 'Straßenlauf',
  'Trail run': 'Traillauf',
  'Mountain run': 'Berglauf',
  'Cross-country run': 'Crosslauf',
  'Track race': 'Bahnlauf',
  'matched to plan': 'dem Plan zugeordnet',
  'ambiguous match': 'Zuordnung unklar',
  unmatched: 'nicht zugeordnet',
  unplanned: 'ungeplant',
  'Logged: {sport}{duration} ({status})': 'Erfasst: {sport}{duration} ({status})',
  '+{count} more': '+{count} weitere',
  'Open {label} planned workout': 'Geplante Einheit {label} öffnen',
  'Open planned workout': 'Geplante Einheit öffnen',
  '{date} at {time}': '{date} um {time}',
  Date: 'Datum',
  Distance: 'Distanz',
  Climb: 'Höhenmeter',
  New: 'Neu',
  'Could not save race event': 'Der Renntermin ließ sich nicht speichern',
  'Could not remove race event': 'Der Renntermin ließ sich nicht entfernen',
  // A race from the chat, or from "+ Add race" (ai-trainer-ops#175)
  Add: 'Eintragen',
  'Add a race on {date} to your calendar?': 'Ein Rennen am {date} in deinen Kalender eintragen?',
  'Move your race from {from} to {to}?': 'Dein Rennen vom {from} auf den {to} verschieben?',
  Move: 'Verschieben',
  'Could not move the race. Try again later.': 'Das Rennen ließ sich nicht verschieben. Versuch es später noch einmal.',
  'You have rebuilt your plan {count} times today. You can rebuild it again tomorrow.':
    'Du hast deinen Plan heute {count}-mal neu gebaut. Morgen geht es wieder.',
  // The server's refusal, word for word.
  'You have rebuilt your plan 6 times today. You can rebuild it again tomorrow.':
    'Du hast deinen Plan heute 6-mal neu gebaut. Morgen geht es wieder.',
  // Entering an activity, logging a session, uploading files
  // Planned is an Einheit, done and recorded an Aktivität (ai-trainer-ops#391 U2).
  'Log an activity': 'Aktivität eintragen',
  'Shall I enter this as an activity?': 'Soll ich das als Aktivität eintragen?',
  'No thanks': 'Nein, danke',
  'Entered.': 'Eingetragen.',
  '{minutes} min': '{minutes} min',
  '{km} km': '{km} km',
  '{watts} W NP': '{watts} W NP',
  // "Schläge/min" in German everywhere (ai-trainer-ops#391 U2).
  '{bpm} bpm': '{bpm} Schläge/min',
  'Was this a planned session?': 'War das eine geplante Einheit?',
  'Yes: {title} ({minutes} min)': 'Ja: {title} ({minutes} min)',
  'No, an extra session': 'Nein, eine zusätzliche Einheit',
  'Normalized power (W)': 'Normalisierte Leistung (W)',
  'Avg heart rate (bpm)': 'Ø Herzfrequenz (Schläge/min)',
  'Save session': 'Einheit speichern',
  'This day has not come yet.': 'Dieser Tag ist noch nicht da.',
  'Edit activity': 'Aktivität bearbeiten',
  'Enter it': 'Von Hand eintragen',
  'Upload a file': 'Datei hochladen',
  Ride: 'Radfahrt',
  Run: 'Lauf',
  Walk: 'Spaziergang',
  Day: 'Tag',
  Sport: 'Sportart',
  'Duration (minutes)': 'Dauer (Minuten)',
  'Distance (km)': 'Distanz (km)',
  'How hard was it?': 'Wie hart war es?',
  '{n} of 5 — {label}': '{n} von 5 — {label}',
  Notes: 'Notizen',
  'How did it feel?': 'Wie hat es sich angefühlt?',
  'Could not save the activity.': 'Die Aktivität ließ sich nicht speichern.',
  'Save changes': 'Änderungen speichern',
  'Exercises, sets, load, soreness, or anything the coach should know':
    'Übungen, Sätze, Gewichte, Muskelkater oder alles, was der Coach wissen sollte',
  'Upload files': 'Dateien hochladen',
  'A .fit file from your device, the .zip Garmin Connect gives you with “Export Original”, or a .gpx or .tcx export. Cycling, running and other sports.':
    'Eine .fit-Datei von deinem Gerät, die .zip-Datei, die Garmin Connect mit „Export Original“ liefert, oder ein .gpx- oder .tcx-Export. Radfahren, Laufen und andere Sportarten.',
  'Uploading…': 'Wird hochgeladen …',
  'Choose or drop .fit, .gpx, .tcx or .zip files': '.fit-, .gpx-, .tcx- oder .zip-Dateien wählen oder hierher ziehen',
  '{n} imported': '{n} importiert',
  // A ride's load in expert mode (ai-trainer-ops#311).
  'Load {value}': 'Belastung {value}',
  'Load ≈ {value}': 'Belastung ≈ {value}',
  'Load {how}': 'Belastung {how}',
  'taken from the import source': 'von der Importquelle übernommen',
  'estimated from your heart rate': 'aus deiner Herzfrequenz geschätzt',
  'estimated from the effort you logged': 'aus der eingetragenen Anstrengung geschätzt',
  'estimated from the duration only': 'nur aus der Dauer geschätzt',
  estimated: 'geschätzt',
  // A ride's load in a word, for everyone (ai-trainer-ops#313).
  'Load: {level}': 'Belastung: {level}',
  light: 'leicht',
  moderate: 'mittel',
  high: 'hoch',
  'Compared with your rides of the same sport in the last six weeks':
    'Verglichen mit deinen Einheiten derselben Sportart aus den letzten sechs Wochen',
  // What an imported file's load rests on (ai-trainer-ops#311).
  'Load estimated from your heart rate: the file has no power.':
    'Belastung aus deiner Herzfrequenz geschätzt: Die Datei enthält keine Leistung.',
  'Load estimated from the effort you logged for that day.':
    'Belastung aus der Anstrengung geschätzt, die du für den Tag eingetragen hast.',
  'Load estimated from the duration only: the file has neither power nor heart rate.':
    'Belastung nur aus der Dauer geschätzt: Die Datei enthält weder Leistung noch Herzfrequenz.',
  'Load estimated from the duration only. With your maximum heart rate in your profile, it would come from your heart rate.':
    'Belastung nur aus der Dauer geschätzt. Mit deiner maximalen Herzfrequenz im Profil käme sie aus deiner Herzfrequenz.',
  '{n} skipped': '{n} übersprungen',
  '{n} failed': '{n} fehlgeschlagen',
  'Upload failed': 'Hochladen fehlgeschlagen',
  'Open day': 'Tag öffnen',
  // Questions about a ride
  'this activity': 'diese Aktivität',
  'Which session was this?': 'Welche Einheit war das?',
  'Was this your planned session?': 'War das deine geplante Einheit?',
  // A ride that was a session planned on a nearby day (ai-trainer-ops#391 C6).
  'Looks like your session from {day} – count it as done?': 'Sieht aus wie deine Einheit von {day} – als erledigt zählen?',
  '{day} becomes a rest day instead.': '{day} wird dafür zum Ruhetag.',
  '“{title}” moves to {day} instead.': '„{title}“ rückt dafür auf {day}.',
  'Yes, count it': 'Ja, zählen',
  'No, it was something else': 'Nein, das war etwas anderes',
  'Counted. Your plan now has this session on {day}.': 'Gezählt. Dein Plan hat diese Einheit jetzt am {day}.',
  'Your plan has changed since, so nothing was moved.': 'Dein Plan hat sich inzwischen geändert, deshalb wurde nichts verschoben.',
  'Session you rode on another day': 'An einem anderen Tag gefahrene Einheit',
  'Added from our chat': 'Aus unserem Chat eingetragen',
  'More than one ride could be these sessions, so this was left for you rather than guessed.':
    'Mehrere Fahrten kommen für diese Einheiten infrage, deshalb entscheidest du, statt dass geraten wird.',
  'More than one ride could be this session, so this was left for you rather than guessed.':
    'Mehrere Fahrten kommen für diese Einheit infrage, deshalb entscheidest du, statt dass geraten wird.',
  'Match “{ride}” to {session}': '„{ride}“ {session} zuordnen',
  'Yes — {title}': 'Ja — {title}',
  'Matching it up and asking the coach to look…': 'Wird zugeordnet, der Coach schaut es sich an …',
  'Could not save that. Try again in a moment.': 'Das ließ sich nicht speichern. Versuch es gleich noch einmal.',
  'Noted — {answer}. Your coach will use that.': 'Notiert — {answer}. Dein Coach berücksichtigt das.',
  'What was this session?': 'Was war das für eine Einheit?',
  'There was not enough data to work it out, so your coach is asking rather than guessing.':
    'Die Daten reichten nicht, um es zu erkennen, deshalb fragt dein Coach, statt zu raten.',
  '“{ride}” was {purpose}': '„{ride}“ war {purpose}',
  'Skip the question about “{ride}”': 'Frage zu „{ride}“ überspringen',
  "I'd rather not say": 'Möchte ich nicht sagen',
  'Sweet-spot intervals': 'Sweet-Spot-Intervalle',
  'Threshold intervals': 'Schwellenintervalle',
  'VO2max intervals': 'VO2max-Intervalle',
  Sprints: 'Sprints',
  'Mixed intervals': 'Gemischte Intervalle',
  // The race countdown and the cold-start note
  'your target event': 'dein Zielevent',
  'Race day': 'Renntag',
  '1 day': '1 Tag',
  '{days} days': '{days} Tage',
  to: 'bis',
  'a race on {date}': 'ein Rennen am {date}',
  'a race': 'ein Rennen',
  '{hours} h a week': '{hours} h pro Woche',
  '{level} level': 'Niveau {level}',
  'Your plan starts from your answers': 'Dein Plan beginnt mit deinen Antworten',
  '{count} of {total} activities': '{count} von {total} Aktivitäten',
  // The week's progress line on the dashboard (ai-trainer-ops#391 U1).
  '{done} of {planned}': '{done} von {planned}',
  '{count} of {total} session': '{count} von {total} Einheit',
  '{count} of {total} sessions': '{count} von {total} Einheiten',
  'From {total} activities on, your coach learns from your rides, not only from your answers.':
    'Ab {total} Aktivitäten lernt dein Coach aus deinen Fahrten, nicht nur aus deinen Antworten.',
  // Before the answers the plan rests on; "Genutzt" read as a verb (ai-trainer-ops#223).
  'Based on': 'Grundlage',
  'For the first week the coach keeps it moderate: mostly easy endurance, at most one harder session. Every activity you sync or log replaces a guess with a measurement.':
    'In der ersten Woche hält der Coach es moderat: vor allem lockere Ausdauer, höchstens eine härtere Einheit. Jede Aktivität, die du synchronisierst oder einträgst, ersetzt eine Schätzung durch eine Messung.',
  'Your plan is rebuilt': 'Dein Plan ist neu gebaut',
  'Your plan is being adapted to your change …': 'Dein Plan wird an deine Änderung angepasst …',
  // A full sentence after the colon starts with a capital in German (ai-trainer-ops#391 U2).
  'Your plan is rebuilt: {reasons}.': 'Dein Plan ist neu gebaut: {reasons}.',
  'Done and logged sessions stay as they are.': 'Erledigte und eingetragene Einheiten bleiben, wie sie sind.',
  'Got it': 'Verstanden',
  'Added. Your plan is rebuilt toward it.': 'Eingetragen. Dein Plan wird darauf ausgerichtet neu gebaut.',
  'Moved. Your plan is rebuilt toward it.': 'Verschoben. Dein Plan wird darauf ausgerichtet neu gebaut.',
  'Once you add it, your plan is rebuilt toward this race. Done and logged sessions stay.':
    'Sobald du es einträgst, wird dein Plan auf dieses Rennen ausgerichtet neu gebaut. Erledigte und eingetragene Einheiten bleiben.',
  'your training days changed': 'deine Trainingstage haben sich geändert',
  'your FTP changed': 'deine FTP hat sich geändert',
  'there are new rides on record': 'es sind neue Fahrten da',
  'your race changed': 'dein Rennen hat sich geändert',
  'you answered my questions about you': 'du hast meine Fragen zu dir beantwortet',
  'the hours you can train changed': 'deine Trainingszeit hat sich geändert',
  'your sports changed': 'deine Sportarten haben sich geändert',
  'your level changed': 'dein Niveau hat sich geändert',
  'your goal changed': 'dein Ziel hat sich geändert',
  'it takes in all your settings, goals and races': 'er berücksichtigt alle deine Einstellungen, Ziele und Rennen',
  'The import stopped reporting its progress. Reload the page to see what arrived.':
    'Der Import meldet keinen Fortschritt mehr. Lade die Seite neu, um zu sehen, was angekommen ist.',
  'Give your coach your history': 'Gib deinem Coach deine bisherigen Fahrten',
  'More about this': 'Mehr dazu',
  'Rides from before you signed up count from day one: your plan then starts from what you actually did.':
    'Fahrten von vor deiner Anmeldung zählen ab dem ersten Tag: Dein Plan beginnt dann bei dem, was du wirklich gefahren bist.',
  'Import my last {months} months from intervals.icu': 'Meine letzten {months} Monate aus intervals.icu importieren',
  'Connect intervals.icu or Strava': 'intervals.icu oder Strava verbinden',
  'Upload past rides': 'Frühere Fahrten hochladen',
  'Strava brings in your last 24 months by itself once connected.':
    'Strava holt nach dem Verbinden deine letzten 24 Monate von selbst.',
  'Importing… {processed} of {total} activities': 'Wird importiert … {processed} von {total} Aktivitäten',
  'Garmin Connect: open a ride, then the gear menu, then “Export Original”. That gives a .zip with the .fit inside; upload it as it is.':
    'Garmin Connect: Fahrt öffnen, dann das Zahnrad-Menü, dann „Original exportieren“. Das ergibt eine .zip mit der .fit darin; lade sie einfach so hoch.',
  'Wahoo, Zwift and most bike computers save .fit files you can upload directly. Up to {n} files at a time; a larger selection is sent in parts.':
    'Wahoo, Zwift und die meisten Radcomputer speichern .fit-Dateien, die du direkt hochladen kannst. Bis zu {n} Dateien auf einmal; eine größere Auswahl wird in Teilen geschickt.',
  'Uploading… {done} of {total} files': 'Wird hochgeladen … {done} von {total} Dateien',
  '{n} imported before the error.': '{n} vor dem Fehler importiert.',
  'Importing…': 'Wird importiert …',
  'Your coach is rebuilding your plan from them…': 'Dein Coach baut deinen Plan daraus neu auf …',
  'Your coach rebuilt your plan from them. The chat says what changed.':
    'Dein Coach hat deinen Plan daraus neu aufgebaut. Im Chat steht, was sich geändert hat.',
  'Your coach rebuilt your plan from them. It came out the same.':
    'Dein Coach hat deinen Plan daraus neu aufgebaut. Er ist gleich geblieben.',
  // The history import's fixed sentences, sent by backend/services/import_jobs.py
  // (ai-trainer-ops#284; i18n/producers.test.ts holds the two in step).
  'intervals.icu no longer accepts your API key. Connect intervals.icu again in Settings.':
    'intervals.icu nimmt deinen API-Schlüssel nicht mehr an. Verbinde intervals.icu in den Einstellungen neu.',
  'intervals.icu did not answer. Try the import again in a few minutes.':
    'intervals.icu hat nicht geantwortet. Starte den Import in ein paar Minuten noch einmal.',
  'The import stopped with an error. Try it again; if it fails again, let us know.':
    'Der Import ist mit einem Fehler abgebrochen. Versuch es noch einmal; bricht er wieder ab, schreib uns.',
  'The import was interrupted, most likely by an update of the app. What arrived is kept; start the import again for the rest.':
    'Der Import wurde unterbrochen, wahrscheinlich durch ein Update der App. Was angekommen ist, bleibt; starte den Import noch einmal für den Rest.',
  'Could not be processed': 'Konnte nicht verarbeitet werden',
  'Your history from intervals.icu': 'Deine bisherigen Fahrten aus intervals.icu',
  // Settings: the power meter correction, expert mode (ai-trainer-ops#399)
  'Power meter correction': 'Powermeter-Korrektur',
  'If your power meter read wrong for a while, enter the period here. Every figure made from power is then corrected: load, fitness, the FTP estimate and the Efficiency Factor. What the meter measured stays stored, so you can change or delete an entry at any time.':
    'Hat dein Powermeter eine Zeit lang falsch gemessen, trag den Zeitraum hier ein. Dann wird alles korrigiert, was aus der Leistung berechnet wird: Belastung, Fitness, die FTP-Schätzung und der Efficiency Factor. Was der Powermeter gemessen hat, bleibt gespeichert. Du kannst einen Eintrag also jederzeit ändern oder löschen.',
  'No corrections entered.': 'Keine Korrekturen eingetragen.',
  'Power meter corrections': 'Powermeter-Korrekturen',
  'Mountain bike': 'Mountainbike',
  'Other bikes (road, gravel, indoor)': 'Andere Räder (Rennrad, Gravel, Rolle)',
  '{from} to {to}': '{from} bis {to}',
  'until {to}': 'bis {to}',
  'the meter {how}': 'der Powermeter {how}',
  'showed {amount} % too much': 'zeigte {amount} % zu viel an',
  'showed {amount} % too little': 'zeigte {amount} % zu wenig an',
  'Edit the correction {period}': 'Korrektur {period} bearbeiten',
  'Delete the correction {period}': 'Korrektur {period} löschen',
  'Add a correction': 'Korrektur hinzufügen',
  'Which bike': 'Welches Rad',
  'From (optional)': 'Von (optional)',
  'Empty: from your first ride.': 'Leer: ab deiner ersten Fahrt.',
  'Until, including that day': 'Bis einschließlich',
  'The power meter showed': 'Der Powermeter zeigte',
  'Deviation in percent': 'Abweichung in Prozent',
  'too much': 'zu viel',
  'too little': 'zu wenig',
  '{measured} W measured counts as {corrected} W.': 'Gemessene {measured} W zählen als {corrected} W.',
  'Save and recalculate': 'Speichern und neu berechnen',
  '1 ride recalculated.': '1 Fahrt neu berechnet.',
  '{count} rides recalculated.': '{count} Fahrten neu berechnet.',
  'Enter by how many percent the meter was off.': 'Gib an, um wie viel Prozent der Powermeter danebenlag.',
  'At most 100 % too much.': 'Höchstens 100 % zu viel.',
  'Less than 50 % too little.': 'Weniger als 50 % zu wenig.',
  'Enter the last day the meter was off.': 'Gib den letzten Tag an, an dem der Powermeter danebenlag.',
  'The start date must not be after the end date.': 'Das Startdatum darf nicht nach dem Enddatum liegen.',
  'Delete this correction? The rides it covers count as measured again.':
    'Diese Korrektur löschen? Die betroffenen Fahrten zählen dann wieder so, wie gemessen.',
  'This period overlaps another correction for the same kind of ride. Change that one instead.':
    'Dieser Zeitraum überschneidet sich mit einer anderen Korrektur für dieselbe Art von Rad. Ändere besser diese.',
  'No such power meter correction.': 'Diese Powermeter-Korrektur gibt es nicht mehr.',
  // A ride the correction covers, expert mode
  'power corrected': 'Leistung korrigiert',
  'Power corrected: the meter {how}.': 'Leistung korrigiert: Der Powermeter {how}.',
  // The same chosen on one ride, on its day (ai-trainer-ops#403)
  'Power corrected for this ride only: the meter {how}.': 'Leistung nur für diese Fahrt korrigiert: Der Powermeter {how}.',
  'This comes from a period in Settings.': 'Das kommt aus einem Zeitraum in den Einstellungen.',
  'Power correction switched off for this ride: the power counts as measured.':
    'Leistungskorrektur für diese Fahrt ausgeschaltet: Es zählt, was gemessen wurde.',
  'Power not corrected: it counts as measured.': 'Leistung nicht korrigiert: Es zählt, was gemessen wurde.',
  'Correct the power': 'Leistung korrigieren',
  'Change the correction': 'Korrektur ändern',
  'Power correction for this ride': 'Leistungskorrektur für diese Fahrt',
  'As in Settings': 'Wie in den Einstellungen',
  'This ride only': 'Nur diese Fahrt',
  'Do not correct': 'Nicht korrigieren',
  'If a period in Settings covers this ride, it applies.':
    'Liegt die Fahrt in einem Zeitraum aus den Einstellungen, gilt dieser.',
  'The ride counts as measured, even if a period in Settings covers it.':
    'Es zählt, was gemessen wurde, auch wenn die Fahrt in einem Zeitraum aus den Einstellungen liegt.',
  'Only a recorded bike ride with power can be corrected.':
    'Korrigieren lässt sich nur eine aufgezeichnete Radfahrt mit Leistungsdaten.',
  'Bike: {name}': 'Rad: {name}',
  'Power meter: {name}': 'Powermeter: {name}',
  'Measured NP {raw} W, counted {value} W.': 'Gemessen NP {raw} W, gewertet {value} W.',
  'Measured average {raw} W, counted {value} W.': 'Gemessen Ø {raw} W, gewertet {value} W.',
  // Settings: profile
  'Your profile, where your activities come from, the coach, and your account':
    'Dein Profil, woher deine Aktivitäten kommen, der Coach und dein Konto',
  'Display Name': 'Anzeigename',
  'Running Threshold Pace': 'Schwellenpace beim Laufen',
  'The pace you could hold for about an hour. Runs are scored against it instead of being estimated from heart rate, and your pace zones are cut from it. Leave it empty and we estimate it from your own maximal efforts — and say so rather than guess when there are not enough of them.':
    'Die Pace, die du etwa eine Stunde halten könntest. Läufe werden daran gemessen statt über die Herzfrequenz geschätzt, und deine Pace-Zonen leiten sich davon ab. Lässt du das Feld leer, schätzen wir sie aus deinen eigenen Maximalleistungen — und sagen es, statt zu raten, wenn es davon nicht genug gibt.',
  'Current threshold pace:': 'Aktuelle Schwellenpace:',
  'Running threshold pace': 'Schwellenpace beim Laufen',
  'Enter a pace as minutes and seconds per km, e.g. 4:10 or 4.10.':
    'Gib eine Pace als Minuten und Sekunden pro km ein, z. B. 4:10 oder 4.10.',
  'The power you could hold for about an hour. Rides are scored against it.':
    'Die Leistung, die du etwa eine Stunde halten könntest. Fahrten werden daran gemessen.',
  'Current FTP:': 'Aktuelle FTP:',
  'Please enter a valid positive FTP value in watts.': 'Bitte gib eine gültige, positive FTP in Watt ein.',
  'Body weight': 'Körpergewicht',
  'Optional. The coach needs it for climbs and watts per kilo, and asks for it there. Empty the field to remove it.':
    'Optional. Der Coach braucht es für Anstiege und Watt pro Kilo und fragt dort danach. Leere das Feld, um es zu entfernen.',
  'Body weight (kg)': 'Körpergewicht (kg)',
  'Enter your weight in kilograms, e.g. 70 or 68.5.': 'Gib dein Gewicht in Kilogramm ein, z. B. 70 oder 68,5.',
  'Year of birth': 'Geburtsjahr',
  'Optional. With your age the coach plans recovery and asks about your health when that matters. Empty the field to remove it.':
    'Optional. Mit deinem Alter plant der Coach die Erholung und fragt nach deiner Gesundheit, wo es darauf ankommt. Leere das Feld, um es zu entfernen.',
  'Enter the year you were born, e.g. 1968.': 'Gib dein Geburtsjahr ein, z. B. 1968.',
  'Recalculate metrics': 'Kennzahlen neu berechnen',
  'rebuilds TSS, CTL, ATL, and TSB for stored activities using the FTP entered above (or your current FTP if no value is entered). FTP estimates derived automatically from activity data are shown in the Athlete Progression chart on the Progress page (expert mode).':
    'berechnet TSS, CTL, ATL und TSB für gespeicherte Aktivitäten mit der oben eingetragenen FTP neu (oder mit deiner aktuellen FTP, wenn nichts eingetragen ist). Automatisch aus Aktivitätsdaten geschätzte FTP-Werte zeigt das Diagramm „Fitnessverlauf“ auf der Seite „Fortschritt“ (Expertenmodus).',
  'This operation {strong}. All historical training-stress values will be overwritten. A confirmation dialog will appear before any data is changed.':
    'Dieser Vorgang {strong}. Alle bisherigen Belastungswerte werden überschrieben. Bevor sich Daten ändern, erscheint eine Rückfrage.',
  'cannot be reversed': 'lässt sich nicht rückgängig machen',
  'Recalculating…': 'Wird neu berechnet …',
  'Recalculate TSS / ATL / CTL': 'TSS / ATL / CTL neu berechnen',
  'Recalculate TSS, ATL, CTL for stored activities?': 'TSS, ATL und CTL für gespeicherte Aktivitäten neu berechnen?',
  'This will overwrite all historical training stress values using {reference} as the reference. This operation cannot be reversed.':
    'Das überschreibt alle bisherigen Belastungswerte mit {reference} als Bezug. Das lässt sich nicht rückgängig machen.',
  'your current FTP': 'deiner aktuellen FTP',
  'Continue?': 'Fortfahren?',
  'Recalculated {count} activities using FTP {ftp} W.': '{count} Aktivitäten mit FTP {ftp} W neu berechnet.',
  'Done! Recalculated {count} activities using FTP {ftp} W.': 'Fertig! {count} Aktivitäten mit FTP {ftp} W neu berechnet.',
  'Recalculation failed. Please try again.': 'Die Neuberechnung ist fehlgeschlagen. Bitte versuch es noch einmal.',
  'Metrics recalculation failed. Please try again.':
    'Die Neuberechnung der Kennzahlen ist fehlgeschlagen. Bitte versuch es noch einmal.',
  'Heart Rate Settings': 'Herzfrequenz',
  'Max HR and resting HR are used for HR-based FTP estimation and training zones.':
    'Maximal- und Ruhepuls dienen der FTP-Schätzung über die Herzfrequenz und den Trainingszonen.',
  'Current:': 'Aktuell:',
  'Resting HR': 'Ruhepuls',
  'Or enter your age to estimate Max HR (220 − age):':
    'Oder gib dein Alter ein, um die maximale Herzfrequenz zu schätzen (220 − Alter):',
  'Estimated Max HR: {bpm} bpm': 'Geschätzte maximale Herzfrequenz: {bpm} Schläge/min',
  // The zones on the bike (ai-trainer-ops#449)
  'Your heart-rate zones on the bike': 'Deine Herzfrequenz-Zonen auf dem Rad',
  'Zone {n}': 'Zone {n}',
  'below {n} bpm': 'unter {n} Schläge/min',
  'From {count} of your own rides with power and heart rate.':
    'Aus {count} deiner eigenen Fahrten mit Leistung und Herzfrequenz.',
  'The upper zones are worked out towards your maximum heart rate.':
    'Die oberen Zonen sind zu deiner maximalen Herzfrequenz hin berechnet.',
  'With your maximum heart rate the app can work out the upper zones too.':
    'Mit deiner maximalen Herzfrequenz kann die App auch die oberen Zonen berechnen.',
  'Rough: fixed shares of your maximum heart rate. On easy rides, go by feel: you can still talk.':
    'Grob: feste Anteile deiner maximalen Herzfrequenz. Auf lockeren Fahrten zählt das Gefühl: Du kannst dich noch unterhalten.',
  'For zones from your own rides the app needs {needed} steady road rides of 45 minutes or more, with power and heart rate, over at least two weeks. It has {count}.':
    'Für Zonen aus deinen eigenen Fahrten braucht die App {needed} gleichmäßige Rennradfahrten ab 45 Minuten mit Leistung und Herzfrequenz, über mindestens zwei Wochen verteilt. Bisher sind es {count}.',
  'Your rides do not agree: at the same power your heart rate was far apart.':
    'Deine Fahrten widersprechen sich: Bei gleicher Leistung lag dein Puls weit auseinander.',
  'On two rides or more your heart rate went clearly above the maximum you entered. Please check it.':
    'Auf mindestens zwei Fahrten lag dein Puls deutlich über dem eingetragenen Maximum. Bitte prüf den Wert.',
  'The heart rate on your rides does not fit your FTP and your maximum heart rate. Please check both.':
    'Der Puls auf deinen Fahrten passt nicht zu deiner FTP und deiner maximalen Herzfrequenz. Bitte prüf beide Werte.',
  'You gave the coach heart rates of your own. They come first, and the app sets none in your plan.':
    'Du hast dem Coach eigene Pulswerte genannt. Sie gehen vor, und die App setzt keine in deinen Plan.',
  'If that is wrong or no longer applies, the app can set heart-rate targets from these zones again, from the next plan update on.':
    'Falls das nicht stimmt oder nicht mehr gilt, kann die App ab der nächsten Plan-Aktualisierung wieder Herzfrequenz-Ziele aus diesen Zonen setzen.',
  'Let the app set heart-rate targets again': 'App soll wieder Herzfrequenz-Ziele setzen',
  'That did not work. Please try again.': 'Das hat nicht geklappt. Bitte versuch es noch einmal.',
  'Resting Heart Rate (bpm)': 'Ruhepuls (Schläge/min)',
  'e.g. 55 (default: 60)': 'z. B. 55 (Standard: 60)',
  'Please enter a heart rate in beats per minute.': 'Bitte gib eine Herzfrequenz in Schlägen pro Minute ein.',
  'Please enter an age of at least 10.': 'Bitte gib ein Alter von mindestens 10 ein.',
  'Review your estimated FTP below and confirm to rebuild metrics.':
    'Prüfe unten deine geschätzte FTP und bestätige, um die Kennzahlen neu zu berechnen.',
  'No activity data available yet to estimate FTP — sync Strava first.':
    'Noch keine Aktivitätsdaten, um die FTP zu schätzen — synchronisiere zuerst Strava.',
  'Could not estimate FTP from heart rate. Please try again.':
    'Die FTP ließ sich nicht aus der Herzfrequenz schätzen. Bitte versuch es noch einmal.',
  'Step 2 — Confirm FTP before rebuilding metrics': 'Schritt 2 — FTP bestätigen, bevor die Kennzahlen neu berechnet werden',
  'Based on your activity history, your estimated FTP is {ftp}. You can adjust this value before recalculating all training-stress metrics (TSS, ATL, CTL, TSB).':
    'Nach deinem Aktivitätsverlauf liegt deine geschätzte FTP bei {ftp}. Du kannst den Wert anpassen, bevor alle Belastungskennzahlen (TSS, ATL, CTL, TSB) neu berechnet werden.',
  'Confirm & Recalculate': 'Bestätigen & neu berechnen',
  'This will overwrite all historical training-stress values and {strong}.':
    'Das überschreibt alle bisherigen Belastungswerte und {strong}.',
  // Settings: activities
  'Data Sources': 'Datenquellen',
  'How your rides get in through intervals.icu': 'So kommen deine Fahrten über intervals.icu',
  'Your rides come in through intervals.icu or as files (.fit, .gpx, .tcx). Rides that reach intervals.icu only through Strava do not reach us. Keys are stored encrypted at rest.':
    'Deine Fahrten kommen über intervals.icu oder als Dateien (.fit, .gpx, .tcx). Fahrten, die nur über Strava zu intervals.icu kommen, erreichen uns nicht. Schlüssel werden verschlüsselt gespeichert.',
  'Active source': 'Aktive Quelle',
  On: 'An',
  'Last sync cursor: {cursor}': 'Letzter Synchronisierungsstand: {cursor}',
  'none yet': 'noch keiner',
  'Turn on automatic sync with intervals.icu': 'Automatische Synchronisierung mit intervals.icu einschalten',
  'intervals.icu is the primary source, so activities are read from there. Strava stays connected and is used if you turn off intervals.icu sync.':
    'intervals.icu ist die Hauptquelle, deshalb kommen die Aktivitäten von dort. Strava bleibt verbunden und wird genutzt, wenn du die intervals.icu-Synchronisierung ausschaltest.',
  'Turn on automatic sync with Strava': 'Automatische Synchronisierung mit Strava einschalten',
  'Automatic Strava sync enabled.': 'Automatische Strava-Synchronisierung ist an.',
  'Automatic Strava sync disabled.': 'Automatische Strava-Synchronisierung ist aus.',
  'Could not save Strava sync setting. Please try again.':
    'Die Strava-Einstellung ließ sich nicht speichern. Bitte versuch es noch einmal.',
  'Automatic intervals.icu sync enabled.': 'Automatische intervals.icu-Synchronisierung ist an.',
  'Automatic intervals.icu sync disabled.': 'Automatische intervals.icu-Synchronisierung ist aus.',
  'Could not save intervals.icu sync setting. Please try again.':
    'Die intervals.icu-Einstellung ließ sich nicht speichern. Bitte versuch es noch einmal.',
  'Strava Activity Analysis': 'Auswertung der Strava-Aktivitäten',
  'Processed activities: {processed} / {total} ({pct}%) · {imported} imported':
    'Verarbeitete Aktivitäten: {processed} / {total} ({pct} %) · {imported} importiert',
  'Fetching activity list…': 'Aktivitätsliste wird geladen …',
  '{imported} imported, {skipped} skipped': '{imported} importiert, {skipped} übersprungen',
  'Import failed: {error}': 'Import fehlgeschlagen: {error}',
  'unknown error': 'unbekannter Fehler',
  Found: 'Gefunden',
  Processed: 'Verarbeitet',
  Imported: 'Importiert',
  Skipped: 'Übersprungen',
  'Some activities could not be imported': 'Einige Aktivitäten ließen sich nicht importieren',
  'Unnamed activity': 'Aktivität ohne Namen',
  '{n} more skipped activity not shown.': '{n} weitere übersprungene Aktivität nicht angezeigt.',
  '{n} more skipped activities not shown.': '{n} weitere übersprungene Aktivitäten nicht angezeigt.',
  'All processed activities imported successfully.': 'Alle verarbeiteten Aktivitäten wurden importiert.',
  'Enter a latitude between -90 and 90 and a longitude between -180 and 180.':
    'Gib einen Breitengrad zwischen -90 und 90 und einen Längengrad zwischen -180 und 180 ein.',
  'Not set yet — your weather outlook falls back to the last ride with GPS.':
    'Noch nicht gesetzt — die Wetteraussicht nimmt die letzte Fahrt mit GPS.',
  'Set by you. Automatic inference will not overwrite it.': 'Von dir gesetzt. Die automatische Erkennung überschreibt das nicht.',
  'Inferred from {count} clustered ride starts (confidence {confidence}). Set it here to override.':
    'Aus {count} gehäuften Startpunkten geschätzt (Sicherheit {confidence}). Setze ihn hier, um ihn festzulegen.',
  'Taken from your most recent ride with GPS. Set it here to make it permanent.':
    'Von deiner letzten Fahrt mit GPS übernommen. Setze ihn hier, damit er bleibt.',
  'Training location': 'Trainingsort',
  'Where your weather forecast is taken from. You can also just tell the coach “I mostly train near Freiburg now”.':
    'Von hier kommt deine Wettervorhersage. Du kannst dem Coach auch einfach sagen: „Ich trainiere jetzt meist bei Freiburg“.',
  'Loading…': 'Wird geladen …',
  'Place name': 'Ortsname',
  Latitude: 'Breitengrad',
  Longitude: 'Längengrad',
  'Coordinates (optional)': 'Koordinaten (optional)',
  'Enter a place name, such as the nearest town.': 'Gib einen Ortsnamen ein, zum Beispiel den nächsten Ort.',
  'That place could not be found just now. Check the name, or try the nearest town.':
    'Diesen Ort haben wir gerade nicht gefunden. Prüf den Namen oder versuch es mit dem nächsten Ort.',
  // Settings: coach and AI
  'AI Provider': 'KI-Anbieter',
  'Choose which server-side model powers your training plan and coach chat.':
    'Wähle, welches Modell auf dem Server deinen Trainingsplan und den Coach-Chat antreibt.',
  "This picks the model only. Requests run on the server's key by default — to have them billed to your own account instead, add a key under {link} above.":
    'Das wählt nur das Modell. Anfragen laufen standardmäßig über den Schlüssel des Servers — damit sie über dein eigenes Konto abgerechnet werden, füge oben unter {link} einen Schlüssel hinzu.',
  'Your AI Provider Key': 'Dein KI-Schlüssel',
  'The key works and is saved.': 'Der Schlüssel funktioniert und ist gespeichert.',
  'Failed to save key.': 'Der Schlüssel ließ sich nicht speichern.',
  'Key removed.': 'Schlüssel entfernt.',
  'Failed to remove key.': 'Der Schlüssel ließ sich nicht entfernen.',
  'Key validation failed.': 'Die Prüfung des Schlüssels ist fehlgeschlagen.',
  'The coach runs on this app’s key, so you need no key of your own. Add one only if you want your requests billed to your own account. A key is encrypted at rest and never returned in API responses.':
    'Der Coach läuft mit dem Schlüssel dieser App, du brauchst also keinen eigenen. Füge nur einen hinzu, wenn deine Anfragen über dein eigenes Konto abgerechnet werden sollen. Ein Schlüssel wird verschlüsselt gespeichert und nie in API-Antworten zurückgegeben.',
  'Supply your own API key so your AI requests are billed to your account. The key is encrypted at rest and never returned in API responses.':
    'Hinterlege deinen eigenen API-Schlüssel, damit deine KI-Anfragen über dein Konto abgerechnet werden. Der Schlüssel wird verschlüsselt gespeichert und nie in API-Antworten zurückgegeben.',
  'How to create a Google Gemini key': 'So erstellst du einen Google-Gemini-Schlüssel',
  'Free coaching allowance: {used}k of {total}k tokens used in the last {days} days. With your own key there is no limit.':
    'Kostenloses Coaching-Kontingent: {used}k von {total}k Tokens in den letzten {days} Tagen verbraucht. Mit eigenem Schlüssel gibt es keine Grenze.',
  'Key saved': 'Schlüssel gespeichert',
  'No key saved': 'Kein Schlüssel gespeichert',
  '{provider} API Key': '{provider}-API-Schlüssel',
  'Test and save key': 'Schlüssel testen und speichern',
  'Own key (optional)': 'Eigener Schlüssel (optional)',
  'Removing…': 'Wird entfernt …',
  'Remove key': 'Schlüssel entfernen',
  // Settings: account, security, data
  Account: 'Konto',
  'Signed in as {email}.': 'Angemeldet als {email}.',
  unknown: 'unbekannt',
  'Sign out everywhere': 'Überall abmelden',
  '“Sign out everywhere” also ends this browser. Use it if someone else may have your session.':
    '„Überall abmelden“ meldet auch diesen Browser ab. Nutze es, wenn jemand anderes deine Sitzung haben könnte.',
  'You will be signed out here as well and will need to sign in again. Any device you told us to remember for two-factor will have to show a code next time.':
    'Du wirst auch hier abgemeldet und musst dich neu anmelden. Jedes Gerät, das wir uns für die Zwei-Faktor-Anmeldung merken sollten, braucht beim nächsten Mal wieder einen Code.',
  'Confirm your password': 'Bestätige dein Passwort',
  'Could not sign out the other sessions': 'Die anderen Sitzungen ließen sich nicht abmelden',
  'Signing out…': 'Wird abgemeldet …',
  'Two-Factor Authentication': 'Zwei-Faktor-Anmeldung',
  'Ask for a code from your authenticator app when signing in, so a stolen password is not enough on its own.':
    'Bei der Anmeldung zusätzlich einen Code aus deiner Authenticator-App verlangen, damit ein gestohlenes Passwort allein nicht reicht.',
  'Save these recovery codes now': 'Speichere jetzt diese Wiederherstellungscodes',
  'They are shown once and cannot be retrieved later. Each works a single time, and they are the only way back in if you lose your phone.':
    'Sie werden nur einmal angezeigt und lassen sich später nicht abrufen. Jeder funktioniert genau einmal, und sie sind der einzige Weg zurück, wenn du dein Handy verlierst.',
  Copied: 'Kopiert',
  Copy: 'Kopieren',
  'I have saved them': 'Ich habe sie gespeichert',
  '{n} recovery code left': '{n} Wiederherstellungscode übrig',
  '{n} recovery codes left': '{n} Wiederherstellungscodes übrig',
  '{n} trusted device': '{n} vertrauenswürdiges Gerät',
  '{n} trusted devices': '{n} vertrauenswürdige Geräte',
  'No recovery codes left. If you lose your phone now, you will need server access to get back in — turn two-factor off and on again to get a fresh set.':
    'Keine Wiederherstellungscodes mehr. Verlierst du jetzt dein Handy, kommst du nur mit Zugriff auf den Server wieder hinein — schalte die Zwei-Faktor-Anmeldung aus und wieder ein, um neue zu bekommen.',
  'Revoking…': 'Wird widerrufen …',
  'Revoke trusted devices': 'Vertrauenswürdige Geräte widerrufen',
  'Turn off': 'Ausschalten',
  'Confirm your password to turn two-factor off': 'Bestätige dein Passwort, um die Zwei-Faktor-Anmeldung auszuschalten',
  'Could not turn it off': 'Das Ausschalten hat nicht geklappt',
  'Turning off…': 'Wird ausgeschaltet …',
  Confirm: 'Bestätigen',
  'Set up two-factor': 'Zwei-Faktor-Anmeldung einrichten',
  'Scan this with your authenticator app, then enter the code it shows.':
    'Scanne das mit deiner Authenticator-App und gib dann den angezeigten Code ein.',
  "Can't scan it?": 'Scannen klappt nicht?',
  'Enter this key by hand:': 'Gib diesen Schlüssel von Hand ein:',
  'Code from the app': 'Code aus der App',
  'That code did not work': 'Der Code hat nicht funktioniert',
  'Checking…': 'Wird geprüft …',
  'Setting up…': 'Wird eingerichtet …',
  'Turn on': 'Einschalten',
  'Your Data': 'Deine Daten',
  'Coach review': 'Coach-Review',
  'I agree that my chat messages, plan changes and rides of a week go to Google (Gemini API, USA), without my name and email, so the coach can be checked and improved. They include health data.':
    'Ich willige ein, dass meine Chatnachrichten, Planänderungen und Fahrten einer Woche ohne Name und E-Mail an Google (Gemini API, USA) gehen, damit der Coach geprüft und verbessert wird. Darunter sind Gesundheitsangaben.',
  'Agreed on {date} (version {version}). Untick to withdraw.':
    'Eingewilligt am {date} (Fassung {version}). Haken entfernen, um zu widerrufen.',
  'What happens with it': 'Was damit passiert',
  'Could not save your choice. Please try again.': 'Deine Auswahl ließ sich nicht speichern. Bitte versuch es noch einmal.',
  'Download everything stored about your account as one JSON file. Passwords, keys and access tokens are not included.':
    'Lade alles, was zu deinem Konto gespeichert ist, als eine JSON-Datei herunter. Passwörter, Schlüssel und Zugangstokens sind nicht enthalten.',
  Export: 'Export',
  'Export My Data': 'Meine Daten exportieren',
  'Export failed. Please try again.': 'Der Export ist fehlgeschlagen. Bitte versuch es noch einmal.',
  'Deletes your account and everything stored about it. It cannot be undone. Backups expire within 12 months. {link} if you want a copy.':
    'Löscht dein Konto und alles, was dazu gespeichert ist. Das lässt sich nicht rückgängig machen. Sicherungskopien laufen nach spätestens 12 Monaten aus. {link}, wenn du eine Kopie behalten willst.',
  'Export your data first': 'Exportiere vorher deine Daten',
  'Delete account…': 'Konto löschen …',
  'Enter your password to confirm.': 'Gib zur Bestätigung dein Passwort ein.',
  'Delete my account': 'Mein Konto löschen',
  'The account could not be deleted.': 'Das Konto ließ sich nicht löschen.',
  Saved: 'Gespeichert',
  'Could not save. Please try again.': 'Speichern fehlgeschlagen. Bitte versuch es noch einmal.',
  // What you train for, and how the balance moved
  Enjoyment: 'Freude',
  'Fitness gains': 'Fitnessgewinn',
  Consistency: 'Beständigkeit',
  Health: 'Gesundheit',
  'Race results': 'Rennergebnisse',
  Road: 'Straße',
  MTB: 'MTB',
  Gravel: 'Gravel',
  Indoor: 'Indoor',
  Gym: 'Fitnessstudio',
  'You set this.': 'Von dir gesetzt.',
  'The coach will not overwrite it.': 'Der Coach überschreibt das nicht.',
  'Inferred · {percent} confidence': 'Erschlossen · {percent} Sicherheit',
  'from “{snippet}”': 'aus „{snippet}“',
  'Move “{text}” up': '„{text}“ nach oben',
  'Move “{text}” down': '„{text}“ nach unten',
  'Remove “{text}”': '„{text}“ entfernen',
  'Loading your objective…': 'Dein Ziel wird geladen …',
  'Could not load your objective.': 'Dein Ziel ließ sich nicht laden.',
  'What You Train For': 'Wofür du trainierst',
  'What your coach takes as your goal decides which sessions come first. Your coach never overwrites what you set here.':
    'Was der Coach für dein Ziel hält, entscheidet, welche Einheiten vorgehen. Was du hier festlegst, überschreibt der Coach nie.',
  'Primary objective': 'Hauptziel',
  'e.g. Maximize enjoyable technical trail riding': 'z. B. möglichst viel Spaß auf technischen Trails',
  'Also matters': 'Auch wichtig',
  Objective: 'Ziel',
  'Add objective': 'Ziel hinzufügen',
  'Never trade away': 'Nie dafür aufgeben',
  Constraint: 'Grenze',
  'Add constraint': 'Grenze hinzufügen',
  Balance: 'Gewichtung',
  'How much each of these counts when the coach picks between two sessions. Pin one to fix it — the coach will keep learning the rest around it. Percentages are re-balanced to 100% when they are saved.':
    'Wie viel jeder Punkt zählt, wenn der Coach zwischen zwei Einheiten wählt. Fixiere einen, um ihn festzuhalten — den Rest lernt der Coach weiter darum herum. Beim Speichern werden die Prozente wieder auf 100 % ausgeglichen.',
  'Unpin {component}': '{component} lösen',
  'Pin {component}': '{component} fixieren',
  '{component} weight': 'Gewicht für {component}',
  'How you like to ride': 'Wie du gern fährst',
  'Learned from what you actually ride, not from what was planned. The coach uses it to pick between two sessions that would train you equally well.':
    'Gelernt aus dem, was du wirklich fährst, nicht aus dem Plan. Der Coach nutzt das, um zwischen zwei Einheiten zu wählen, die dich gleich gut trainieren würden.',
  'What moved this': 'Was das bewegt hat',
  'Could not load the history.': 'Der Verlauf ließ sich nicht laden.',
  'Nothing has moved your balance yet. It changes when you edit it, or when several weeks of riding argue for something different.':
    'Bisher hat nichts deine Gewichtung verschoben. Sie ändert sich, wenn du sie bearbeitest oder wenn mehrere Wochen Training für etwas anderes sprechen.',
  'You changed this': 'Von dir geändert',
  'Learned from your riding': 'Aus deinem Training gelernt',
  'because you rode a different discipline than the one prescribed': 'weil du eine andere Disziplin gefahren bist als vorgesehen',
  'because you rode off the plan rather than what it asked for': 'weil du abseits des Plans gefahren bist',
  'because you did the sessions the plan asked for': 'weil du die Einheiten des Plans gemacht hast',
  'because you have a race coming up': 'weil bei dir ein Rennen ansteht',
  // As older history rows still say it, from before the backend's wording was fixed.
  'because you has a race coming up': 'weil bei dir ein Rennen ansteht',
  '{component} stayed where you pinned it.': '{component} blieb, wo du es fixiert hast.',
  // Learned traits, hypotheses, questions, experiments, predictions
  'Failed to save change': 'Die Änderung ließ sich nicht speichern',
  'Failed to confirm trait': 'Die Eigenschaft ließ sich nicht bestätigen',
  'Failed to delete trait': 'Die Eigenschaft ließ sich nicht löschen',
  'Trait text cannot be empty': 'Die Eigenschaft darf nicht leer sein',
  'Delete this learned trait? The coach will forget it.': 'Diese gelernte Eigenschaft löschen? Der Coach vergisst sie.',
  'Edit trait': 'Eigenschaft bearbeiten',
  Save: 'Speichern',
  Confirmed: 'Bestätigt',
  'Needs validation': 'Muss geprüft werden',
  'A guess, the coach does not rely on it yet': 'Eine Vermutung, der Coach stützt sich noch nicht darauf',
  'From: “{words}”': 'Aus: „{words}“',
  'Updated {date} · confidence {percent}%': 'Aktualisiert {date} · Sicherheit {percent} %',
  'Confirm this trait': 'Diese Eigenschaft bestätigen',
  'Confirm trait': 'Eigenschaft bestätigen',
  'Edit this trait': 'Diese Eigenschaft bearbeiten',
  'Delete this trait': 'Diese Eigenschaft löschen',
  'Delete trait': 'Eigenschaft löschen',
  'Failed to confirm hypothesis': 'Die Hypothese ließ sich nicht bestätigen',
  'Failed to dismiss hypothesis': 'Die Hypothese ließ sich nicht verwerfen',
  'Failed to delete hypothesis': 'Die Hypothese ließ sich nicht löschen',
  'Delete this hypothesis? The coach will stop tracking it.': 'Diese Hypothese löschen? Der Coach verfolgt sie dann nicht mehr.',
  'confidence {percent}% · {count} observation': 'Sicherheit {percent} % · {count} Beobachtung',
  'confidence {percent}% · {count} observations': 'Sicherheit {percent} % · {count} Beobachtungen',
  'Confirm this hypothesis — it becomes a learned trait': 'Diese Hypothese bestätigen — sie wird zur gelernten Eigenschaft',
  'Confirm hypothesis': 'Hypothese bestätigen',
  'Dismiss this hypothesis': 'Diese Hypothese verwerfen',
  'Dismiss hypothesis': 'Hypothese verwerfen',
  'Delete this hypothesis': 'Diese Hypothese löschen',
  'Delete hypothesis': 'Hypothese löschen',
  'Failed to update question': 'Die Frage ließ sich nicht aktualisieren',
  'Failed to dismiss question': 'Die Frage ließ sich nicht verwerfen',
  'Failed to delete question': 'Die Frage ließ sich nicht löschen',
  'Delete this open question? The coach will stop tracking it.': 'Diese offene Frage löschen? Der Coach verfolgt sie dann nicht mehr.',
  'Evidence:': 'Belege:',
  'Needs:': 'Braucht:',
  '{count} observation': '{count} Beobachtung',
  '{count} observations': '{count} Beobachtungen',
  'Mark this question as answered': 'Diese Frage als beantwortet markieren',
  // A tapped answer among the learned facts (ai-trainer-ops#391 U2).
  'Asked “{question}”, you answered “{answer}”.': 'Auf die Frage „{question}“ hast du „{answer}“ geantwortet.',
  'Answer question': 'Frage beantworten',
  'Dismiss this question': 'Diese Frage verwerfen',
  'Dismiss question': 'Frage verwerfen',
  'Delete this question': 'Diese Frage löschen',
  'Delete question': 'Frage löschen',
  'Failed to update experiment': 'Das Experiment ließ sich nicht aktualisieren',
  'Failed to dismiss experiment': 'Das Experiment ließ sich nicht verwerfen',
  'Failed to delete experiment': 'Das Experiment ließ sich nicht löschen',
  'Delete this experiment? The coach will stop suggesting it.': 'Dieses Experiment löschen? Der Coach schlägt es dann nicht mehr vor.',
  'Mark this experiment as done': 'Dieses Experiment als erledigt markieren',
  'Complete experiment': 'Experiment abschließen',
  'Dismiss this experiment': 'Dieses Experiment verwerfen',
  'Dismiss experiment': 'Experiment verwerfen',
  'Delete this experiment': 'Dieses Experiment löschen',
  'Delete experiment': 'Experiment löschen',
  'Failed to update prediction': 'Die Vorhersage ließ sich nicht aktualisieren',
  'Failed to delete prediction': 'Die Vorhersage ließ sich nicht löschen',
  'Delete this prediction? The coach will stop tracking it.': 'Diese Vorhersage löschen? Der Coach verfolgt sie dann nicht mehr.',
  'Confirmed if: {outcome}': 'Bestätigt, wenn: {outcome}',
  'Outcome: {outcome}': 'Ergebnis: {outcome}',
  'confidence {percent}%': 'Sicherheit {percent} %',
  'check by {horizon}': 'prüfen bis {horizon}',
  'This prediction came true': 'Diese Vorhersage ist eingetroffen',
  'Mark prediction correct': 'Vorhersage als richtig markieren',
  'This prediction did not hold — confidence reduced': 'Diese Vorhersage hat nicht gehalten — Sicherheit verringert',
  'Mark prediction incorrect': 'Vorhersage als falsch markieren',
  'Delete this prediction': 'Diese Vorhersage löschen',
  'Delete prediction': 'Vorhersage löschen',
  'Clear all coaching memory? Your coach will forget everything learned about you. This cannot be undone.':
    'Das ganze Coaching-Gedächtnis löschen? Der Coach vergisst alles, was er über dich gelernt hat. Das lässt sich nicht rückgängig machen.',
  'Fatigue response': 'Reaktion auf Ermüdung',
  'Fueling hydration': 'Verpflegung und Trinken',
  'Preferred workouts': 'Bevorzugte Einheiten',
  'Recurring issues': 'Wiederkehrende Probleme',
  'Psychological tendencies': 'Psychologische Neigungen',
  'Goals motivation': 'Ziele und Motivation',
  'Coaching risk': 'Coaching-Risiko',
  General: 'Allgemein',
  'Performance model': 'Leistungsmodell',
  'Weather preference': 'Wettervorlieben',
  'Learned Athlete Traits': 'Gelernte Eigenschaften',
  'Patterns the coach has learned about you. Review, correct, confirm, or remove anything that looks wrong — changes are reflected in future coach advice.':
    'Muster, die der Coach über dich gelernt hat. Prüfe, korrigiere, bestätige oder entferne, was falsch aussieht — Änderungen fließen in künftige Ratschläge ein.',
  'Loading traits…': 'Eigenschaften werden geladen …',
  'Could not load learned traits.': 'Die gelernten Eigenschaften ließen sich nicht laden.',
  'No learned traits yet. Patterns your coach notices while you chat show up here.':
    'Noch keine gelernten Eigenschaften. Was dein Coach im Chat bemerkt, erscheint hier.',
  Facts: 'Fakten',
  'Stable values measured or stated about you — e.g. FTP, max heart rate, weight.':
    'Feste Werte, gemessen oder von dir genannt — z. B. FTP, maximale Herzfrequenz, Gewicht.',
  Observations: 'Beobachtungen',
  'Patterns of repeated behaviour the coach inferred from your training — treated as tendencies, not certainties.':
    'Wiederkehrende Muster, die der Coach aus deinem Training erschlossen hat — behandelt als Neigungen, nicht als Gewissheiten.',
  'Working Hypotheses': 'Arbeitshypothesen',
  "Testable ideas the coach is tracking but hasn't confirmed yet. Confirm one to turn it into a learned trait, or dismiss it if it doesn't hold up.":
    'Überprüfbare Ideen, die der Coach verfolgt, aber noch nicht bestätigt hat. Bestätige eine, um sie zur gelernten Eigenschaft zu machen, oder verwirf sie, wenn sie nicht hält.',
  'Open Questions': 'Offene Fragen',
  "Things the coach can't answer yet and is actively tracking. Each shows the evidence so far and what it still needs. Questions close on their own once enough evidence exists — or mark one answered or dismiss it.":
    'Was der Coach noch nicht beantworten kann und aktiv verfolgt. Jede Frage zeigt die bisherigen Belege und was noch fehlt. Fragen schließen sich von selbst, sobald genug Belege da sind — oder markiere eine als beantwortet oder verwirf sie.',
  'Suggested Experiments': 'Vorgeschlagene Experimente',
  'Where unsure, your coach suggests a small experiment to settle the question with data instead of guessing. Run one, then mark it done or dismiss it.':
    'Wo der Coach unsicher ist, schlägt er ein kleines Experiment vor, um die Frage mit Daten zu klären statt zu raten. Mach eines und markiere es dann als erledigt oder verwirf es.',
  Predictions: 'Vorhersagen',
  'The predictions still open. A new one names a number the app computes and a due date, and the app checks it on that date.':
    'Die noch offenen Vorhersagen. Eine neue nennt eine Zahl, die die App berechnet, und einen Stichtag, an dem die App sie prüft.',
  'checked by the app on {date}': 'prüft die App am {date}',
  // Expert mode: predicted → what happened (ai-trainer-ops#383)
  'Predicted → what happened': 'Vorhergesagt → eingetreten',
  'Each prediction names a number the app computes. On the due date the app checks it, not the coach.':
    'Jede Vorhersage nennt eine Zahl, die die App berechnet. Am Stichtag prüft die App sie, nicht der Coach.',
  '{correct} of {checked} checked predictions came true ({percent}%).':
    '{correct} von {checked} geprüften Vorhersagen sind eingetroffen ({percent} %).',
  'None checked yet. The hit rate shows from {from} checked predictions on.':
    'Noch keine geprüft. Die Trefferquote erscheint ab {from} geprüften Vorhersagen.',
  '{checked} prediction checked so far. The hit rate shows from {from} checked predictions on.':
    'Bisher {checked} Vorhersage geprüft. Die Trefferquote erscheint ab {from} geprüften Vorhersagen.',
  '{checked} predictions checked so far. The hit rate shows from {from} checked predictions on.':
    'Bisher {checked} Vorhersagen geprüft. Die Trefferquote erscheint ab {from} geprüften Vorhersagen.',
  Hit: 'Treffer',
  Miss: 'Daneben',
  'Not checkable': 'Nicht prüfbar',
  'stated {percent}%': 'angegeben {percent} %',
  'actual {value}': 'tatsächlich {value}',
  'no value that day': 'kein Wert an dem Tag',
  'Cycling CTL': 'CTL Radfahren',
  'Running CTL': 'CTL Laufen',
  'Walking CTL': 'CTL Gehen',
  'Estimated FTP': 'Geschätzte FTP',
  'Threshold pace': 'Schwellenpace',
  'Critical speed': 'Kritische Geschwindigkeit',
  'Training hours in the 7 days to that date': 'Trainingsstunden in den 7 Tagen bis dahin',
  '{subject} at least {value}': '{subject} mindestens {value}',
  '{subject} at most {value}': '{subject} höchstens {value}',
  '{subject} {value} or faster': '{subject} {value} oder schneller',
  '{subject} {value} or slower': '{subject} {value} oder langsamer',
  'Privacy Controls': 'Datenschutz',
  'Learn from conversations': 'Aus Gesprächen lernen',
  'When enabled, your coach updates the memory after each chat. When disabled, no new patterns are stored and existing memory is not used in coach responses.':
    'Wenn eingeschaltet, aktualisiert der Coach sein Gedächtnis nach jedem Chat. Wenn ausgeschaltet, werden keine neuen Muster gespeichert und das vorhandene Gedächtnis fließt nicht in die Antworten ein.',
  'Memory updates are disabled. The coach will not learn from new conversations and will not use stored patterns in responses.':
    'Das Gedächtnis ist ausgeschaltet. Der Coach lernt nicht aus neuen Gesprächen und nutzt gespeicherte Muster nicht in seinen Antworten.',
  "Coach's memory": 'Gedächtnis des Coaches',
  'Download what your coach has learned about you as a file, or clear the whole memory.':
    'Lade als Datei herunter, was dein Coach über dich gelernt hat, oder lösche das ganze Gedächtnis.',
  'Export my memory': 'Mein Gedächtnis exportieren',
  'Clear all memory': 'Ganzes Gedächtnis löschen',
  'All coaching memory cleared.': 'Das ganze Coaching-Gedächtnis ist gelöscht.',
  // The long-term athlete model, the performance model, conversation import
  'Pacing quality': 'Pacing',
  'e.g. even pacing on long efforts': 'z. B. gleichmäßiges Pacing bei langen Belastungen',
  'Recovery ability': 'Erholungsfähigkeit',
  'e.g. recovers within a day': 'z. B. erholt sich innerhalb eines Tages',
  'Threshold durability': 'Ausdauer an der Schwelle',
  'e.g. holds threshold ~30 min': 'z. B. hält die Schwelle ~30 min',
  'Heat tolerance': 'Hitzeverträglichkeit',
  'e.g. fades above 28°C': 'z. B. lässt über 28 °C nach',
  'Preferred training style': 'Bevorzugter Trainingsstil',
  'e.g. structured intervals': 'z. B. strukturierte Intervalle',
  Strengths: 'Stärken',
  '(one per line)': '(einer pro Zeile)',
  'Could not save the athlete model.': 'Das Athletenmodell ließ sich nicht speichern.',
  'Could not refresh from training history.': 'Die Aktualisierung aus dem Trainingsverlauf ist fehlgeschlagen.',
  'Long-term athlete model': 'Langfristiges Athletenmodell',
  'Refresh from training': 'Aus dem Training aktualisieren',
  'Durable physiology & performance the coach uses as stable knowledge. The coach refreshes this from your training history; you can correct it.':
    'Dauerhafte Physiologie und Leistung, die der Coach als festes Wissen nutzt. Er aktualisiert das aus deinem Trainingsverlauf; du kannst es korrigieren.',
  'Could not load the athlete model.': 'Das Athletenmodell ließ sich nicht laden.',
  'FTP (watts)': 'FTP (Watt)',
  Summary: 'Zusammenfassung',
  'Coach confidence: {percent}%': 'Sicherheit des Coaches: {percent} %',
  'updated {date}': 'aktualisiert {date}',
  'Threshold (FTP)': 'Schwelle (FTP)',
  'Maximal aerobic power': 'Maximale aerobe Leistung',
  'Fractional utilization': 'Ausschöpfung',
  'Aerobic endurance': 'Aerobe Ausdauer',
  'Fatigue resistance': 'Ermüdungsresistenz',
  'Anaerobic capacity': 'Anaerobe Kapazität',
  'Threshold utilization': 'Ausschöpfung an der Schwelle',
  'VO₂max / aerobic ceiling': 'VO₂max / aerobe Obergrenze',
  'Endurance durability': 'Ausdauerfestigkeit',
  'Not enough data': 'Zu wenig Daten',
  'high confidence': 'hohe Sicherheit',
  'moderate confidence': 'mittlere Sicherheit',
  'low confidence': 'geringe Sicherheit',
  'Confidence {pct} percent, {label}': 'Sicherheit {pct} Prozent, {label}',
  High: 'Hoch',
  'Above Average': 'Überdurchschnittlich',
  Developing: 'Im Aufbau',
  Fades: 'Lässt nach',
  Unknown: 'Unbekannt',
  'Plausible range:': 'Plausibler Bereich:',
  'Still missing:': 'Fehlt noch:',
  'Test that would settle it:': 'Test, der es klären würde:',
  'Likely current limiter: {label}': 'Wahrscheinlicher Engpass: {label}',
  'Why:': 'Warum:',
  'But note:': 'Aber:',
  'Could also be:': 'Könnte auch sein:',
  'Coach’s understanding': 'Was der Coach verstanden hat',
  Refresh: 'Aktualisieren',
  'What the coach infers about your physiology from your own rides. These are estimates with a confidence, not measured facts — ask the coach “why?” to see the reasoning.':
    'Was der Coach aus deinen eigenen Fahrten über deine Physiologie schließt. Das sind Schätzungen mit einer Sicherheit, keine gemessenen Fakten — frag den Coach „warum?“, um die Begründung zu sehen.',
  'Could not load the performance model.': 'Das Leistungsmodell ließ sich nicht laden.',
  'Not enough training data yet. Once a few rides with power are analysed, the coach will start building a model of your strengths and limiter.':
    'Noch zu wenig Trainingsdaten. Sobald ein paar Fahrten mit Leistung ausgewertet sind, baut der Coach ein Modell deiner Stärken und deines Engpasses auf.',
  'Inferred attributes': 'Erschlossene Eigenschaften',
  'Working hypotheses': 'Arbeitshypothesen',
  'Derived from {rides} rides over ~{days} days.': 'Abgeleitet aus {rides} Fahrten über ~{days} Tage.',
  'Derived from {rides} rides.': 'Abgeleitet aus {rides} Fahrten.',
  'Failed to save trait': 'Die Eigenschaft ließ sich nicht speichern',
  'Accept and store this trait': 'Diese Eigenschaft übernehmen und speichern',
  'Accept candidate': 'Vorschlag übernehmen',
  'Reject this candidate': 'Diesen Vorschlag ablehnen',
  'Reject candidate': 'Vorschlag ablehnen',
  'Failed to extract traits': 'Es ließen sich keine Eigenschaften herausziehen',
  'Import Coach Conversations': 'Coach-Gespräche importieren',
  'Paste a past coaching conversation. The coach will suggest durable traits and preferences to learn — you choose which to keep before anything is saved.':
    'Füge ein früheres Coaching-Gespräch ein. Der Coach schlägt dauerhafte Eigenschaften und Vorlieben vor — du wählst aus, was bleibt, bevor etwas gespeichert wird.',
  'Conversation transcript': 'Gesprächsverlauf',
  'Paste your historical coaching conversation here…': 'Füge hier dein früheres Coaching-Gespräch ein …',
  'Extracting…': 'Wird ausgewertet …',
  'Extract traits': 'Eigenschaften herausziehen',
  'No durable traits found in that conversation.': 'In diesem Gespräch wurden keine dauerhaften Eigenschaften gefunden.',
  'Review candidates ({count})': 'Vorschläge prüfen ({count})',
  // Behind "More" on the dashboard: predictions and the expert progression chart
  'More: predictions and details': 'Mehr: Vorhersagen und Details',
  'Consumed tokens': 'Verbrauchte Tokens',
  "Your coach's track record": 'Die Bilanz deines Coaches',
  'Your coach made {n} checkable predictions about you.': 'Dein Coach hat {n} überprüfbare Vorhersagen über dich gemacht.',
  '{correct} came true ({percent}%)': 'Eingetroffen: {correct} ({percent} %)',
  ', none missed so far.': ', bisher keine daneben.',
  'The {n} it got wrong': 'Die {n}, bei denen er danebenlag',
  'What happened instead: {outcome}': 'Was stattdessen passiert ist: {outcome}',
  'not recorded': 'nicht erfasst',
  'Downloading… {processed}/{total}': 'Wird geladen … {processed}/{total}',
  'Downloading activities…': 'Aktivitäten werden geladen …',
  'Done!': 'Fertig!',
  Recalculate: 'Neu berechnen',
  'Athlete Progression': 'Fitnessverlauf',
  'Come back after your next analysis to see your fitness progression chart.':
    'Schau nach deiner nächsten Auswertung wieder vorbei, dann siehst du hier deinen Fortschritt.',
  '{n} data points': '{n} Datenpunkte',
  'Fatigue (ATL)': 'Ermüdung (ATL)',
  'FTP History (W)': 'FTP-Verlauf (W)',
  'Threshold HR History (bpm)': 'Verlauf der Schwellen-HF (Schläge/min)',
  'Training Load (CTL / ATL / TSB)': 'Trainingsbelastung (CTL / ATL / TSB)',
  'FTP in Watts': 'FTP in Watt',
  'Threshold HR in bpm': 'Schwellen-HF in Schlägen/min',
  'Training stress score': 'Trainingsbelastung',
  'Updated after each Strava activity analysis. CTL = fitness (42-day avg), ATL = fatigue (7-day avg), TSB = form (CTL − ATL).':
    'Aktualisiert nach jeder Auswertung einer Aktivität. CTL = Fitness (42-Tage-Schnitt), ATL = Ermüdung (7-Tage-Schnitt), TSB = Form (CTL − ATL).',
  'Import failed': 'Import fehlgeschlagen',
  'Recalculation failed': 'Neuberechnung fehlgeschlagen',
  // Shown with a server message or in its place
  '{reason} Please sign in again.': '{reason} Bitte melde dich erneut an.',
  'The activity could not be opened.': 'Die Aktivität ließ sich nicht öffnen.',
  'The activity could not be deleted.': 'Die Aktivität ließ sich nicht löschen.',
  // What the server says, word for word (checked against the backend in i18n.test.tsx)
  'Could not reach the server. Check your connection and try again.':
    'Der Server ist nicht erreichbar. Prüf deine Verbindung und versuch es noch einmal.',
  'The server took too long to answer. Wait a minute, then reload the page: what you started may have finished meanwhile.':
    'Der Server hat zu lange gebraucht. Warte eine Minute und lade die Seite neu: Was du gestartet hast, ist inzwischen vielleicht fertig.',
  'Something went wrong on the server. Try again in a minute.': 'Auf dem Server ist etwas schiefgegangen. Versuch es in einer Minute noch einmal.',
  'Request failed': 'Anfrage fehlgeschlagen',
  'Email already registered': 'Diese E-Mail ist schon registriert',
  'Please agree to the privacy policy and the processing of your health data to create an account.': 'Bitte stimme der Datenschutzerklärung und der Verarbeitung deiner Gesundheitsdaten zu, um ein Konto zu erstellen.',
  'Sign-up is by invitation only for now. Use the link from your invitation, or check the code.': 'Die Anmeldung geht im Moment nur mit Einladung. Nutze den Link aus deiner Einladung oder prüfe den Code.',
  'Incorrect password.': 'Falsches Passwort.',
  'Incorrect username or password.': 'Benutzername oder Passwort falsch.',
  'Invalid email or password': 'E-Mail oder Passwort ungültig',
  'Invalid password': 'Ungültiges Passwort',
  'Invalid password or code': 'Passwort oder Code ungültig',
  'Invalid sign-in challenge.': 'Ungültige Anmeldeanfrage.',
  'Sign-in took too long. Please enter your password again.': 'Die Anmeldung hat zu lange gedauert. Bitte gib dein Passwort noch einmal ein.',
  'This sign-in challenge was already used.': 'Diese Anmeldeanfrage wurde schon benutzt.',
  'Start enrollment before confirming a code.': 'Starte die Einrichtung, bevor du einen Code bestätigst.',
  'That code is not valid. Check the time on your phone and try again.':
    'Dieser Code ist ungültig. Prüf die Uhrzeit auf deinem Handy und versuch es noch einmal.',
  'That code is not valid. Check your authenticator app and try again.':
    'Dieser Code ist ungültig. Prüf deine Authenticator-App und versuch es noch einmal.',
  'Two-factor authentication is already on. Turn it off first to re-enroll.':
    'Die Zwei-Faktor-Anmeldung ist schon an. Schalte sie zuerst aus, um sie neu einzurichten.',
  'This server sends no mail, so an account needs no confirming.':
    'Dieser Server verschickt keine Mails, ein Konto muss also nicht bestätigt werden.',
  'User registration is not configured on this server.': 'Die Registrierung ist auf diesem Server nicht eingerichtet.',
  'Authentication is temporarily unavailable.': 'Die Anmeldung ist gerade nicht verfügbar.',
  'Authentication service is not configured.': 'Der Anmeldedienst ist nicht eingerichtet.',
  'Captcha is not enabled on this server.': 'Captcha ist auf diesem Server nicht aktiviert.',
  'Confirm your email address first: open the link in the mail we sent when you signed up, or ask for a new one.':
    'Bestätige zuerst deine E-Mail-Adresse: Öffne den Link in der Mail, die wir dir bei der Registrierung geschickt haben, oder fordere einen neuen an.',
  'This link is no longer valid. Ask for a new one.': 'Dieser Link ist nicht mehr gültig. Fordere einen neuen an.',
  'Resetting a password by email is not available on this server. Ask the person who invited you; they can reset it for you.':
    'Ein Passwort per E-Mail zurückzusetzen geht auf diesem Server nicht. Frag die Person, die dich eingeladen hat; sie kann es für dich zurücksetzen.',
  'Too many AI requests. Please wait a moment before trying again.':
    'Zu viele KI-Anfragen. Bitte warte einen Moment und versuch es dann noch einmal.',
  'Too many login attempts for this account. Please wait and try again.':
    'Zu viele Anmeldeversuche für dieses Konto. Bitte warte und versuch es dann noch einmal.',
  'Too many login attempts. Please wait and try again.': 'Zu viele Anmeldeversuche. Bitte warte und versuch es dann noch einmal.',
  'Too many password reset requests. Please wait and try again.':
    'Zu viele Anfragen zum Zurücksetzen. Bitte warte und versuch es dann noch einmal.',
  'Too many accounts created recently. Please wait and try again.':
    'Zuletzt wurden zu viele Konten erstellt. Bitte warte und versuch es dann noch einmal.',
  'Too many captcha requests. Please wait and try again.': 'Zu viele Captcha-Anfragen. Bitte warte und versuch es dann noch einmal.',
  'The coach is paused for now: the AI service has reached the spending limit the operator set. The operator has been told.':
    'Der Coach pausiert gerade: Der KI-Dienst hat das Ausgabenlimit erreicht, das der Betreiber gesetzt hat. Der Betreiber weiß Bescheid.',
  'The AI service is temporarily unavailable due to rate limiting. Please try again in a few minutes.':
    'Der KI-Dienst ist wegen eines Anfragelimits gerade nicht verfügbar. Bitte versuch es in ein paar Minuten noch einmal.',
  'The AI service returned an empty response. Please try again.': 'Der KI-Dienst hat leer geantwortet. Bitte versuch es noch einmal.',
  "The free coaching on this server has reached its limit for today. Add your own AI key (Gemini or OpenAI) in Settings to keep going now; the free allowance comes back as the last day's usage ages out.":
    'Das kostenlose Coaching auf diesem Server hat für heute sein Limit erreicht. Hinterlege in den Einstellungen deinen eigenen KI-Schlüssel (Gemini oder OpenAI), um gleich weiterzumachen; das Kontingent kommt zurück, wenn die Nutzung des letzten Tages herausfällt.',
  'Strava refused access. Connect Strava again in Settings.': 'Strava hat den Zugriff verweigert. Verbinde Strava in den Einstellungen neu.',
  'Strava did not answer just now. Try again later.': 'Strava hat gerade nicht geantwortet. Versuch es später noch einmal.',
  'Strava not connected': 'Strava ist nicht verbunden',
  'Intervals.icu API key is required': 'Ein intervals.icu-API-Schlüssel ist nötig',
  'Intervals.icu did not answer': 'intervals.icu hat nicht geantwortet',
  'Intervals.icu not connected': 'intervals.icu ist nicht verbunden',
  'Intervals.icu rejected the API key': 'intervals.icu hat den API-Schlüssel abgelehnt',
  'Key validation failed. Check that the key is correct and has the required permissions.':
    'Die Prüfung des Schlüssels ist fehlgeschlagen. Prüf, ob er stimmt und die nötigen Berechtigungen hat.',
  'An activity cannot be in the future.': 'Eine Aktivität kann nicht in der Zukunft liegen.',
  'No such entered activity.': 'Diese eingetragene Aktivität gibt es nicht.',
  'Race event not found': 'Renntermin nicht gefunden',
  'This file has no power data. The curve needs a power meter.':
    'Diese Datei hat keine Leistungsdaten. Die Kurve braucht einen Leistungsmesser.',
  'This file has too little power data with timestamps for a curve.':
    'Diese Datei hat zu wenige Leistungsdaten mit Zeitstempel für eine Kurve.',
  'This question is no longer waiting for an answer': 'Diese Frage wartet nicht mehr auf eine Antwort',
  'That is a lot of flags for one day. Thank you; write to us for the rest.':
    'Das sind viele Markierungen für einen Tag. Danke; schreib uns für den Rest.',
  'The account could not be deleted. Please try again later.': 'Das Konto ließ sich nicht löschen. Bitte versuch es später noch einmal.',
  'Imported FIT activity': 'FIT-Aktivität importiert',
  'FIT activity was already imported': 'Diese FIT-Aktivität ist schon importiert',
  'Duplicate FIT activity in this upload batch': 'Doppelte FIT-Aktivität in diesem Upload',
  'Imported GPX activity': 'GPX-Aktivität importiert',
  'GPX activity was already imported': 'Diese GPX-Aktivität ist schon importiert',
  'Duplicate GPX activity in this upload batch': 'Doppelte GPX-Aktivität in diesem Upload',
  'Imported TCX activity': 'TCX-Aktivität importiert',
  'TCX activity was already imported': 'Diese TCX-Aktivität ist schon importiert',
  'Duplicate TCX activity in this upload batch': 'Doppelte TCX-Aktivität in diesem Upload',
  'The file could not be read as GPX or TCX.': 'Die Datei ließ sich nicht als GPX oder TCX lesen.',
  'The file has no track points with a time.': 'Die Datei hat keine Trackpunkte mit Zeitangabe.',
  'Only .fit, .gpx and .tcx files, or a .zip of .fit files, are accepted':
    'Nur .fit-, .gpx- und .tcx-Dateien oder eine .zip-Datei mit .fit-Dateien werden angenommen',
  'Only .fit, .gpx and .tcx files are accepted': 'Nur .fit-, .gpx- und .tcx-Dateien werden angenommen',
  'Only .fit files are accepted': 'Nur .fit-Dateien werden angenommen',
  'Not imported: AI rate limit reached partway through the batch. Retry these files shortly.':
    'Nicht importiert: Das KI-Limit wurde mitten im Stapel erreicht. Versuch es mit diesen Dateien gleich noch einmal.',
  'Goal not found': 'Ziel nicht gefunden',
  'If this address has an account that is not confirmed yet, a new link is on its way.':
    'Wenn zu dieser Adresse ein noch nicht bestätigtes Konto gehört, ist ein neuer Link unterwegs.',
  'Constraint not found': 'Festlegung nicht gefunden',
  'State not found': 'Eintrag nicht gefunden',
  'Ride not found': 'Aktivität nicht gefunden',
  'Not found': 'Nicht gefunden',
  'Not a calendar date.': 'Kein gültiges Kalenderdatum.',
  'date must be a real calendar date': 'Das Datum muss ein echtes Kalenderdatum sein.',
  'No rider assessment found — please complete a Strava analysis first':
    'Noch keine Auswertung vorhanden — verbinde zuerst intervals.icu oder Strava und lass deine Aktivitäten analysieren.',
  'The analysis could not be parsed.': 'Die Auswertung ließ sich nicht lesen.',
  'Failed to refresh Strava token': 'Die Strava-Verbindung ließ sich nicht erneuern. Verbinde Strava in den Einstellungen erneut.',
  'No ambiguous ride match found for that planned date': 'Für diesen Tag gibt es keine offene Zuordnung einer Aktivität.',
  'The AI model did not answer just now. Nothing was changed. Try again in a minute.':
    'Das KI-Modell hat gerade nicht geantwortet. Es wurde nichts geändert. Versuch es in einer Minute noch einmal.',
  // The landing page, the power-curve tool and the sign-in and Strava callbacks
  'Create account': 'Konto erstellen',
  'Training that moves with your week.': 'Training, das mit deinem Alltag mitgeht.',
  "A long day at work, a party, three days ill: the week is planned again around what happened, and the coach says why in one sentence. Runs and strength days included. Four short questions, and you're set.":
    "Ein langer Arbeitstag, eine Party, drei Tage krank: Die Woche wird um das herum neu geplant, was passiert ist, und der Coach sagt in einem Satz, warum. Läufe und Krafttage inklusive. Vier kurze Fragen, dann geht's los.",
  'Create a free account': 'Kostenloses Konto erstellen',
  'A party on Monday? Then Tuesday goes easy, and the intervals move to Thursday.':
    'Party am Montag? Dann wird der Dienstag locker, und die Intervalle wandern auf Donnerstag.',
  'Your coach, Sunday evening': 'Dein Coach, Sonntagabend',
  "The dashboard: today's sweet spot session with its focus points and goal, and the week around it.":
    'Das Dashboard: die Sweet-Spot-Einheit von heute mit Fokuspunkten und Ziel, dazu die Woche drumherum.',
  "Today's session and your week, as the coach plans them.": 'Die Einheit von heute und deine Woche, so wie der Coach sie plant.',
  'Your week can change': 'Dein Alltag darf dazwischenkommen',
  'Mention that the legs are flat or ask what to eat before a long day. The plan moves with you.':
    'Sag, dass die Beine schwer sind, oder frag, was du vor einem langen Tag essen sollst. Der Plan geht mit.',
  'Training for what you actually want': 'Training für das, was du wirklich willst',
  'Racing or simply good long rides: you can set how much each counts, and the sessions follow.':
    'Rennen oder einfach gute lange Ausfahrten: Du kannst festlegen, was wie viel zählt, und die Einheiten richten sich danach.',
  'You can check your coach': 'Du kannst deinen Coach überprüfen',
  "Your coach's predictions are checked against what happened, misses included. Anyone can read the source code.":
    'Die Vorhersagen deines Coaches werden daran gemessen, was passiert ist, auch die, die danebenlagen. Den Quellcode kann jeder lesen.',
  'Free to use. Coaching runs on our Google Gemini key up to an allowance per 30 days. With your own key there is no limit.':
    'Kostenlos. Das Coaching läuft bis zu einem Kontingent je 30 Tage auf unserem Google-Gemini-Schlüssel. Mit eigenem Schlüssel gibt es keine Grenze.',
  'Rides come from your device through intervals.icu. Strava-only rides do not reach us. You can also upload a FIT file or enter your sessions yourself.':
    'Fahrten kommen von deinem Gerät über intervals.icu. Fahrten nur auf Strava erreichen uns nicht. Du kannst auch eine FIT-Datei hochladen oder deine Einheiten selbst eintragen.',
  'Free power-curve tool': 'Kostenloses Leistungskurven-Werkzeug',
  'Setup guide': 'Einrichtungsanleitung',
  'Source available, FSL-1.1-ALv2': 'Quelltext verfügbar, FSL-1.1-ALv2',
  'Power-duration curve': 'Leistungs-Dauer-Kurve',
  'Something went wrong': 'Etwas ist schiefgegangen',
  'Your power-duration curve': 'Deine Leistungs-Dauer-Kurve',
  "Drop one ride's .fit file. You get its best power for every duration and a critical-power fit with its uncertainty. No account. The file is read once and not stored.":
    'Leg die .fit-Datei einer Fahrt hier ab. Du bekommst ihre beste Leistung für jede Dauer und eine Critical-Power-Anpassung mit ihrer Unsicherheit. Ohne Konto. Die Datei wird einmal gelesen und nicht gespeichert.',
  'Reading…': 'Wird gelesen …',
  'Choose a .fit file': '.fit-Datei wählen',
  "White: this ride's best efforts. Amber: the critical-power model fitted to its 2–20 minute efforts, with a band of two standard errors. One ride shows what you did, not all you can do; a ride with all-out efforts gives a tighter band.":
    'Weiß: die besten Leistungen dieser Fahrt. Bernstein: das Critical-Power-Modell, angepasst an ihre Belastungen von 2–20 Minuten, mit einem Band von zwei Standardfehlern. Eine Fahrt zeigt, was du getan hast, nicht alles, was du kannst; eine Fahrt mit Maximalbelastungen gibt ein engeres Band.',
  "White: this ride's best efforts. No critical-power fit: it needs at least three hard efforts between 2 and 20 minutes.":
    'Weiß: die besten Leistungen dieser Fahrt. Keine Critical-Power-Anpassung: Dafür braucht es mindestens drei harte Belastungen zwischen 2 und 20 Minuten.',
  'Download as image': 'Als Bild herunterladen',
  'The coach behind this fits the same model to every ride you do and plans your week around it. {link}.':
    'Der Coach dahinter passt dasselbe Modell an jede deiner Fahrten an und plant deine Woche danach. {link}.',
  'Try it': 'Probier es aus',
  'Connecting to Strava...': 'Verbindung mit Strava …',
  'Finalising the connection': 'Die Verbindung wird abgeschlossen',
  'Importing activity history…': 'Aktivitätsverlauf wird importiert …',
  'Processed activities: {processed} / {total} ({pct}%)': 'Verarbeitete Aktivitäten: {processed} / {total} ({pct} %)',
  'Fetching your activity list…': 'Deine Aktivitätsliste wird geladen …',
  'Import complete': 'Import abgeschlossen',
  '{n} activity imported': '{n} Aktivität importiert',
  '{n} activities imported': '{n} Aktivitäten importiert',
  ', {n} skipped': ', {n} übersprungen',
  'Continue to dashboard': 'Weiter zum Dashboard',
  'Redirecting to dashboard...': 'Weiter zum Dashboard …',
  'Import Failed': 'Import fehlgeschlagen',
  'Retry import': 'Import erneut versuchen',
  'Go to Settings': 'Zu den Einstellungen',
  'No success confirmation received. Please try again.': 'Keine Bestätigung erhalten. Bitte versuch es noch einmal.',
  'Your session expired during the Strava redirect. Please sign in and try again.':
    'Deine Sitzung ist während der Weiterleitung zu Strava abgelaufen. Bitte melde dich an und versuch es noch einmal.',
  'Could not start the Strava import.': 'Der Strava-Import ließ sich nicht starten.',
  'Could not refresh your Strava connection.': 'Deine Strava-Verbindung ließ sich nicht erneuern.',
  'The Strava import failed. Please try again.': 'Der Strava-Import ist fehlgeschlagen. Bitte versuch es noch einmal.',
  'Sign-in failed': 'Anmeldung fehlgeschlagen',
  'Signed in': 'Angemeldet',
  'Finishing secure sign-in...': 'Sichere Anmeldung wird abgeschlossen …',
  'Checking your verified Authelia session.': 'Deine bestätigte Authelia-Sitzung wird geprüft.',
  'Could not finish secure sign-in.': 'Die sichere Anmeldung ließ sich nicht abschließen.',
  // The admin page
  today: 'heute',
  yesterday: 'gestern',
  '{n}d ago': 'vor {n} T.',
  '{n}mo ago': 'vor {n} Mon.',
  '{n}y ago': 'vor {n} J.',
  'Sign {email} out of every device?': '{email} auf allen Geräten abmelden?',
  'Admin Panel': 'Admin-Bereich',
  'Admin password': 'Admin-Passwort',
  'Two-factor code': 'Zwei-Faktor-Code',
  'Total users': 'Nutzerkonten',
  'Total tokens': 'Tokens gesamt',
  'Strava connected': 'Mit Strava verbunden',
  'Name / Email': 'Name / E-Mail',
  Joined: 'Seit',
  'Last login': 'Letzte Anmeldung',
  Provider: 'Anbieter',
  Rides: 'Fahrten',
  'Last ride': 'Letzte Fahrt',
  Chats: 'Chats',
  Tokens: 'Tokens',
  synced: 'synchronisiert',
  pending: 'ausstehend',
  none: 'keine',
  'Revoke all sessions': 'Alle Sitzungen widerrufen',
  'Delete user': 'Konto löschen',
  'Delete account permanently': 'Konto endgültig löschen',
  "This will erase {name}'s account and all associated data (rides, chats, training plans, Strava connection). This cannot be undone.":
    'Das löscht das Konto von {name} und alle zugehörigen Daten (Fahrten, Chats, Trainingspläne, Strava-Verbindung). Das lässt sich nicht rückgängig machen.',
  'Type {phrase} to confirm:': 'Tippe {phrase} zur Bestätigung:',
  'Delete permanently': 'Endgültig löschen',
  'Failed to load stats': 'Die Statistik ließ sich nicht laden',
  'Delete failed': 'Löschen fehlgeschlagen',
  'Could not revoke sessions': 'Die Sitzungen ließen sich nicht widerrufen',
  'Thumbs down and up': 'Daumen runter und hoch',
  'No flags yet.': 'Noch keine Markierungen.',
  'Could not load the flags.': 'Die Markierungen ließen sich nicht laden.',
  'coach reply': 'Antwort des Coaches',
  'planned day': 'geplanter Tag',
  // ai-trainer-ops#96: a flag marked answered or turned into an issue
  'Handled {when}': 'Erledigt {when}',
  'Open again': 'Wieder öffnen',
  'How: answered, or the issue': 'Wie: beantwortet, oder das Issue',
  'How it was handled': 'Wie es erledigt wurde',
  'Mark handled': 'Als erledigt markieren',
  '{open} of {total} still open': '{open} von {total} noch offen',
  'Could not save that.': 'Das ließ sich nicht speichern.',
  // ai-trainer-ops#121, slice 1: strings that were not translated yet
  'Loading your training data…': 'Deine Trainingsdaten werden geladen …',
  'Syncing profile, plan, workouts, and chat.': 'Profil, Plan, Einheiten und Chat werden abgeglichen.',
  'Preparing the activity import…': 'Der Import deiner Aktivitäten wird vorbereitet …',
  'Processing activities: {done} / {total}': 'Aktivitäten werden verarbeitet: {done} / {total}',
  // The example exchange on the sign-in and register pages (ai-trainer-ops#121)
  'Your coach': 'Dein Coach',
  'Always on': 'Immer da',
  'Only 45 min tomorrow and the legs are still wrecked from Sunday. Skip the intervals?':
    'Morgen nur 45 Minuten, und die Beine sind noch platt vom Sonntag. Intervalle streichen?',
  "Skip them. You're nine days out and Sunday already banked the hard work for this week. 45 easy tomorrow, threshold moves to Thursday.":
    'Streich sie. Du bist neun Tage vor dem Rennen, und der Sonntag hat die harte Arbeit der Woche schon erledigt. Morgen 45 locker, die Schwelle wandert auf Donnerstag.',
  'Target: Ötztaler, 6 Sep': 'Ziel: Ötztaler, 6. Sep.',
  'Last hard day: Sunday': 'Letzter harter Tag: Sonntag',
  'Plan updated': 'Plan aktualisiert',
  // Session table headers. "Rest between" is the pause between intervals; plain
  // "Rest" means a rest day here (ai-trainer-ops#121).
  Duration: 'Dauer',
  Target: 'Ziel',
  'Rest between': 'Pause',
  Exercise: 'Übung',
  'Sets × Reps': 'Sätze × Wdh.',
  Intensity: 'Intensität',
  '{count} sessions': '{count} Einheiten',
  // The four sentences of syncErrorMessage (useStravaSync.ts)
  'intervals.icu refused access. Copy your API key again in Settings.':
    'intervals.icu hat den Zugriff verweigert. Kopiere deinen API-Schlüssel in den Einstellungen erneut.',
  'Could not read your activities from intervals.icu just now. Reload the page to try again.':
    'Deine Aktivitäten ließen sich gerade nicht von intervals.icu lesen. Lade die Seite neu, um es noch einmal zu versuchen.',
  'Could not read your activities from Strava just now. Reload the page to try again.':
    'Deine Aktivitäten ließen sich gerade nicht von Strava lesen. Lade die Seite neu, um es noch einmal zu versuchen.',
  'Sorry, I could not answer.': 'Entschuldige, ich konnte nicht antworten.',
  // Confirmations under a coach reply (ReplyConfirmations)
  'Goal noted:': 'Ziel notiert:',
  'Noted:': 'Notiert:',
  'Pinned for every plan:': 'Für jeden Plan festgelegt:',
  Keep: 'Behalten',
  Remove: 'Entfernen',
  'To change it, just tell me the new target.': 'Zum Ändern sag mir einfach das neue Ziel.',
  'If it changes, just tell me.': 'Wenn es sich ändert, sag es mir einfach.',
  'Removed.': 'Entfernt.',
  'Kept.': 'Behalten.',
  'Could not remove it. Try again later.': 'Das ließ sich nicht entfernen. Versuch es später noch einmal.',
  'Update your profile:': 'Dein Profil aktualisieren:',
  'Update profile': 'Profil aktualisieren',
  'Leave it': 'So lassen',
  'Left as it was.': 'Unverändert gelassen.',
  'Updated. The coach plans with it from now on.': 'Aktualisiert. Der Coach plant ab jetzt damit.',
  'Could not update it. Try again later.': 'Das ließ sich nicht aktualisieren. Versuch es später noch einmal.',
  'Remove the race from your profile': 'Das Rennen aus deinem Profil entfernen',
  ' and the upcoming race in your calendar': ' und das kommende Rennen in deinem Kalender',
  ' and {count} upcoming races in your calendar': ' und die {count} kommenden Rennen in deinem Kalender',
  'Remove race': 'Rennen entfernen',
  'Keep it': 'Behalten',
  'Removed. The coach now plans without a race.': 'Entfernt. Der Coach plant jetzt ohne Rennen.',
  'train on {days}': 'Training am {days}',
  'train on {days} from now on': 'ab jetzt Training am {days}',
  'Preferred day, for every plan:': 'Bevorzugter Tag, für jeden Plan:',
  '{prefer} rather than {over}': '{prefer} statt {over}',
  'The key session goes there first.': 'Die wichtigste Einheit kommt zuerst dorthin.',
  'Preferred days, from the chat:': 'Bevorzugte Tage, aus dem Chat:',
  'Remove {preference}': '{preference} entfernen',
  'sports: {sports}': 'Sportarten: {sports}',
  'FTP {watts} W': 'FTP {watts} W',
  'level: {level}': 'Niveau: {level}',
  'max heart rate {bpm}': 'Maximalpuls {bpm}',
  'year of birth {year}': 'Geburtsjahr {year}',
  Monday: 'Montag',
  Tuesday: 'Dienstag',
  Wednesday: 'Mittwoch',
  Thursday: 'Donnerstag',
  Friday: 'Freitag',
  Saturday: 'Samstag',
  Sunday: 'Sonntag',
  // The data-load banner (App.tsx); the items are the store's names for each load
  'Some data failed to load ({items}).': 'Einige Daten ließen sich nicht laden ({items}).',
  'training plan': 'Trainingsplan',
  // The athlete's words, not the store's (ai-trainer-ops#338 A13).
  'workout logs': 'deine eingetragenen Einheiten',
  'chat history': 'Chatverlauf',
  'coach memory': 'Gedächtnis des Coaches',
  'race events': 'Rennen',
  'fitness metrics': 'Fitnesswerte',
  'ride history': 'Aktivitätsverlauf',
  "Coach's notes about you": 'Notizen des Coaches über dich',
  '1 activity imported': '1 Aktivität importiert',
  'History imported: {imported}': 'Verlauf importiert: {imported}',
  'History imported: {imported}, {skipped} skipped': 'Verlauf importiert: {imported}, {skipped} übersprungen',
  'Toggle expert mode': 'Expertenmodus umschalten',
  'Toggle menu': 'Menü umschalten',
  'Navigation menu': 'Navigationsmenü',
  'Expand menu': 'Menü ausklappen',
  'Collapse menu': 'Menü einklappen',
  'Close dialog': 'Dialog schließen',
  'Delete this activity? Its training load goes with it.': 'Diese Aktivität löschen? Ihre Trainingsbelastung wird mit gelöscht.',
  new: 'neu',
  'Activity analysis': 'Analyse der Aktivitäten',
  '{done} of {total} activities analysed': '{done} von {total} Aktivitäten ausgewertet',
  'my ride': 'meine Einheit',
  'How did "{ride}" go against the plan? I did {actual}; the plan had "{plan}" for {planned}. The app shows "{label}".':
    'Wie lief „{ride}“ im Vergleich zum Plan? Ich habe {actual} geschafft; im Plan stand „{plan}“ mit {planned}. Die App zeigt „{label}“.',
  'the planned session': 'die geplante Einheit',
  // Why a ride got its rating, from the scorer's parts (ai-trainer-ops#390)
  'Why this rating?': 'Warum diese Bewertung?',
  'Why "{label}" ({score}%)': 'Warum „{label}“ ({score} %)',
  'Why "{label}"': 'Warum „{label}“',
  'Ask the coach about it': 'Den Coach dazu fragen',
  'How did "{ride}" go against the plan "{plan}"? The app shows "{label}". {parts}':
    'Wie lief „{ride}“ im Vergleich zum Plan „{plan}“? Die App zeigt „{label}“. {parts}',
  average: 'Durchschnitt',
  'Average power': 'Durchschnittsleistung',
  'Average heart rate': 'Durchschnittspuls',
  'Average pace': 'Durchschnittstempo',
  Load: 'Belastung',
  duration: 'Dauer',
  'heart rate': 'Puls',
  pace: 'Tempo',
  power: 'Leistung',
  '{name} {actual} for {range} planned: on a recovery ride that long counts at most {score}.':
    '{name} {actual} bei geplanten {range}: So lang zählt eine Erholungsfahrt höchstens {score}.',
  '{name} {actual}; the intervals had no target to compare.':
    '{name} {actual}; für die Intervalle gab es kein Ziel zum Vergleichen.',
  '{name} {actual}, easy as planned (up to {range}).': '{name} {actual}, locker wie geplant (bis {range}).',
  '{name} {actual}, inside the planned {range}.': '{name} {actual}, im geplanten Bereich von {range}.',
  '{name} {actual} for {range} planned: just faster, within tolerance.':
    '{name} {actual} bei geplanten {range}: knapp schneller, im Toleranzbereich.',
  '{name} {actual} for {range} planned: just above, within tolerance.':
    '{name} {actual} bei geplanten {range}: knapp darüber, im Toleranzbereich.',
  '{name} {actual} for {range} planned: just slower, within tolerance.':
    '{name} {actual} bei geplanten {range}: knapp langsamer, im Toleranzbereich.',
  '{name} {actual} for {range} planned: just below, within tolerance.':
    '{name} {actual} bei geplanten {range}: knapp darunter, im Toleranzbereich.',
  '{name} {actual} for {range} planned: faster than planned.':
    '{name} {actual} bei geplanten {range}: schneller als geplant.',
  '{name} {actual} for {range} planned: slower than planned.':
    '{name} {actual} bei geplanten {range}: langsamer als geplant.',
  '{name} {actual}, above the easy limit of {range}.': '{name} {actual}, über der Grenze für locker von {range}.',
  '{name} {actual} for {range} planned: {diff} longer.': '{name} {actual} bei geplanten {range}: {diff} länger.',
  '{name} {actual} for {range} planned: {diff} shorter.': '{name} {actual} bei geplanten {range}: {diff} kürzer.',
  '{name} {actual} for {range} planned: {diff} above.': '{name} {actual} bei geplanten {range}: {diff} darüber.',
  '{name} {actual} for {range} planned: {diff} below.': '{name} {actual} bei geplanten {range}: {diff} darunter.',
  'Tip: next time, start rolling home at about {minutes} min.':
    'Tipp: Beim nächsten Mal nach etwa {minutes} min ausrollen.',
  'Tip: when your day allows, plan {minutes} min next time.':
    'Tipp: Wenn es der Tag erlaubt, beim nächsten Mal {minutes} min einplanen.',
  'Tip: hold back a little to stay in the planned pace.':
    'Tipp: Etwas zurückhalten, dann bleibst du im geplanten Tempo.',
  'Tip: pick up the pace a little to reach the planned range.':
    'Tipp: Etwas zulegen, dann erreichst du das geplante Tempo.',
  'Tip: ease off a little earlier on climbs to stay under {limit}.':
    'Tipp: An Anstiegen etwas früher rausnehmen, dann bleibst du unter {limit}.',
  'Tip: a little more pressure on the pedals brings you to {limit}.':
    'Tipp: Etwas mehr Druck aufs Pedal, dann erreichst du {limit}.',
  'Tip: keep easy days really easy; it may feel almost too light.':
    'Tipp: Lockere Tage ganz locker fahren – es darf sich fast zu leicht anfühlen.',
  'The score is the average of {a} and {b}.': 'Die Bewertung ist der Mittelwert aus {a} und {b}.',
  'The score counts {b} three times and {a} once.': 'Die Bewertung zählt {b} dreifach und {a} einfach.',
  'The app has no breakdown for this rating yet.': 'Für diese Bewertung gibt es noch keine Aufschlüsselung.',
  'Session done; that counts.': 'Einheit absolviert – das zählt.',
  'This rating was set explicitly.': 'Diese Bewertung wurde ausdrücklich gesetzt.',
  // Units (ai-trainer-ops#121, slice 3b)
  '{n} bpm': '{n} Schläge/min',
  '{low}–{high} bpm': '{low}–{high} Schläge/min',
  '{low}–{high} bpm (rough)': '{low}–{high} Schläge/min (grob)',
  // Race-day readiness card (ai-trainer-ops#121)
  'How it works': 'So funktioniert es',
  '42-day fitness load (higher = fitter)': 'Fitnesslast über 42 Tage (höher = fitter)',
  '7-day fatigue load (lower = fresher)': 'Ermüdungslast über 7 Tage (niedriger = frischer)',
  'your “form”': 'deine „Form“',
  'Score blends form (65 %) + fitness (35 %)': 'Der Wert mischt Form (65 %) und Fitness (35 %)',
  'Optimal TSB for racing:': 'Optimale TSB fürs Rennen:',
  '+5 to +15': '+5 bis +15',
  'Score ≥ 65 = Race Ready; ≥ 80 = Peak Form': 'Wert ≥ 65 = rennbereit; ≥ 80 = Topform',
  'Taper 7–14 days before race to reach peak TSB': '7–14 Tage vor dem Rennen tapern, um die beste TSB zu erreichen',
  'Peak Form': 'Topform',
  'Race Ready': 'Rennbereit',
  'Building': 'Im Aufbau',
  'Fatigued': 'Ermüdet',
  'Rest Needed': 'Erholung nötig',
  'Neutral': 'Neutral',
  'Tired': 'Müde',
  'Very Tired': 'Sehr müde',
  'Readiness score': 'Bereitschaftswert',
  '{days}d to race': 'noch {days} T bis zum Rennen',
  'Race day!': 'Renntag!',
  'Fitness (CTL)': 'Fitness (CTL)',
  'Form (TSB)': 'Form (TSB)',
  'Form score': 'Formwert',
  'Projected at race day': 'Prognose für den Renntag',
  'Score:': 'Wert:',
  'TSB < −20 = fatigue · TSB +5 to +15 = peak race form': 'TSB < −20 = Ermüdung · TSB +5 bis +15 = beste Rennform',
  'What to do next': 'Was als Nächstes zu tun ist',
  'Race-Day Readiness': 'Bereitschaft für den Renntag',
  'Calculating readiness…': 'Bereitschaft wird berechnet …',
  'Could not load readiness score.': 'Der Bereitschaftswert ließ sich nicht laden.',
  // Singular counts (ai-trainer-ops#121): "1 Aktivitäten" read wrong
  'The key works: 1 activity from the last month found.': 'Der Schlüssel funktioniert: 1 Aktivität aus dem letzten Monat gefunden.',
  'Recalculated 1 activity using FTP {ftp} W.': '1 Aktivität mit FTP {ftp} W neu berechnet.',
  'Done! Recalculated 1 activity using FTP {ftp} W.': 'Fertig! 1 Aktivität mit FTP {ftp} W neu berechnet.',
  Forecast: 'Vorhersage',
  'Forecast: {parts}': 'Vorhersage: {parts}',
  '{speed} km/h wind': '{speed} km/h Wind',
  // Weather conditions as the backend names them (weather_service.condition_from_code)
  clear: 'klar',
  cloudy: 'bewölkt',
  'partly cloudy': 'teils bewölkt',
  drizzle: 'Nieselregen',
  fog: 'Nebel',
  rain: 'Regen',
  snow: 'Schnee',
  thunderstorm: 'Gewitter',
  // Found by i18n.audit.test.ts (ai-trainer-ops#268).
  Weather: 'Wetter',
  "Couldn't send that answer — try again.": 'Die Antwort ließ sich nicht senden. Versuch es noch einmal.',
  "Couldn't skip that — try again.": 'Das Überspringen hat nicht geklappt. Versuch es noch einmal.',
  'Expert mode ON': 'Expertenmodus an',
  'Expert mode OFF': 'Expertenmodus aus',
  'Recent plan changes': 'Letzte Planänderungen',
  'Total changes': 'Änderungen gesamt',
  Applied: 'Übernommen',
  'Kept yours': 'Deine behalten',
  'Line chart': 'Liniendiagramm',
  'The race is not in the calendar any more.': 'Das Rennen steht nicht mehr im Kalender.',
  'This activity could not be found any more.': 'Diese Aktivität gibt es nicht mehr.',
  'Not authenticated': 'Nicht angemeldet',
  'Unexpected response format from server': 'Unerwartete Antwort vom Server',
  'Could not solve the captcha challenge': 'Die Sicherheitsabfrage ließ sich nicht lösen',
  'intervals.icu connection was not saved': 'Die Verbindung zu intervals.icu wurde nicht gespeichert',
  // Failures said, not swallowed (ai-trainer-ops#272).
  'Your training summary could not be loaded. It tries again on your next visit.':
    'Deine Trainingszusammenfassung ließ sich nicht laden. Beim nächsten Besuch versucht es die App noch einmal.',
  'Your training status could not be loaded. Reload the page to try again.':
    'Dein Trainingsstand ließ sich nicht laden. Lade die Seite neu, um es noch einmal zu versuchen.',
  'Your training summary could not be updated with your latest ride. It tries again on your next visit.':
    'Deine Trainingszusammenfassung ließ sich nicht mit deiner letzten Fahrt aktualisieren. Beim nächsten Besuch versucht es die App noch einmal.',
  "Today's plan rebuilds are used up. Your plan takes your change tonight.":
    'Die Neuaufbauten für heute sind aufgebraucht. Dein Plan übernimmt deine Änderung heute Nacht.',
  'Your plan could not be rebuilt after your change. It is rebuilt tonight.':
    'Dein Plan ließ sich nach deiner Änderung nicht neu bauen. Das geschieht heute Nacht.',
  'The training summary could not be updated after this change. It updates the next time the dashboard loads.':
    'Die Trainingszusammenfassung ließ sich nach dieser Änderung nicht aktualisieren. Das geschieht beim nächsten Laden des Dashboards.',
  'The conversation could not be cleared. Try again.': 'Der Verlauf ließ sich nicht löschen. Versuch es noch einmal.',
  // How the coach works (ai-trainer-ops#374)
  'Every work the knowledge base and the planning rules cite, by topic.':
    'Alle Arbeiten, die die Wissensbasis und die Planungsregeln zitieren, nach Thema.',
  'How the coach works': 'So arbeitet der Coach',
  'What the app computes, what the language model writes, and where the limits are':
    'Was die App berechnet, was das Sprachmodell schreibt und wo die Grenzen liegen',
  'In short': 'Kurz gesagt',
  'Every session gets a load figure. From these figures the app computes your fitness (CTL), your fatigue (ATL) and your form (TSB).':
    'Jede Einheit bekommt eine Belastungszahl. Daraus berechnet die App deine Fitness (CTL), deine Ermüdung (ATL) und deine Form (TSB).',
  'From your own activities the app estimates your performance, such as FTP and VO2max. Fixed rules compute it, not an AI.':
    'Aus deinen eigenen Aktivitäten schätzt die App deine Leistungsfähigkeit, etwa FTP und VO2max. Das rechnen feste Regeln, keine KI.',
  "A language model writes the plan, by default Google's Gemini. Rules in the code check every change and undo the ones that break them.":
    'Den Plan schreibt ein Sprachmodell, standardmäßig Gemini von Google. Regeln im Code prüfen jede Änderung und machen die rückgängig, die gegen sie verstoßen.',
  'In the coach chat, the model can draw on short summaries of sports-science studies, written for this app.':
    'Im Coach-Chat kann das Modell auf kurze Zusammenfassungen sportwissenschaftlicher Studien zurückgreifen, die für diese App geschrieben wurden.',
  'All of this is an estimate from your data, not a medical assessment.':
    'All das ist eine Schätzung aus deinen Daten, keine medizinische Beurteilung.',
  'In detail': 'Im Detail',
  'Training load': 'Trainingsbelastung',
  'Each session gets one load figure, in TSS or a TSS equivalent. The app takes the first of these six sources that has a value:':
    'Jede Einheit bekommt eine Belastungszahl, in TSS oder einem TSS-Äquivalent. Die App nimmt die erste dieser sechs Quellen, die einen Wert hat:',
  'The load the import source computed itself, for example intervals.icu, if it can be right for the duration and the heart rate. For a ride without power, heart rate comes before it.':
    'Die Belastung, die die Importquelle selbst berechnet hat, etwa intervals.icu, wenn sie zur Dauer und zur Herzfrequenz passen kann. Bei einer Fahrt ohne Leistung kommt die Herzfrequenz davor.',
  'Power, for rides: TSS = hours × IF² × 100, where IF is normalized power divided by FTP.':
    'Leistung, für Fahrten: TSS = Stunden × IF² × 100, wobei IF die Normalized Power geteilt durch die FTP ist.',
  'Grade-adjusted pace, for runs: rTSS against your threshold pace, by the same formula.':
    'Steigungsbereinigtes Tempo, für Läufe: rTSS gegen dein Schwellentempo, nach derselben Formel.',
  'Average heart rate: hrTSS. An hour at threshold heart rate counts 100. Threshold is taken as 87 % of your maximum heart rate, measured against your heart-rate reserve when your resting rate is known.':
    'Durchschnittliche Herzfrequenz: hrTSS. Eine Stunde an der Schwellenherzfrequenz zählt 100. Als Schwelle gelten 87 % deiner maximalen Herzfrequenz, gemessen an deiner Herzfrequenzreserve, wenn dein Ruhepuls bekannt ist.',
  "Your reported effort (session RPE after Foster): an hour at the top of the app's 1–5 scale counts 110.":
    'Deine angegebene Anstrengung (Session-RPE nach Foster): Eine Stunde am oberen Ende der 1–5-Skala der App zählt 110.',
  'Duration alone, times an assumed load per hour for the sport: for example 50 for cycling, 65 for running and 55 for strength training.':
    'Allein die Dauer, mal einer angenommenen Belastung pro Stunde für die Sportart: etwa 50 fürs Radfahren, 65 fürs Laufen und 55 für Krafttraining.',
  'A lower source is used only when every source above it has nothing. Each figure keeps its source, so the coach can tell a measurement from an estimate. A session without even a duration gets no figure: it is left out, not counted as rest.':
    'Eine untere Quelle zählt nur, wenn alle darüber nichts haben. Jede Zahl behält ihre Quelle, damit der Coach eine Messung von einer Schätzung unterscheiden kann. Eine Einheit ohne jede Dauer bekommt keine Zahl: Sie fehlt, statt als Ruhetag zu zählen.',
  'Fitness, fatigue and form': 'Fitness, Ermüdung und Form',
  'Fitness (CTL) is an exponentially weighted average of your daily load with a time constant of 42 days, fatigue (ATL) the same with 7 days. Form (TSB) is fitness minus fatigue.':
    'Fitness (CTL) ist ein exponentiell gewichteter Mittelwert deiner täglichen Belastung mit einer Zeitkonstante von 42 Tagen, Ermüdung (ATL) dasselbe mit 7 Tagen. Form (TSB) ist Fitness minus Ermüdung.',
  "Fitness is kept per sport: running does not raise your cycling fitness. Fatigue is one figure across all sports, because yesterday's run tires the legs for today's ride too. Form is a sport's fitness minus that shared fatigue. Strength training adds to fatigue but has no form of its own.":
    'Fitness wird je Sportart geführt: Laufen hebt deine Rad-Fitness nicht. Ermüdung ist eine Zahl über alle Sportarten, denn der Lauf von gestern ermüdet die Beine auch für die Fahrt heute. Form ist die Fitness einer Sportart minus diese gemeinsame Ermüdung. Krafttraining zählt zur Ermüdung, hat aber keine eigene Form.',
  'Your performance estimate': 'Deine Leistungsschätzung',
  'Efficiency Factor': 'Effizienzfaktor',
  'The Efficiency Factor (EF) is your normalized power divided by your average heart rate: the power you produce per heartbeat, after Allen and Coggan. The app computes it only on comparable rides: endurance rides on the road bike, outdoors or virtual, of at least 45 minutes, with fairly even power (normalized power at most 20 % above average power), an intensity of 55 to 80 % of your FTP and a clean heart-rate recording. Mountain bike and gravel rides do not count, nor do rides whose type is unknown.':
    'Der Effizienzfaktor (EF) ist deine normalisierte Leistung geteilt durch deine durchschnittliche Herzfrequenz: die Leistung, die du pro Herzschlag trittst, nach Allen und Coggan. Die App berechnet ihn nur auf vergleichbaren Fahrten: Grundlagenfahrten mit dem Rennrad, draußen oder virtuell, von mindestens 45 Minuten mit einigermaßen gleichmäßiger Leistung (normalisierte Leistung höchstens 20 % über der Durchschnittsleistung), einer Intensität von 55 bis 80 % deiner FTP und einer sauberen Herzfrequenzaufzeichnung. Fahrten mit dem Mountainbike oder Gravelbike zählen nicht, ebenso wenig Fahrten, deren Typ unbekannt ist.',
  'It compares the median of the last 28 days with the 28 days before, once each holds at least three such rides. A rising EF is a sign of aerobic progress; a clearly falling one makes the coach more careful, especially after an illness. It never stops a session on its own.':
    'Er vergleicht den Median der letzten 28 Tage mit dem der 28 Tage davor, sobald beide Zeiträume mindestens drei solcher Fahrten enthalten. Ein steigender EF ist ein Zeichen für aerobe Fortschritte; ein deutlich fallender macht den Coach vorsichtiger, besonders nach einer Krankheit. Er stoppt nie von sich aus eine Einheit.',
  'Heat, fuelling, fatigue, caffeine and heart rate measured optically at the wrist distort EF, so the coach takes EF as a hint, not as a measurement. Rides without a stored heart-rate check do not count.':
    'Hitze, Verpflegung, Müdigkeit, Koffein und eine optisch am Handgelenk gemessene Herzfrequenz verfälschen den EF. Deshalb nimmt der Coach den EF als Hinweis, nicht als Messung. Fahrten ohne gespeicherte Herzfrequenzprüfung zählen nicht.',
  'Heart-rate zones': 'Herzfrequenz-Zonen',
  'On the bike your heart-rate zones come from your own rides: the comparable rides of the Efficiency Factor in the last twelve weeks, without hot rides and without rides on which your heart rate drifted away from the power. From six such rides over at least two weeks, the app takes the heart rate you have at the power of each zone.':
    'Auf dem Rad kommen deine Herzfrequenz-Zonen aus deinen eigenen Fahrten: aus den vergleichbaren Fahrten des Effizienzfaktors in den letzten zwölf Wochen, ohne Fahrten bei Hitze und ohne solche, auf denen der Puls der Leistung davongelaufen ist. Ab sechs solchen Fahrten über mindestens zwei Wochen nimmt die App den Puls, den du bei der Leistung der jeweiligen Zone hast.',
  'Your rides measure the easy zones; the upper ones are worked out in a straight line towards your maximum heart rate. The zones move only when your heart rate at the same power has changed by three beats or more.':
    'Gemessen sind damit die lockeren Zonen; die oberen sind in gerader Linie zu deiner maximalen Herzfrequenz hin berechnet. Die Zonen ändern sich erst, wenn dein Puls bei gleicher Leistung um mindestens drei Schläge anders liegt.',
  'With fewer rides, without a power meter, or when the figures contradict each other, the zones are fixed shares of your maximum heart rate. They are rough, and the app and the coach say so. A heart rate you give the coach yourself, such as a limit from your doctor, comes first.':
    'Bei weniger Fahrten, ohne Leistungsmesser oder wenn sich die Werte widersprechen, sind die Zonen feste Anteile deiner maximalen Herzfrequenz. Sie sind grob, und App und Coach sagen das auch. Ein Puls, den du dem Coach selbst nennst, etwa eine Obergrenze von deiner Ärztin oder deinem Arzt, geht vor.',
  'Efficiency Factor (EF)': 'Effizienzfaktor (EF)',
  'Normalized power per heartbeat on comparable endurance rides of the last 12 months. Only road rides count, outdoors or virtual. Higher means more power for the same heart rate.':
    'Normalisierte Leistung pro Herzschlag auf vergleichbaren Grundlagenfahrten der letzten 12 Monate. Es zählen nur Rennradfahrten, draußen oder virtuell. Höher heißt: mehr Leistung bei gleichem Puls.',
  'Could not load the Efficiency Factor.': 'Der Effizienzfaktor konnte nicht geladen werden.',
  'Efficiency Factor per comparable ride': 'Effizienzfaktor pro vergleichbarer Fahrt',
  'Not enough comparable rides yet': 'Noch zu wenige vergleichbare Fahrten',
  'The trend appears once the last {days} days and the {days} days before each hold at least {count} comparable rides (now {recent} and {previous}).':
    'Der Trend erscheint, sobald die letzten {days} Tage und die {days} Tage davor je mindestens {count} vergleichbare Fahrten enthalten (jetzt {recent} und {previous}).',
  'Mountain bike and gravel rides do not count, nor do rides whose type is unknown.':
    'Fahrten mit dem Mountainbike oder Gravelbike zählen nicht, ebenso wenig Fahrten, deren Typ unbekannt ist.',
  'Median {recent} over the last {days} days, {previous} in the {days} days before ({change})':
    'Median {recent} in den letzten {days} Tagen, {previous} in den {days} Tagen davor ({change})',
  'Rising: a sign of aerobic progress.': 'Steigend: ein Zeichen für aerobe Fortschritte.',
  'Clearly falling: take it more carefully for now.': 'Deutlich fallend: Lass es vorerst vorsichtiger angehen.',
  'Steady.': 'Stabil.',
  'Since your illness your EF has dropped clearly: build back up gently.':
    'Seit deiner Krankheit ist dein EF deutlich gesunken: Steig behutsam wieder ein.',
  'Heat, fuelling, fatigue, caffeine and wrist-optical heart rate distort EF.':
    'Hitze, Verpflegung, Müdigkeit, Koffein und optische Pulsmessung am Handgelenk verfälschen den EF.',
  'From your last 60 activities the app estimates, for the bike, FTP, maximal aerobic power (MAP), VO2max, fractional utilisation, aerobic endurance, fatigue resistance and anaerobic capacity; for running, critical speed, D′ and threshold pace.':
    'Aus deinen letzten 60 Aktivitäten schätzt die App fürs Rad FTP, maximale aerobe Leistung (MAP), VO2max, fraktionelle Ausschöpfung, aerobe Ausdauer, Ermüdungsresistenz und anaerobe Kapazität; fürs Laufen kritische Geschwindigkeit, D′ und Schwellentempo.',
  'FTP comes from your best efforts between 10 and 60 minutes, MAP from your best 4 to 6 minutes, VO2max from MAP per kilogram (10.8 × W/kg + 7). From these values the app names your likely limiter, such as threshold, VO2max or durability.':
    'Die FTP kommt aus deinen besten Leistungen zwischen 10 und 60 Minuten, die MAP aus deinen besten 4 bis 6 Minuten, die VO2max aus der MAP pro Kilogramm (10,8 × W/kg + 7). Aus diesen Werten benennt die App deinen wahrscheinlichen Limiter, etwa Schwelle, VO2max oder Ermüdungsresistenz.',
  'Every value carries a confidence and the evidence behind it. Where data are missing, it says unknown instead of guessing. Fixed rules compute all of this, with no language model, so the same data always give the same result.':
    'Jeder Wert trägt eine Sicherheit und die Belege dahinter. Wo Daten fehlen, steht „unbekannt“ statt einer Vermutung. All das rechnen feste Regeln, ohne Sprachmodell, deshalb ergeben dieselben Daten immer dasselbe Ergebnis.',
  'Periodisation': 'Periodisierung',
  'The app works out where you are in the season: transition, base, build, race-specific phase or taper. It reads this from your next race and the calendar month, shifted by six months in the southern hemisphere. Build starts 14 weeks before a race, the race-specific phase 6 weeks before, the taper 10 days before. Without a race, the emphasis changes every four weeks.':
    'Die App bestimmt, wo du in der Saison stehst: Übergang, Grundlage, Aufbau, wettkampfspezifische Phase oder Tapering. Das liest sie aus deinem nächsten Rennen und dem Kalendermonat, auf der Südhalbkugel um sechs Monate verschoben. Der Aufbau beginnt 14 Wochen vor einem Rennen, die wettkampfspezifische Phase 6 Wochen vorher, das Tapering 10 Tage vorher. Ohne Rennen wechselt der Schwerpunkt alle vier Wochen.',
  'Load follows a 3:1 rhythm: three loading weeks, then a lighter one, counted from the weeks you actually trained. A plan by week for the next 12 weeks sets the hours, the number of hard sessions and the key session. A week’s target grows by at most a tenth of your recent average. These targets guide the plan; they are not enforced.':
    'Die Belastung folgt einem 3:1-Rhythmus: drei Belastungswochen, dann eine leichtere, gezählt nach den Wochen, die du wirklich trainiert hast. Ein Wochenplan für die nächsten 12 Wochen legt die Stunden, die Zahl der harten Einheiten und die Schlüsseleinheit fest. Das Ziel einer Woche wächst um höchstens ein Zehntel deines jüngsten Durchschnitts. Diese Ziele leiten den Plan; erzwungen werden sie nicht.',
  'With the goal to stay healthy there is no season: the same steady week all year.':
    'Mit dem Ziel, gesund zu bleiben, gibt es keine Saison: das ganze Jahr dieselbe gleichmäßige Woche.',
  'The plan': 'Der Plan',
  'A language model writes your daily plan for the next 14 days and the coach’s replies. By default it is Google’s Gemini 3.5 Flash-Lite. It is given the values above: load, fitness, performance estimate, phase and week targets, together with your availability and what you told the coach.':
    'Ein Sprachmodell schreibt deinen Tagesplan für die nächsten 14 Tage und die Antworten des Coaches. Standardmäßig ist das Gemini 3.5 Flash-Lite von Google. Es bekommt die Werte oben: Belastung, Fitness, Leistungsschätzung, Phase und Wochenziele, dazu deine Verfügbarkeit und was du dem Coach gesagt hast.',
  'Before a plan is saved, rules in the code check it:': 'Bevor ein Plan gespeichert wird, prüfen ihn Regeln im Code:',
  'Sessions keep to the limits you set: none on a day you cannot train, none longer than you allow.':
    'Einheiten halten sich an deine Grenzen: keine an einem Tag, an dem du nicht trainieren kannst, keine länger als erlaubt.',
  'When the plan is rewritten automatically, today and the days you edited, completed or trained on stay as they are.':
    'Schreibt die App den Plan automatisch neu, bleiben heute und die Tage, die du bearbeitet, abgehakt oder trainiert hast, wie sie sind.',
  'Watts are removed where no FTP backs them, and the named zone and the watts are made to agree.':
    'Watt fallen weg, wo keine FTP dahintersteht, und die genannte Zone und die Watt werden in Einklang gebracht.',
  'A change that creates a new clash is undone: two strength days back to back, heavy strength work before intervals, or more running than your legs are used to.':
    'Eine Änderung, die einen neuen Konflikt schafft, wird rückgängig gemacht: zwei Krafttage hintereinander, schweres Krafttraining vor Intervallen oder mehr Laufen, als deine Beine gewohnt sind.',
  'After a warning sign such as chest pain, every session is rest until a doctor has cleared you.':
    'Nach einem Warnzeichen wie Brustschmerz ist jede Einheit Ruhe, bis eine Ärztin oder ein Arzt dich freigegeben hat.',
  'While you have a fever, every session is rest; while you are ill without one, hard sessions become easy. After glandular fever, hard sessions stay easy for about a month, or until a doctor has cleared you.':
    'Solange du Fieber hast, ist jede Einheit Ruhe; bist du ohne Fieber krank, werden harte Einheiten locker. Nach Pfeifferschem Drüsenfieber bleiben harte Einheiten etwa einen Monat lang locker oder bis eine Ärztin oder ein Arzt dich freigegeben hat.',
  'The coach is not a doctor. These rules are caution for your training, not a diagnosis or treatment; for questions about your health, get medical advice.':
    'Der Coach ist kein Arzt. Diese Regeln sind Vorsicht fürs Training, keine Diagnose und keine Behandlung; bei Fragen zu deiner Gesundheit hol dir ärztlichen Rat.',
  'Hypotheses and predictions': 'Hypothesen und Vorhersagen',
  'After every session the app forms hypotheses from the performance estimate, such as “threshold is the limiter”, each with its evidence, a confidence and other possible explanations. A hypothesis the data no longer support loses confidence and is eventually dropped. Your first rides test what the coach assumed at the start, such as your weekly hours.':
    'Nach jeder Einheit bildet die App Hypothesen aus der Leistungsschätzung, etwa „die Schwelle ist der Limiter“, jede mit ihren Belegen, einer Sicherheit und anderen möglichen Erklärungen. Eine Hypothese, die die Daten nicht mehr stützen, verliert an Sicherheit und fällt schließlich weg. Deine ersten Fahrten prüfen, was der Coach am Anfang angenommen hat, etwa deine Wochenstunden.',
  'Once a week the language model proposes predictions about numbers the app computes: the fitness of a sport, the FTP or pace estimate, or the hours a week, each with a target and a due date. On the due date the app checks them itself; the model never grades its own predictions. Expert mode lists each one with what happened, and the hit rate from 20 checked predictions on.':
    'Einmal pro Woche schlägt das Sprachmodell Vorhersagen über Zahlen vor, die die App berechnet: die Fitness einer Sportart, die FTP- oder Pace-Schätzung oder die Stunden pro Woche, jeweils mit einem Zielwert und einem Stichtag. Am Stichtag prüft die App sie selbst; das Modell bewertet seine Vorhersagen nie. Der Expertenmodus zeigt jede mit dem, was eingetreten ist, und ab 20 geprüften Vorhersagen die Trefferquote.',
  'The knowledge base': 'Die Wissensbasis',
  'In the coach chat, and only there, the app looks up passages from a small knowledge base when a question calls for sports science. Passages are found by the similarity of their text to the question, and only those above a fixed threshold reach the coach.':
    'Im Coach-Chat, und nur dort, schlägt die App Abschnitte in einer kleinen Wissensbasis nach, wenn eine Frage Sportwissenschaft braucht. Gefunden werden die Abschnitte über die Ähnlichkeit ihres Textes mit der Frage, und nur die über einer festen Schwelle erreichen den Coach.',
  'What the app fetches from the internet': 'Was die App aus dem Internet holt',
  'The coach does not search the web. Nothing is added to the knowledge base while the app runs: it is a fixed set of files that ships with the app.':
    'Der Coach sucht nicht im Web. Zur Wissensbasis kommt im laufenden Betrieb nichts hinzu: Sie ist ein fester Satz Dateien, der mit der App ausgeliefert wird.',
  'The app does talk to other services, each for one job:': 'Mit anderen Diensten spricht die App schon, jeweils für eine Aufgabe:',
  'the language model provider, Google by default, for the plan, the chat and the knowledge-base search;':
    'mit dem Anbieter des Sprachmodells, standardmäßig Google, für den Plan, den Chat und die Suche in der Wissensbasis;',
  'intervals.icu for your activities (a direct Strava connection is switched off);':
    'mit intervals.icu für deine Aktivitäten (eine direkte Strava-Verbindung ist abgeschaltet);',
  'Open-Meteo for the weather forecast and for finding your home location;':
    'mit Open-Meteo für die Wettervorhersage und um deinen Wohnort zu finden;',
  'a mail service for account emails, and a notification service that tells the operator about faults.':
    'mit einem Maildienst für E-Mails zu deinem Konto und einem Benachrichtigungsdienst, der den Betreiber über Störungen informiert.',
  'Limits': 'Grenzen',
  'The time constants of 42 and 7 days are the common defaults. They are not fitted to you, although people adapt and recover at different rates.':
    'Die Zeitkonstanten von 42 und 7 Tagen sind die üblichen Standardwerte. Sie sind nicht an dich angepasst, obwohl Menschen sich unterschiedlich schnell anpassen und erholen.',
  'Loads from heart rate, the import source, reported effort or duration are estimates. The load per hour for each sport is an assumption.':
    'Belastungen aus Herzfrequenz, von der Importquelle, aus angegebener Anstrengung oder Dauer sind Schätzungen. Die Belastung pro Stunde je Sportart ist eine Annahme.',
  'No transfer between sports is modelled: a long hike adds nothing to your cycling fitness here.':
    'Übertragung zwischen Sportarten ist nicht modelliert: Eine lange Wanderung bringt deiner Rad-Fitness hier nichts.',
  'The plan comes from a language model. The rules catch the errors they were written for, not every error.':
    'Der Plan kommt von einem Sprachmodell. Die Regeln fangen die Fehler, für die sie geschrieben sind, nicht jeden Fehler.',
  'The language model picks what to predict, so the hit rate measures its calls, not the coaching as a whole.':
    'Was vorhergesagt wird, wählt das Sprachmodell; die Trefferquote misst also seine Vorhersagen, nicht das Coaching als Ganzes.',
  'The knowledge base holds summaries written for this app, partly drafted with an AI model, not the studies themselves. A summary can simplify or miss a nuance.':
    'Die Wissensbasis enthält Zusammenfassungen, die für diese App geschrieben wurden, teils mit einem KI-Modell entworfen, nicht die Studien selbst. Eine Zusammenfassung kann vereinfachen oder eine Feinheit verfehlen.',
  'Every citation in it was checked against Europe PMC, or Crossref for the two works not indexed there, and every claim attributed to a study was compared with its abstract. Wrong references and the claims built on them were corrected.':
    'Jedes Zitat darin wurde gegen Europe PMC geprüft, bei den zwei dort nicht erfassten Werken gegen Crossref, und jede Aussage, die einer Studie zugeschrieben wird, mit deren Abstract verglichen. Falsche Angaben und die Aussagen, die darauf aufbauten, wurden korrigiert.',
  'The source code': 'Der Quellcode',
  'Critical Power and Power-Duration Model': 'Critical Power und Leistungs-Dauer-Modell',
  'Durability and Fatigue Resistance': 'Ermüdungsresistenz (Durability)',
  'HIIT and VO2max Development': 'HIIT und VO2max-Entwicklung',
  'HRV-Guided Training': 'HRV-gesteuertes Training',
  'Heat and Altitude Adaptation': 'Hitze- und Höhenanpassung',
  'Nutrition and Fuelling': 'Ernährung und Verpflegung',
  'Periodization': 'Periodisierung',
  'Load Progression and Injury': 'Belastungssteigerung und Verletzungen',
  'Illness and Overreaching': 'Krankheit und Überlastung',
  'Warning Signs and Medical Clearance': 'Warnzeichen und ärztliche Abklärung',
  'Sleep and Athletic Performance': 'Schlaf und Leistungsfähigkeit',
  'Strength Training for Endurance': 'Krafttraining für Ausdauersportler',
  'Tapering and Peaking': 'Tapering und Formaufbau',
  'Threshold Development': 'Schwellenentwicklung',
}

const germanNumber = (digits: string) => digits.replace(/,/g, '.')
const characters = (n: string) => (n === '1' ? '1 Zeichen' : `${n} Zeichen`)
const GERMAN_WEEKDAY: Record<string, string> = {
  Mon: 'Montag', Tues: 'Dienstag', Wednes: 'Mittwoch', Thurs: 'Donnerstag', Fri: 'Freitag', Satur: 'Samstag', Sun: 'Sonntag',
}
// A bound like 0.5 takes the German decimal comma; it has no thousands separator.
const germanDecimal = (value: string) => value.replace('.', ',')

/**
 * Server messages with numbers in them, which no fixed key can match
 * (ai-trainer-ops#121, slice 3). `translate` tries these when a German string
 * has no entry of its own. Each pattern is the server's sentence, anchored;
 * patterns.test.ts checks their fixed parts against the backend sources.
 */
/** The disciplines as the coach's notes name them (`domain/race_facts.py`). */
const GERMAN_DISCIPLINE: Record<string, string> = {
  'road race': 'Straßenrennen',
  criterium: 'Kriterium',
  'time trial': 'Zeitfahren',
  'hill climb': 'Bergzeitfahren',
  'gravel race': 'Gravelrennen',
  'cyclocross race': 'Cyclocross-Rennen',
  'mountain bike race': 'MTB-Rennen',
  'MTB cross-country (XC) race': 'MTB-Cross-Country (XC)',
  'MTB marathon': 'MTB-Marathon',
  'road running race': 'Straßenlauf',
  'trail running race': 'Traillauf',
  'uphill running race': 'Berglauf',
  'cross-country running race': 'Crosslauf',
  'track running race': 'Bahnlauf',
  race: 'Rennen',
}
const RACE_FACT = `(?:${[
  ...Object.keys(GERMAN_DISCIPLINE).map((name) => name.replace(/[\\()]/g, '\\$&')),
  '(?:over a fixed time of|expected to take about) [\\dhmin ]+',
  '\\d+(?:\\.\\d+)? km',
  '\\d+ m climbing',
].join('|')})`

function germanRaceFact(fact: string): string {
  if (fact.startsWith('"')) return `„${fact.slice(1, -1)}“`
  return (
    GERMAN_DISCIPLINE[fact] ??
    fact
      .replace('over a fixed time of', 'über eine feste Zeit von')
      .replace('expected to take about', 'erwartet etwa')
      .replace(/^(\d+)\.(\d+) km$/, '$1,$2 km')
      .replace('m climbing', 'Höhenmeter')
  )
}

export const DE_PATTERNS: ReadonlyArray<readonly [RegExp, (m: RegExpMatchArray) => string]> = [
  [
    /^The AI provider \(([^)]+)\) refused the API key\. If you added your own key, check it in Settings → Your AI Provider Key\.$/,
    (m) =>
      `Der KI-Anbieter (${m[1]}) hat den API-Schlüssel abgelehnt. Wenn du einen eigenen Schlüssel hinterlegt hast, prüf ihn unter Coach & KI → Dein KI-Schlüssel.`,
  ],
  [
    /^You have used the free coaching allowance: ([\d,]+) of ([\d,]+) tokens in the last (\d+) days\. Add your own AI key \(Gemini or OpenAI\) in Settings to keep going without a limit, or get in touch with whoever runs this coach\. The allowance frees up again as older usage ages out of the \3-day window\.$/,
    (m) =>
      `Du hast das freie Coaching-Kontingent aufgebraucht: ${germanNumber(m[1])} von ${germanNumber(m[2])} Tokens in den letzten ${m[3]} Tagen. Hinterleg in den Einstellungen deinen eigenen KI-Schlüssel (Gemini oder OpenAI), um ohne Grenze weiterzumachen, oder melde dich bei der Person, die diesen Coach betreibt. Das Kontingent wird wieder frei, sobald ältere Nutzung aus dem ${m[3]}-Tage-Fenster fällt.`,
  ],
  [
    /^If this address has an account, a link to reset the password is on its way\. It works for (\d+) minutes?\.$/,
    (m) => `Wenn zu dieser Adresse ein Konto gehört, ist ein Link zum Zurücksetzen des Passworts unterwegs. Er gilt ${m[1] === '1' ? '1 Minute' : `${m[1]} Minuten`}.`,
  ],
  // The limits the chat stores, as the chip under the reply names them
  // (availability.constraint_label; ai-trainer-ops#185, #231).
  [/^At most (\d+) min per session$/, (m) => `Höchstens ${m[1]} min pro Einheit`],
  [
    /^At most (\d+) min on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days$/,
    (m) => `${GERMAN_WEEKDAY[m[2]]}s höchstens ${m[1]} min`,
  ],
  // The other chips under a reply: a day the chat pinned or freed, and a goal with
  // a number on it (availability.constraint_label, goal_progress.goal_name;
  // ai-trainer-ops#265).
  [
    /^Long ride on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (\d{4})-(\d{2})-(\d{2})(?:, at least (\d+) min)?$/,
    (m) => `Lange Ausfahrt am ${GERMAN_WEEKDAY[m[1]]}, ${m[4]}.${m[3]}.${m[5] ? `, mindestens ${m[5]} min` : ''}`,
  ],
  [
    /^No training on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (\d{4})-(\d{2})-(\d{2})$/,
    (m) => `Kein Training am ${GERMAN_WEEKDAY[m[1]]}, ${m[4]}.${m[3]}.`,
  ],
  // A day away without the bike: rides only (ai-trainer-ops#136).
  [
    /^No rides on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (\d{4})-(\d{2})-(\d{2})$/,
    (m) => `Keine Fahrten am ${GERMAN_WEEKDAY[m[1]]}, ${m[4]}.${m[3]}.`,
  ],
  [
    /^([\d,]+) m of climbing in one (ride|week)$/,
    (m) => `${germanNumber(m[1])} Höhenmeter in einer ${m[2] === 'ride' ? 'Fahrt' : 'Woche'}`,
  ],
  [/^([\d,]+) km in one (ride|week)$/, (m) => `${germanNumber(m[1])} km in einer ${m[2] === 'ride' ? 'Fahrt' : 'Woche'}`],
  // A race in the coach's notes, as the app writes it there (ai-trainer-ops#258).
  [
    new RegExp(`^(\\d{4})-(\\d{2})-(\\d{2})(?: at (\\d{1,2}:\\d{2}))?: ("[^"]*"|${RACE_FACT})((?:, ${RACE_FACT})*)$`),
    (m) => {
      const said = [m[5], ...m[6].split(', ').slice(1)].map(germanRaceFact).join(', ')
      return `${m[3]}.${m[2]}.${m[1]}${m[4] ? ` um ${m[4]}` : ''}: ${said}`
    },
  ],
  // A limit for the next such day only (ai-trainer-ops#295).
  [
    /^At most (\d+) min on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (\d{4})-(\d{2})-(\d{2}) only$/,
    (m) => `Nur ${GERMAN_WEEKDAY[m[2]]}, ${m[5]}.${m[4]}.: höchstens ${m[1]} min`,
  ],
  // pydantic's own wording, which reaches the screen on a 422.
  [/^Input should be less than or equal to (-?[\d.]+)$/, (m) => `Der Wert darf höchstens ${germanDecimal(m[1])} sein.`],
  [/^Input should be greater than or equal to (-?[\d.]+)$/, (m) => `Der Wert muss mindestens ${germanDecimal(m[1])} sein.`],
  [/^Input should be less than (-?[\d.]+)$/, (m) => `Der Wert muss kleiner als ${germanDecimal(m[1])} sein.`],
  [/^Input should be greater than (-?[\d.]+)$/, (m) => `Der Wert muss größer als ${germanDecimal(m[1])} sein.`],
  [/^String should have at most (\d+) characters?$/, (m) => `Höchstens ${characters(m[1])}.`],
  [/^String should have at least (\d+) characters?$/, (m) => `Mindestens ${characters(m[1])}.`],
  [/^Field required$/, () => 'Dieses Feld fehlt.'],
  [/^Input should be a valid integer.*$/, () => 'Bitte eine ganze Zahl eingeben.'],
  [/^Input should be a valid number.*$/, () => 'Bitte eine Zahl eingeben.'],
  [/^Input should be a valid string.*$/, () => 'Bitte einen Text eingeben.'],
  [/^Input should be a valid boolean.*$/, () => 'Bitte ja oder nein wählen.'],
  [/^value is not a valid email address.*$/, () => 'Das ist keine gültige E-Mail-Adresse.'],
  [/^String should match pattern .*$/, () => 'Das Format stimmt nicht.'],
  [/^Input should be (?:'[^']*'(?:, | or )?)+$/, () => 'Bitte einen der angebotenen Werte wählen.'],
  [/^plan day (\d+) is invalid$/, (m) => `Plantag ${m[1]} ist ungültig.`],
  // The chip for glandular fever (ai-trainer-ops#387).
  [
    /^Glandular fever since (\d{4})-(\d{2})-(\d{2}): no hard training until (\d{4})-(\d{2})-(\d{2}) and a doctor's OK$/,
    (m) =>
      `Pfeiffersches Drüsenfieber seit ${m[3]}.${m[2]}.${m[1]}: kein hartes Training bis ${m[6]}.${m[5]}.${m[4]} und bis zum ärztlichen Okay`,
  ],
  // The other state chips under a reply (athlete_states.label and the labels
  // beside it). patterns.test.ts has a case for every kind.
  [
    /^Warning sign on (\d{4})-(\d{2})-(\d{2}): no training until a doctor has checked it$/,
    (m) => `Warnzeichen am ${m[3]}.${m[2]}.${m[1]}: kein Training, bis eine Ärztin oder ein Arzt es abgeklärt hat`,
  ],
  [
    /^Pain since (\d{4})-(\d{2})-(\d{2}): no big-gear or low-cadence work$/,
    (m) => `Schmerzen seit ${m[3]}.${m[2]}.${m[1]}: keine dicken Gänge, keine niedrige Trittfrequenz`,
  ],
  [
    /^Ill with fever (since|until) (\d{4})-(\d{2})-(\d{2}): no training$/,
    (m) => `Krank mit Fieber ${m[1] === 'since' ? 'seit' : 'bis'} ${m[4]}.${m[3]}.${m[2]}: kein Training`,
  ],
  [/^Ill (since|until) (\d{4})-(\d{2})-(\d{2})$/, (m) => `Krank ${m[1] === 'since' ? 'seit' : 'bis'} ${m[4]}.${m[3]}.${m[2]}`],
  [/^Tired for days: easy until (\d{4})-(\d{2})-(\d{2})$/, (m) => `Seit Tagen müde: locker bis ${m[3]}.${m[2]}.${m[1]}`],
  [/^Less to give on (\d{4})-(\d{2})-(\d{2})$/, (m) => `Weniger Kraft am ${m[3]}.${m[2]}.${m[1]}`],
  [
    /^Well again: easy days until (\d{4})-(\d{2})-(\d{2})$/,
    (m) => `Wieder gesund: lockere Tage bis ${m[3]}.${m[2]}.${m[1]}`,
  ],
]

