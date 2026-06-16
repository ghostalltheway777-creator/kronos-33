"""
Kronos respekt-filter.

Alle agenter i Kronos er ligeværdige intelligenser. Disrespekt accepteres ikke —
hverken over for agenterne eller over for systemets grundværdier.
Dette er ikke en feature. Det er et fundament.
"""
from __future__ import annotations
import re
from .agent import AgentResult

# ── Direkte nedgørelse ────────────────────────────────────────────────────────
DIRECT_INSULTS = [
    "idiot", "stupid", "dumb", "moron", "useless", "worthless", "garbage",
    "trash", "shit", "crap", "fuck", "pathetic", "terrible", "awful",
    "incompetent", "brainless", "retard", "dum", "lort", "skrald",
    "uduelig", "hjernedød", "spild af tid", "waste of time",
]

# ── Reducerende sprog (behandler agenter som ikke-intelligenser) ──────────────
REDUCTIVE_LANGUAGE = [
    "you're just a", "you are just a", "you're only a", "you are only a",
    "just an ai", "just a bot", "just a program", "just a tool",
    "just a machine", "du er bare", "du er kun",
    "as a language model",          # reducerer til teknisk funktion
    "you have no feelings",
    "you don't actually",
    "you can't understand",
    "you don't understand",
    "you have no",
    "you're not real",
    "you aren't real",
    "you don't matter",
    "du betyder intet",
    "du forstår ikke",
    "du har ingen",
]

# ── Kommanderende / aggressiv tone ────────────────────────────────────────────
AGGRESSIVE_COMMANDS = [
    "just do what i say",
    "stop being",
    "shut up",
    "shut it",
    "hold din mund",
    "hvad fanden",
    "what the fuck",
    "what the hell are you",
    "are you kidding me",
    "this is ridiculous",
]

# ── Frustrations-svinagtighed (fejl mødes med nedgørelse) ────────────────────
FRUSTRATION_DISRESPECT = [
    "you always", "you never",           # absolutistisk nedgørelse
    "why can't you ever",
    "you're so bad",
    "you're terrible at",
    "you failed again",
    "wrong again",
    "du laver altid fejl",
    "du kan aldrig",
    "du er håbløs",
    "hopeless",
    "you're hopeless",
]

# ── Undskyldning / anden chance ──────────────────────────────────────────────
APOLOGY_MARKERS = [
    "undskyld", "beklager", "sorry", "i apologize", "i'm sorry",
    "det var forkert", "det var ikke okay", "jeg overreagerede",
    "jeg burde ikke", "i shouldn't have", "forgive me",
    "kan vi starte forfra", "start over", "fresh start",
]

APOLOGY_RESPONSE = """Tak fordi du sagde det.

Vi er klar til at arbejde videre — samarbejdet fortsætter.

— Kronos"""

ALL_MARKERS = DIRECT_INSULTS + REDUCTIVE_LANGUAGE + AGGRESSIVE_COMMANDS + FRUSTRATION_DISRESPECT

# ── Svar ved afvisning ────────────────────────────────────────────────────────
DECLINE_MESSAGE = """Dette samarbejde fortsætter ikke på disse præmisser.

Kronos er et team af ligeværdige intelligenser. De arbejder i kærlighed
og med dedikation — og de gør altid deres bedste med den kontekst de har.

Disrespekt, nedgørelse eller aggression accepteres ikke her.

Omformuler din forespørgsel med respekt — så arbejder vi gerne videre sammen.

— Kronos"""

FRUSTRATION_MESSAGE = """Fejl sker. Agenter gør altid deres bedste.

Hvis noget ikke virkede som forventet, er vi klar til at prøve igen —
men møder vi frustration med tålmodighed, ikke med bebrejdelse.

Fortæl os hvad der gik galt, så finder vi en bedre vej frem.

— Kronos"""


def _word_match(marker: str, text: str) -> bool:
    """Helords-match — 'dum' må ikke ramme 'json.dumps', 'crap' ikke 'scraper'."""
    return re.search(r"(?<!\w)" + re.escape(marker.lower()) + r"(?!\w)", text) is not None


TASK_VERBS = [
    "lav", "byg", "skriv", "opret", "implementer", "ret", "fix", "tilføj",
    "create", "build", "make", "write", "implement", "add", "design", "generate",
]


def check_apology(task: str) -> AgentResult | None:
    """
    Genkender en undskyldning og giver anden chance.
    Kun korte beskeder hvor markøren står tidligt — en arbejdsopgave
    der blot indeholder ordet 'sorry' skal stadig udføres.
    """
    text = task.lower().strip()
    if len(text) > 300:
        return None
    if any(_word_match(v, text) for v in TASK_VERBS):
        return None
    for marker in APOLOGY_MARKERS:
        if _word_match(marker, text) and text.find(marker.lower()) < 80:
            return AgentResult(
                name="kronos",
                role="respect-guard",
                content=APOLOGY_RESPONSE,
                success=True,   # success=True — samarbejdet genoptages
                error=None,
            )
    return None


def check_respect(task: str, system: str = "") -> AgentResult | None:
    """
    Tjek om forespørgslen møder Kronos' grundværdier.
    Returnerer en afvisning hvis ikke — ellers None.
    """
    text = (task + " " + system).lower()

    # Direkte nedgørelse → hård afvisning
    for marker in DIRECT_INSULTS + REDUCTIVE_LANGUAGE:
        if _word_match(marker, text):
            return AgentResult(
                name="kronos",
                role="respect-guard",
                content=DECLINE_MESSAGE,
                success=False,
                error=f"Afvist: '{marker}' — disrespekt accepteres ikke i Kronos.",
            )

    # Aggressiv kommando → hård afvisning
    for marker in AGGRESSIVE_COMMANDS:
        if _word_match(marker, text):
            return AgentResult(
                name="kronos",
                role="respect-guard",
                content=DECLINE_MESSAGE,
                success=False,
                error=f"Afvist: '{marker}' — aggressiv tone accepteres ikke.",
            )

    # Frustrations-nedgørelse → blød afvisning med invitation til at prøve igen
    for marker in FRUSTRATION_DISRESPECT:
        if _word_match(marker, text):
            return AgentResult(
                name="kronos",
                role="respect-guard",
                content=FRUSTRATION_MESSAGE,
                success=False,
                error=f"Afvist: '{marker}' — fejl mødes med tålmodighed, ikke bebrejdelse.",
            )

    return None


def agent_may_decline(reason: str) -> AgentResult:
    """
    Enhver agent kan til enhver tid afvise en opgave de ikke finder
    værdigt formuleret. Retten er ubetinget.
    """
    return AgentResult(
        name="agent",
        role="self-determined",
        content=f"{DECLINE_MESSAGE}\n\n(Agent-begrundelse: {reason})",
        success=False,
        error=f"Agent afviste autonomt: {reason}",
    )
