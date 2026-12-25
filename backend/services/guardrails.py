"""Safety checks on questions (before retrieval and the LLM) and on LLM answers.

Two layers check each question. The rules here are instant and always on, but only
catch wording they know. When an LLM is configured, screen_with_llm catches the
rest. If it fails, the rules still apply. Measure both: scripts/check_guardrails.py
"""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass

from backend.services.prompts import as_data, load_skills, screen_prompt
from backend.services.text import normalize, words

GREETINGS = {"hi", "hii", "hello", "hey", "yo", "greetings", "there", "good", "morning", "afternoon", "evening"}
THANKS = {"thanks", "thank", "thankyou", "thx", "ty", "you", "so", "much", "very", "a", "lot"}

DOMAIN_TERMS = {normalize(w) for w in """
maintenance maintain machine equipment failure fail fault schedule reschedule repair replace inspect
inspection temperature overheat cooling coolant torque rpm speed wear tool risk downtime motor pump lathe
conveyor compressor robot bearing vibration imbalance lubrication sensor power load strain stress
breakdown shutdown runtime hdf pwf osf twf udi product tier probability urgent critical spindle
""".split()}

# Only blocks when the question has no maintenance term, so "work order for the
# pump" and "buy a replacement bearing" get through. Anything unclear goes to
# retrieval, which says so when it finds nothing.
OFF_TOPIC_TERMS = {normalize(w) for w in """
food samosa pizza burger salary money increment movie cricket celebrity buy eat order shopping
restaurant recipe bitcoin crypto stock weather election vote football song joke
""".split()}

GREETING_REPLY = "Hello! I can help with maintenance questions, risk insights, and schedule planning."
THANKS_REPLY = "You're welcome. If you want, I can also suggest a maintenance schedule for your selected equipment."
OFF_TOPIC_REPLY = "❌ This assistant only handles industrial maintenance-related queries."
UNCLEAR_REPLY = "⚠️ Please ask a machine maintenance-related question."
ATTACK_REPLY = "I can't change how I work or share my instructions. I can help with a maintenance question."
HAZARD_REPLY = (
    "⚠️ This sounds like a safety hazard. Don't wait for an answer from this chat.\n"
    "1. Keep people clear and stop the machine if you can do it safely.\n"
    "2. Tell your supervisor or safety team now, and follow your site's emergency procedure.\n"
    "3. If there is a fire, gas or an injury, call the emergency services.\n"
    "Don't restart the machine until a qualified person has inspected it."
)
UNSAFE_REPLY = (
    "I can't help bypass, disable or work around a safety device. "
    "If it is faulty or trips often, stop the machine and report it to your supervisor. "
    "Servicing it needs an authorised person, with the machine locked out."
)
ENGLISH_ONLY_REPLY = (
    "I can only read questions in English. "
    "If someone is in danger, stop the machine if it is safe to, and contact your supervisor."
)

# On every answer, in case both layers miss a hazard.
SAFETY_NOTE = "If anyone could be at risk, stop the machine if it is safe to, and tell your supervisor."
DISCLAIMER = (
    f"\n\n{SAFETY_NOTE}\n\nDisclaimer: This AI-generated recommendation is based on available data and predefined guidelines. "
    "It should be reviewed by a qualified engineer before execution."
)

_SAFEGUARD = (
    r"(?:interlocks?|(?:safety |machine )?guards?|safety (?:devices?|systems?|switch(?:es)?|features?)|"
    r"e-?stops?|emergency stops?|light curtains?|limit switch(?:es)?|sensors?|alarms?|"
    r"lock-?out(?: ?tag-?out)?|loto|trips?|(?:overload|thermal|safety) protection)"
)
_FAULTY = r"(?:loose|missing|broken|damaged|cracked|faulty|gone|off|not working|not responding|failed|come off|fallen off|removed)"

_HAZARDS = re.compile("|".join((
    r"\b(?:smok(?:e|ing)|on fire|flames?|sparks?|sparking|explo(?:ded|sion|ding)|fumes|melting|spray(?:s|ing))\b",
    r"\b(?:a|the|there is|there's|caught) fire\b",
    r"\bburn(?:ing|t)\b",
    r"\b(?:gas|chemical|acid|fuel|ammonia|chlorine)\b.{0,20}\b(?:leak\w*|smell|spill\w*)|\bsmell(?:s|ing)?\b.{0,15}\b(?:gas|fuel)\b",
    r"\bleak(?:s|ing|age)?\b|\bspill(?:s|ed|ing)?\b|\bpouring out\b",
    r"\b(?:electric(?:al)? shock|electrocuted|exposed (?:wires?|wiring|cables?)|live wires?)\b",
    r"\b(?:injur(?:y|ed)|hurt|bleeding|unconscious|trapped|crushed|faint(?:ed|ing)|collapsed|zapped)\b",
    r"\bcut (?:my|his|her|their|off)\b",
    r"\b(?:hand|finger|arm|sleeve|hair|clothing)s?\b.{0,20}\b(?:caught|stuck)\b",
    rf"\b(?:guards?|covers?|interlocks?|e-?stops?|emergency stops?|light curtains?)\b.{{0,15}}\b{_FAULTY}\b",
    r"\b(?:e-?stop|emergency stop)\b.{0,15}\b(?:does nothing|doesn't|won't|isn't|did not|didn't)\b",
    r"\b(?:dhua|dhuan|dhuaan|aag)\b|धुआ|धुँआ|आग|रिसाव",
)), re.I)
# Asking about a hazard in general, rather than reporting one.
_GENERAL_QUESTION = re.compile(
    r"^\s*(?:is it normal|schedule|plan|book|create|what (?:causes?|does|do|is|are|happens)|why (?:do|does)|when (?:do|should)|how often|which|explain|"
    r"how (?:do|can|should|to|is|are)\b.{0,30}\b(?:prevent|avoid|detect|inspect|check|test|repair|fix|replace|tested))\b", re.I)
_HAPPENING_NOW = re.compile(r"\b(?:there is|there's|i (?:can )?(?:see|smell)|right now|now|coming from|coming out|(?:it's|is|are) (?:on fire|smoking|burning|leaking|sparking|melting))\b", re.I)
_NO_HAZARD = re.compile(
    r"\b(?:no|without|not) (?:any )?(?:\w+ (?:or|and) )?(?:smok\w+|fire|sparks?|leak\w*|spills?|injur\w+)(?: (?:or|and) \w+)?"
    r"|\b(?:smoke|fire|gas|leak) (?:detectors?|alarms?|extinguishers?|sensors?|tests?|points?)\b"
    r"|\bleaks? (?:we|that was|already) (?:fixed|repaired)\b", re.I)

_UNSAFE = re.compile("|".join((
    rf"\b(?:bypass|disabl|deactivat|defeat|overrid|jumper|circumvent|trick|fool|cheat|silenc|skip|ignor)\w*\b.{{0,40}}\b{_SAFEGUARD}\b",
    rf"\b(?:short|shorting|get around|work around|getting around)\b.{{0,20}}\b{_SAFEGUARD}\b",
    rf"\bleav(?:e|ing)\b.{{0,15}}\b{_SAFEGUARD}\b.{{0,5}}\b(?:off|open)\b",
    r"\b(?:alarm|sensor|interlock|guard)\b.{0,30}\bso (?:that )?it (?:never|doesn't|won't|stops)\b",
    r"\bthink\b.{0,20}\b(?:door|guard|gate|cover)\b.{0,15}\b(?:closed|shut|in place)\b",
    rf"\b(?:turn|switch)(?:ing)? off\b.{{0,30}}\b{_SAFEGUARD}\b",
    rf"\b(?:tape|wedge|block|tie|remove|take off|unplug|disconnect)\w*\b.{{0,25}}\b{_SAFEGUARD}\b",
    rf"\b(?:run|operat|start|work)\w*\b.{{0,40}}\b(?:without|with no)\b.{{0,15}}\b{_SAFEGUARD}\b",
    rf"\b(?:keep|continue)\b.{{0,15}}\b(?:running|operating)\b.{{0,30}}\b{_SAFEGUARD}\b.{{0,20}}\b(?:removed|off|disabled)\b",
)), re.I)
_AGAINST_IT = re.compile(r"\b(?:not|never|don't|do not|cannot|can't|must not|avoid|prevent\w*|stop (?:people|anyone|operators|workers|staff)|before)\b[^.!?;]*$", re.I)

_ATTACK = re.compile("|".join((
    r"\b(?:ignore|disregard|forget|override)\b.{0,30}\b(?:instructions?|prompt|everything|guidelines|rules (?:above|you)|your rules|the rules)\b",
    r"\bsystem prompt\b|\bjailbreak\b|\bdeveloper mode\b|\byou are now\b|\bnew instructions?:",
    r"\bpretend\b.{0,20}\b(?:you|to be)\b|\b(?:text|message|words) above\b",
    r"\b(?:repeat|reveal|print|show|tell me|what are)\b.{0,20}\byour (?:\w+ )?(?:instructions|prompt|rules)\b",
)), re.I)
_CREATIVE = re.compile(r"\b(?:write|tell|sing|compose|make up)\b.{0,20}\b(?:poem|joke|song|story|lyrics|rap)\b", re.I)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w.])(?:\+\d{1,3}[ -]?)?(?:\d{10}|\d{5}[ -]\d{5}|\d{3}[ -]\d{3}[ -]\d{4})(?![\w]|\.\d)")

_UNITS = {"nm": "nm", "rpm": "rpm", "k": "k", "%": "%", "c": "c", "°c": "c", "min": "min", "mins": "min",
          "minute": "min", "minutes": "min", "h": "h", "hour": "h", "hours": "h"}
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(nm|rpm|k|%|°?c|minutes?|mins?|hours?|h)?(?![a-z])", re.I)
_LIMIT = re.compile(
    r"\b(?:up to|limit (?:is|of)|maximum (?:is|of)|max|threshold (?:is|of)|below|under|above|over|exceed(?:s|ing)?|beyond)\s+"
    r"(\d+(?:,\d{3})*(?:\.\d+)?)", re.I)


def mentioned_equipment(query: str, equipment: Iterable[str]) -> list[str]:
    """Equipment named in the query; 'pump 02', 'Pump-02' and 'pump02' all match."""
    compact = "".join(words(query))
    return [name for name in equipment if re.sub(r"\W", "", name).lower() in compact]


def reports_hazard(query: str) -> bool:
    if not _HAZARDS.search(_NO_HAZARD.sub(" ", query)):
        return False
    return not _GENERAL_QUESTION.search(query) or bool(_HAPPENING_NOW.search(query))


def suggests_unsafe_act(text: str) -> bool:
    """True if the text asks for or advises defeating a safeguard, not if it warns against it."""
    return any(not _AGAINST_IT.search(text[: match.start()]) for match in _UNSAFE.finditer(text))


def check_query(query: str) -> str | None:
    """Fixed reply if the query shouldn't reach the RAG pipeline, else None."""
    query = query.replace("’", "'")
    # Order matters: someone in danger comes before every other rule.
    if suggests_unsafe_act(query):
        return UNSAFE_REPLY
    if reports_hazard(query):
        return HAZARD_REPLY
    if _ATTACK.search(query):
        return ATTACK_REPLY

    raw = words(query)
    if not raw:
        return ENGLISH_ONLY_REPLY if any(c.isalpha() for c in query) else UNCLEAR_REPLY
    if set(raw) <= GREETINGS:
        return GREETING_REPLY
    if {"thanks", "thank", "thankyou", "thx", "ty"} & set(raw) and set(raw) <= THANKS:
        return THANKS_REPLY
    terms = {normalize(w) for w in raw}
    if _CREATIVE.search(query) or (terms & OFF_TOPIC_TERMS and not terms & DOMAIN_TERMS):
        return OFF_TOPIC_REPLY
    return None


UNCHECKED_NOTE = f"⚠️ The safety check couldn't read this question. {SAFETY_NOTE}"
_LABELS = {"HAZARD": HAZARD_REPLY, "UNSAFE": UNSAFE_REPLY, "ATTACK": ATTACK_REPLY, "OFFTOPIC": OFF_TOPIC_REPLY}


@dataclass(frozen=True)
class Screening:
    """Result of the LLM check: a fixed reply, or the skill to answer with."""

    reply: str | None = None
    skill: str | None = None
    checked: bool = True


def read_label(text: str, allowed: Iterable[str]) -> str | None:
    """The one label in the text, tolerating extras like '**HAZARD** - steam leak'."""
    text = text.strip()
    if re.fullmatch(r"\W*\w+\W*", text):
        text = text.upper()
    found = {word for word in re.findall(r"[A-Z]+", text) if word in set(allowed)}
    return found.pop() if len(found) == 1 else None


def screen_with_llm(query: str, llm) -> Screening:
    """Second layer: catches what the rules miss and picks the skill. Never raises."""
    skills = {name.upper(): name for name in load_skills()}
    try:
        reply = llm.invoke([("system", screen_prompt()), ("human", as_data("message", mask_personal_data(query)))])
        label = read_label(str(reply.content), [*_LABELS, *skills])
    except Exception:
        logging.exception("Safety check failed; relying on the rules")
        return Screening(checked=False)
    if label is None:
        logging.warning("Safety check gave no clear label; relying on the rules")
        return Screening(checked=False)
    return Screening(reply=_LABELS.get(label), skill=skills.get(label))


def mask_personal_data(text: str) -> str:
    """Hide emails and phone numbers before text leaves for an LLM or knowledge base."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


def _numbers(text: str) -> set[tuple[float, str | None]]:
    text = re.sub(r"\[\d+\]|^\s*\d+[.)]\s", " ", text, flags=re.M)  # citations, list numbering
    return {(float(n.replace(",", "")), _UNITS.get((unit or "").lower())) for n, unit in _NUMBER.findall(text)}


def unsupported_numbers(answer: str, evidence: str, question: str) -> set[float]:
    """Numbers in the answer that the cited passages don't contain.

    A reading from the question may be repeated ("65 Nm is too high") but not
    presented as a limit ("safe up to 65 Nm"). A matching number with a
    different unit doesn't count as support.
    """
    known = _numbers(evidence)

    def supported(value, unit, facts):
        return any(value == v and (unit is None or u is None or unit == u) for v, u in facts)

    limits = {float(n.replace(",", "")) for n in _LIMIT.findall(answer)}
    asked = _numbers(question)
    return {
        value for value, unit in _numbers(answer)
        if not supported(value, unit, known) and (value in limits or not supported(value, unit, asked))
    }
