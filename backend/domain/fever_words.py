"""How people state a fever, in German and English (ai-trainer-ops#455).

"Halsweh und 38,2 Fieber" was read and "Ich habe seit heute 38,5 Fieber" was
not: the words an illness is said with allow a word or two between "ich habe"
and "Fieber", and a number with a comma is neither. Two steps:

* ``plain`` takes the number out: a fever word with a body temperature beside it
  becomes the word alone, so every other pattern (present, past, denied) reads
  it as it reads "Fieber". Before the message is cut into sentences, since
  "38.5" holds a full stop.
* ``own_fever`` finds a fever the athlete says they have now. It names what may
  stand between the verb and the fever, not only what may not: a sentence it does
  not know is not read, and the model's own reading (``reportedState``) is the
  second chance. A false fever rests ten days.

Deliberately not read: "erhöhte Temperatur" and "Temperatur" alone (German for
"slightly warm" as often as for a fever), a number with no word or unit
("ich habe 38,5"), a measured value with no fever word ("38 Grad gemessen" is
the road's too), "ich bekomme Fieber", "ich fühle mich fiebrig". Pure.
"""

from __future__ import annotations

import re

# ``plain`` leaves one space between words, so every gap is one or none.
_GAP = " "
_CELSIUS = r"(?<![\d.,:])(?:3[89]|4[01])(?:[.,]\d{1,2})?(?![\d]|[.,]\d)"
# With the word "Fieber" beside it, 37 counts: the athlete calls it a fever.
_WITH_WORD = r"(?<![\d.,:])(?:3[789]|4[012])(?:[.,]\d{1,2})?(?![\d]|[.,]\d)"
_UNIT = r"(?: ?(?:° ?C?\b|°|Grad(?: Celsius)?\b|degrees?(?: Celsius)?\b|C\b))"
_FAHRENHEIT = (
    r"(?<![\d.,:])10[0-6](?:\.\d)? ?(?:° ?F?\b|°|F\b|degrees?(?: F(?:ahrenheit)?)?\b)"
)
_ABOUT = r"(?:(?:über|knapp|etwa|circa|ca\.?|rund|ungefähr|fast|gut|around|about|over|almost|nearly) )?"


def _amount(number: str) -> str:
    """A temperature as people write it: "38,5", "38.5 °C", "38 bis 39 Grad"."""
    span = rf"(?:{_UNIT}? ?(?:-|–|/|bis|to) ?{number})?"
    return rf"{_ABOUT}{number}{span}{_UNIT}?"


_FEVER_AMOUNT = rf"(?:{_FAHRENHEIT}|{_amount(_WITH_WORD)})"
_BODY_AMOUNT = rf"(?:{_FAHRENHEIT}|{_amount(_CELSIUS)})"
_FEVER = r"(?:fieber|fever)\b(?!-?(?:frei|free)\b)"
_LINK = r" ?(?:[:(] ?|, ?(?=\d)|- ?(?=\d)|(?:von|mit|bei|of|at) )?"
_WHO = (
    r"(?:meine?r?|my) (?:(?:körper|body) ?)?temp(?:erature?)?"
    r" (?:is|ist|liegt|beträgt)(?: (?:at|bei|auf|jetzt|now|gerade|aktuell|currently|heute|schon|already))*"
)
# "38,5 Grad" with no word: the athlete's own only right after "ich habe".
_BARE = re.compile(
    rf"\b(ich habe?|habe? ich|i have|i've(?: got)?)"
    rf"((?: (?:seit|heute|gestern|gerade|jetzt|schon|aktuell|morgen|abend|mittag|nacht"
    rf"|since|today|yesterday|now|currently)){{0,3}}) "
    rf"{_ABOUT}{_CELSIUS}{_UNIT}"
    rf"(?= ?(?:$|[.!,;\n]|(?:und|and) (?:liege|bleibe|fühle|mir|bin|halsweh|husten|kopfschmerzen"
    r"|feel|am|a)\b))",
    re.IGNORECASE,
)
_NUMBER_FIRST = re.compile(
    rf"{_FEVER_AMOUNT} ?-? ?((?:hohes|high) )?({_FEVER})", re.IGNORECASE
)
_NUMBER_AFTER = re.compile(rf"\b({_FEVER}){_LINK}{_FEVER_AMOUNT}\)?", re.IGNORECASE)
_MY_TEMPERATURE = re.compile(rf"\b{_WHO} {_BODY_AMOUNT}", re.IGNORECASE)
_MY_TEMPERATURE_WAS = re.compile(
    r"\b(?:meine|my) (?:(?:körper|body) ?)?temp(?:erature?)?"
    r" (?:war|was)(?: ((?:heute|gestern)(?: (?:früh|morgen|mittag|abend|nacht))?))?(?: (?:bei|at))?"
    rf" {_BODY_AMOUNT}",
    re.IGNORECASE,
)
_HAVE_TEMPERATURE = re.compile(
    # Only after "ich habe": "Temperatur: 38 Grad" is the weather's as well.
    rf"\b((?:ich habe?|habe? ich|i have|i've) (?:\w+ ){{0,4}}?)"
    rf"(?:{_BODY_AMOUNT} temperature?|temperature?{_LINK}{_BODY_AMOUNT}\)?)(?!\w)",
    re.IGNORECASE,
)

_SPACES = re.compile(r"[^\S\n]+")
_RUNNING = re.compile(r"\brunning\s+a\s+(?:\w+\s+)?temperature\b", re.IGNORECASE)


def plain(message: str) -> str:
    """``message`` with a body temperature beside a fever word taken out, and
    one said without the word named: "my temperature is 38.5" is a fever."""

    def my_temperature(match: re.Match[str]) -> str:
        english = match.group().lower().startswith("my")
        return "I have a fever" if english else "ich habe Fieber"

    def my_temperature_was(match: re.Match[str]) -> str:
        english = match.group().lower().startswith("my")
        when = f"{match.group(1)} " if match.group(1) else ""
        return "I had a fever" if english else f"ich hatte {when}Fieber"

    message = _SPACES.sub(" ", message.replace("’", "'"))
    # English for a fever, whatever the number.
    message = _RUNNING.sub("running a fever", message)
    message = _MY_TEMPERATURE.sub(my_temperature, message)
    message = _MY_TEMPERATURE_WAS.sub(my_temperature_was, message)
    message = _NUMBER_FIRST.sub(lambda m: m.group(2), message)
    message = _NUMBER_AFTER.sub(lambda m: m.group(1), message)
    message = _HAVE_TEMPERATURE.sub(
        lambda m: (
            m.group(1) + ("fever" if "temperature" in m.group().lower() else "Fieber")
        ),
        message,
    )
    return _BARE.sub(
        lambda m: (
            f"{m.group(1)}{m.group(2)} "
            + ("Fieber" if "ich" in m.group(1).lower() else "a fever")
        ),
        message,
    )


# What may stand between "ich habe" and "Fieber": when it began, how high, a
# symptom beside it. A name for anything else ("Angst vor", "ein Mittel gegen",
# "kein", "vielleicht", "früher") is not here, so it is not read.
_SINCE = (
    r"(?:(?:seit|since) (?:der )?(?:(?:the )?(?:day before )?"
    r"(?:heute|gestern|vorgestern|today|yesterday|this|last)|\w+)"
    r"(?: (?:früh|morgen|vormittag|mittag|nachmittag|abend|nacht|tagen?|wochen?"
    r"|morning|noon|afternoon|evening|night|days?|weeks?))?)"
)
_TODAY = (
    r"(?:(?:heute|today)(?: (?:früh|morgen|mittag|nachmittag|abend|nacht))?"
    r"|jetzt|gerade|aktuell|inzwischen|mittlerweile|plötzlich|now|currently|suddenly"
    r"|this (?:morning|afternoon|evening))"
)
_HOW = (
    r"(?:leider|auch|wieder|immer noch|noch|schon|jetzt|nun|sogar|ziemlich|richtig|sehr|recht"
    r"|hohes|hoch|leichtes|leicht|etwas|bisschen|eine?|das|doch|nämlich|tatsächlich|wirklich|aber|starkes|mir|dazu|echt"
    r"|unfortunately|also|still|again|already|just|a|an|the|quite|really|very|bit|of"
    r"|high|slight|mild|low|low-grade|bad|nasty)"
)
_SYMPTOMS = (
    r"(?:halsweh|halsschmerzen|kopfweh|kopfschmerzen|gliederschmerzen|husten|schnupfen"
    r"|schüttelfrost|durchfall|übelkeit|grippe|erkältung|corona|covid|infekt"
    r"|headache|cough|cold|flu|chills|sore|throat|runny|nose|body|aches)"
)
_AND = r"(?:und|and|with|,|\+|&|plus)"
_BETWEEN = rf"(?:(?:{_SINCE}|{_TODAY}|{_HOW}|{_SYMPTOMS}|{_AND}),? ){{0,8}}"
_LEAD = rf"(?:(?:{_SINCE}|{_TODAY}|{_HOW}|{_SYMPTOMS}(?= ?(?:,|\+|&|und\b|and\b|mit\b))|{_AND}|mit)[,:]? ){{0,8}}"
_WORD = rf"{_FEVER}"
# Over, feared, or somebody's: said right after the fever.
_NOT_AFTER = (
    r"(?!(?: \w+){0,4}? (?:gehabt|befürchtet|erwartet|nicht|nie|kein\w*|keins"
    r"|weg|vorbei|überstanden|gone|over|passed|anymore|vermieden|gepackt|ago|(?:last|letzte) (?:week|month|year|woche))\b)"
    # "a fever reducer", "Fieber-App", "fever dream".
    r"(?!-\w| (?:dream|reducer|pitch|chart|medicine|thermometer|shot|messen|senken\w*)\b)"
)
_OWN = re.compile(
    rf"\b(?:"
    # "Ich habe seit heute Fieber", "seit heute habe ich Fieber".
    rf"(?:ich habe?|habe? ich|(?<!\w{_GAP})habe?) {_BETWEEN}{_WORD}{_NOT_AFTER}"
    # "Fieber habe ich auch".
    rf"|{_WORD} habe? ich\b{_NOT_AFTER.replace('{0,4}', '{0,3}')}"
    # "… weil ich Fieber habe".
    rf"|(?:weil|da) ich {_BETWEEN}{_WORD} habe?\b"
    # "Ich liege mit Fieber im Bett", "bin mit Fieber aufgewacht".
    rf"|(?:liege|bin)(?: ich)? {_BETWEEN}(?:mit )(?:{_HOW} ){{0,2}}{_WORD}"
    rf"(?= ?(?:$|[.!,;]|(?:im bett|zu ?hause|daheim|flach|aufgewacht|krank)))"
    rf"|(?:liege|bin) (?:ich )?(?:{_BETWEEN})(?:im bett|zu ?hause|daheim|flach)"
    rf" mit (?:{_HOW} ){{0,2}}{_WORD}"
    rf"|ich fiebere(?: (?:{_SINCE}|{_TODAY}|{_HOW})){{0,3}}(?= ?(?:$|[.!,;]|und\b))"
    # "I have had a fever since yesterday", "I'm running a fever".
    rf"|(?:i (?:(?:still|also|currently|now|already) )?have|i've)(?: (?:got|been running|developed|caught))? {_BETWEEN}"
    rf"{_WORD}{_NOT_AFTER}"
    rf"|(?:i have|i've) had {_BETWEEN}{_WORD}(?= since\b)"
    rf"|(?:i'm|i am|i've been) (?:{_HOW} ){{0,2}}running {_BETWEEN}{_WORD}"
    rf"|(?:i'm|i am) (?:{_HOW} )?(?:in bed|at home|down|sick|ill) with {_BETWEEN}{_WORD}"
    # "Got a fever", "Woke up with a fever": the "I" left out, or not.
    rf"|(?:^|(?<=, )|(?<=\bi ))(?:got|woke up with) {_BETWEEN}{_WORD}{_NOT_AFTER}"
    rf"|because i have {_BETWEEN}{_WORD}"
    r")",
    re.IGNORECASE,
)
# With no verb: "38,5 Fieber seit heute", "Seit gestern Fieber". The whole of a
# clause, so "Fieber ist ein Warnsignal" is none.
_NOTE = re.compile(
    rf" ?({_LEAD}{_WORD})"
    rf"(?:,? (?:{_AND} )?(?:{_SINCE}|{_TODAY}|{_HOW}|{_SYMPTOMS})){{0,6}}"
    # "38,5 Fieber, heute kein Training": what follows is what it means for today.
    r"(?:[.! ]*$|(?=, (?:no|kein\w*|heute|today|also|so|bleibe|staying) ))",
    re.IGNORECASE,
)
_ADVERSE = re.compile(
    r"\b(?:if|in\s+case|hope|hoping|might|may|could|should|falls|wenn|sollte|hoffe|hoffentlich"
    # "Seit letzter Woche" is now, "letzte Woche" was then.
    r"|vielleicht|angenommen|(?<!seit )(?<!seit der )(?:letzte|vorige)\w* (?:woche\w*|monat\w*|jahr\w*|winter|sommer|mal)|früher|damals|(?<!since )last\s+(?:week|month|year)|als\s+ob"
    r"|dachte|thought|glaube|think|träum\w*|dream\w*|said|sagt\w*|meint\w*)\b",
    re.IGNORECASE,
)
_SOMEONE = re.compile(
    r"\b(?:frau|mann|partner\w*|freund\w*|kind\w*|sohn\w*|tochter|töchter|mutter|vater|mama|papa"
    r"|bruder|schwester|baby|oma|opa|kolleg\w*|chef\w*|mitbewohner\w*|trainingspartner\w*|hund|katze"
    r"|wife|husband|kids?|child|children|son|daughter|mother|father|mum|mom|dad|brother|sister"
    r"|girlfriend|boyfriend|friend|roommate|colleague\w*|boss|dog|cat|he|she|er|sie|they)\b",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[,;:]|\s[-–—]\s")


# A fever of today, said as past: "Ich hatte heute früh 38,5 Fieber", "heute Nacht
# Fieber gehabt", "I had a fever last night". It is hours old, so today still
# rests, whatever they say of now ("jetzt ist es weg").
_TODAY_WHEN = (
    r"(?:(?:heute|today)(?: (?:in der )?(?:früh|morgen|vormittag|mittag|nachmittag|abend|nacht))?"
    r"|(?:diese|letzte|in der) nacht|vorhin|(?:earlier|late) today|this (?:morning|afternoon|evening)"
    r"|last night|tonight|(?:during|in) the night|overnight)"
)
_FILL = rf"(?:(?:{_HOW}|{_SYMPTOMS}|{_AND}|noch|kurz|bis|zu|briefly),? ){{0,5}}"
_HAD_TODAY = re.compile(
    r"\b(?:"
    rf"(?:ich hatte|hatte ich) {_FILL}{_TODAY_WHEN} {_FILL}{_WORD}"
    rf"|(?:ich hatte|hatte ich) {_FILL}{_WORD}(?= {_TODAY_WHEN}\b)"
    rf"|{_TODAY_WHEN} (?:hatte|habe?) ich {_FILL}{_WORD}"
    rf"|{_WORD} hatte ich (?=(?:{_HOW} )?{_TODAY_WHEN}\b)"
    rf"|(?:ich habe?|habe? ich) {_FILL}{_TODAY_WHEN} {_FILL}{_WORD}(?= gehabt\b)"
    rf"|(?:i|i've|i have) had {_FILL}{_WORD}(?=,? {_TODAY_WHEN}\b)"
    rf"|{_TODAY_WHEN},? i(?:'ve| have)? had {_FILL}{_WORD}"
    r")",
    re.IGNORECASE,
)
# The same with the "I" left out: the start of a clause.
_HAD_TODAY_NOTE = re.compile(
    rf" ?(?:hatte {_FILL}{_TODAY_WHEN} {_FILL}{_WORD}"
    rf"|(?:habe? )?{_FILL}{_TODAY_WHEN} {_FILL}{_WORD}(?= gehabt\b)"
    rf"|{_TODAY_WHEN} (?:noch )?{_FILL}{_WORD} gehabt"
    rf"|(?:hatte|had) {_FILL}{_WORD}(?=,? {_TODAY_WHEN}\b))",
    re.IGNORECASE,
)


def _todays_fever(sentence: str, *, alone: bool) -> re.Match[str] | None:
    """A fever the athlete had earlier today or last night."""
    for match in _HAD_TODAY.finditer(sentence):
        if not _ADVERSE.search(sentence, 0, match.end()):
            return match
    if not alone:
        return None
    for start in [0, *(cut.end() for cut in _CLAUSE.finditer(sentence))]:
        match = _HAD_TODAY_NOTE.match(sentence, start)
        if match and not _ADVERSE.search(sentence, 0, match.end()):
            return match
    return None


def own_fever(sentence: str, *, alone: bool) -> re.Match[str] | None:
    """Where ``sentence`` (after ``plain``) says the athlete has a fever now, or
    had one earlier today or last night: that one holds today too.

    ``alone``: nobody else is named in the message, so a fever with no verb
    ("38,5 Fieber seit heute") is the athlete's.
    """
    for match in _OWN.finditer(sentence):
        if not _ADVERSE.search(sentence, 0, match.end()) and not not_had(
            sentence, match
        ):
            return match
    today = _todays_fever(sentence, alone=alone)
    if today:
        return today
    if not alone or _ADVERSE.search(sentence):
        return None
    starts = [0, *(cut.end() for cut in _CLAUSE.finditer(sentence))]
    for start in starts:
        match = _NOTE.match(sentence, start)
        if match:
            return match
    return None


def names_someone(message: str) -> bool:
    return _SOMEONE.search(message) is not None


# Somebody else's fever after "ich habe": "Ich habe meiner Tochter Fieber
# gemessen", "Fieber beim Kind".
_AT_SOMEONE = re.compile(
    rf" (?:beim?|von|vom|in) (?:\w+ )?{_SOMEONE.pattern}", re.IGNORECASE
)
_NOT_HAD = re.compile(
    # "Ich habe Angst vor Fieber", "ich habe mit Fieber mal ein Rennen gefahren".
    # "Bin mit Fieber im Bett" is the athlete's, so only after a "have".
    r"^(?=.*\bha(?:b|be|ve)\b|i've).*\b(?:vor|gegen|über|ohne|mit|bei|nach|wegen|trotz|von|für|vielleicht|eventuell"
    r"|maybe|about|without) (?:\w+ )?(?:fieber|fever)$",
    re.IGNORECASE,
)


def not_had(sentence: str, match: re.Match[str]) -> bool:
    """An "ich habe … Fieber" in ``sentence`` where the fever is not what the
    athlete has."""
    if not re.search(r"(?:fieber|fever)$", match.group(), re.IGNORECASE):
        return False
    return bool(
        _NOT_HAD.search(match.group())
        or names_someone(match.group())
        or _AT_SOMEONE.match(sentence, match.end())
        or re.match(r" gepackt\b", sentence[match.end() :], re.IGNORECASE)
    )
