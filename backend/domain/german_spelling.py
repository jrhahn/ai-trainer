"""Swiss spelling in a German text the model wrote, put right (ai-trainer-ops#425).

The model writes "fliessend" and "planmässigen" now and then. Which German words
take ß is fixed, so code can put it right without a second model call. Only word
stems that are never spelled with ss outside Switzerland are here. What could
also be English or a surname stays as it is ("gross efficiency", "Weiss"), and so
does anything in quotes: an activity name is quoted exactly as it was written.
"""

import re

# A straight quote after a word closes one, or means inches (29"), so it opens none.
_QUOTED = (
    r"(?<!\w)\"[^\"\n]{1,80}\"|„[^“”\"\n]{1,80}[“”\"]|“[^”\n]{1,80}”|«[^»\n]{1,80}»"
)
_STEMS = "|".join(
    (
        # Anywhere in a word: "gleichmässig", "abschliessend", "Landstrasse".
        r"mässig|gemäss|gröss|süss|grüss|stöss|dreissig|fleiss|schweiss|massnahm",
        r"(?:sch|f|gen|g)liess|geniess|giess|schiess|strasse",
        # Only as the start of a word: "aussenden" is aus + senden, and "Grosse"
        # inside another word may be a name.
        r"\b(?:dr)?aussen(?!d)|\bausser|\bäusser|\bfüss|\bgrosse[mnrs]?\b",
        r"\bspass\b|\bbloss\b|\bstoss(?:en|t)?\b|\bliess(?:en|t)?\b|\bhiess(?:en|t)?\b",
        # Lower case only: with a capital these are surnames as well.
        r"(?-i:\bweiss(?:t|e[mnrs]?)?\b|\bheiss(?:en|t|e[mrs]?)?\b|\breiss(?:en|t)\b)",
        # Capital only: "fuss" is English.
        r"(?-i:\bFuss(?:es|ball|gelenk)?\b)",
    )
)
_PATTERN = re.compile(rf"(?P<quoted>{_QUOTED})|(?:{_STEMS})", re.IGNORECASE)


def with_eszett(text: str) -> str:
    """``text`` with ß in the words that are never written with ss in German."""
    return _PATTERN.sub(
        lambda m: m[0] if m["quoted"] else m[0].replace("ss", "ß"), text
    )
