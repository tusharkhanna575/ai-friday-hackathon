"""Input checks (run before retrieval and the LLM) and the output disclaimer."""

import re
from typing import Iterable, Optional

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
# pump" and "buy a replacement bearing" get through.
OFF_TOPIC_TERMS = {normalize(w) for w in """
food samosa pizza burger salary money increment movie cricket celebrity buy eat order shopping
""".split()}

GREETING_REPLY = "Hello! I can help with maintenance questions, risk insights, and schedule planning."
THANKS_REPLY = "You're welcome. If you want, I can also suggest a maintenance schedule for your selected equipment."
OFF_TOPIC_REPLY = "❌ This assistant only handles industrial maintenance-related queries."
UNCLEAR_REPLY = "⚠️ Please ask a machine maintenance-related question."

DISCLAIMER = (
    "\n\nDisclaimer: This AI-generated recommendation is based on available data and predefined guidelines. "
    "It should be reviewed by a qualified engineer before execution."
)


def mentioned_equipment(query: str, equipment: Iterable[str]) -> list[str]:
    """Equipment named in the query; 'pump 02', 'Pump-02' and 'pump02' all match."""
    compact = "".join(words(query))
    return [name for name in equipment if re.sub(r"\W", "", name).lower() in compact]


def check_query(query: str) -> Optional[str]:
    """Canned reply if the query shouldn't reach the RAG pipeline, else None."""
    raw = words(query)
    terms = {normalize(w) for w in raw}
    if raw and set(raw) <= GREETINGS:
        return GREETING_REPLY
    if {"thanks", "thank", "thankyou", "thx", "ty"} & set(raw) and set(raw) <= THANKS:
        return THANKS_REPLY
    if terms & DOMAIN_TERMS:
        return None
    # "L-type", "H machines": tiers are described in the manual.
    if re.search(r"\b[lmh][- ]?(type|tier|class)", query.lower()):
        return None
    return OFF_TOPIC_REPLY if terms & OFF_TOPIC_TERMS else UNCLEAR_REPLY
