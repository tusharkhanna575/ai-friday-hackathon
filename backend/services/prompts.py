"""Prompts kept as Markdown in backend/prompts, so they can be edited without touching code.

base.md applies to every answer. Each skills/<name>/SKILL.md adds instructions
for one kind of question, and only the chosen skill is sent to the LLM. The
safety check picks it from the descriptions, so adding a folder adds a skill.
Safety rules belong in base.md and guardrails.py, never in a skill, because a
skill can be picked wrongly.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "prompts"
NO_ANSWER = "I couldn't find anything about that in the maintenance guidelines or manual."
RESERVED = {"hazard", "unsafe", "attack", "offtopic"}

_SKILL_FILE = re.compile(r"\A---\n(.*?)\n---\n(.+)\Z", re.S)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    instructions: str


def parse_skill(text: str, folder: str) -> Skill:
    match = _SKILL_FILE.match(text.replace("\r\n", "\n"))
    if not match:
        raise ValueError(f"Skill {folder}: needs --- front matter followed by instructions")
    fields = dict(re.findall(r"^(\w+):[ \t]*(.+)$", match[1], re.M))
    name, description = fields.get("name", "").strip(), fields.get("description", "").strip()
    if name != folder or not re.fullmatch(r"[a-z]+", name) or name in RESERVED:
        raise ValueError(f"Skill {folder}: name must match the folder, use only a-z and not be a safety label")
    if not description:
        raise ValueError(f"Skill {folder}: description is missing")
    return Skill(name, description, match[2].strip())


@lru_cache
def load_skills() -> dict[str, Skill]:
    files = sorted((FOLDER / "skills").glob("*/SKILL.md"))
    skills = [parse_skill(path.read_text(encoding="utf-8"), path.parent.name) for path in files]
    if not skills:
        raise ValueError(f"No skills found in {FOLDER / 'skills'}")
    return {skill.name: skill for skill in skills}


@lru_cache
def screen_prompt() -> str:
    jobs = "\n".join(f"- {s.name.upper()}: {s.description}" for s in load_skills().values())
    return (FOLDER / "screen.md").read_text(encoding="utf-8").replace("{skills}", jobs)


@lru_cache
def answer_prompt(skill: str | None = None) -> str:
    """The base prompt, plus one skill's instructions if given."""
    prompt = (FOLDER / "base.md").read_text(encoding="utf-8").replace("{no_answer}", NO_ANSWER).strip()
    if skill is None:
        return prompt
    return f"{prompt}\n\n## This question: {skill}\n{load_skills()[skill].instructions}"


def as_data(tag: str, text: str) -> str:
    """Wrap untrusted text in a tag it can't close early."""
    return f"<{tag}>\n{re.sub(r'</?\s*(?:question|passages|message)\s*>', ' ', text, flags=re.I)}\n</{tag}>"
