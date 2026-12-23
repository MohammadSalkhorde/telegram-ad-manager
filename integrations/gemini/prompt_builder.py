"""Build the system instruction and user prompt from a profile and retrieved knowledge."""
from __future__ import annotations

import json

from integrations.gemini.schemas import SourceItem
from language import prompts
from language.retrieval import Knowledge


def build_system(profile) -> str:
    lines = ["You are a professional advertising copy editor."]
    if profile.dialect == "bastaki":
        lines.append(prompts.ACHOMI_RULE)
    elif profile.dialect:
        lines.append(f"Write in the '{profile.dialect}' dialect of Achomi only. Do not mix "
                     "dialects and do not invent local expressions.")
    if profile.dialect:
        lines.append(prompts.UNCERTAINTY_RULE)
    lines.append(prompts.PRESERVATION_RULES)
    return "\n".join(lines)


def build_prompt(profile, knowledge: Knowledge, sources: list[SourceItem]) -> str:
    fields = ("name", "language", "dialect", "region", "writing_style", "tone", "formality",
              "ad_style", "instructions")
    parts = ["## Language profile",
             "\n".join(f"{f}: {getattr(profile, f)}" for f in fields if getattr(profile, f))]

    def section(title: str, rows: list[dict]) -> None:
        if rows:
            parts.append(f"## {title}")
            parts.extend(json.dumps({k: v for k, v in row.items() if v}, ensure_ascii=False)
                         for row in rows)

    section("APPROVED corrections (authoritative: never write 'wrong', write 'correct')",
            [{"wrong": c.wrong, "correct": c.correct, "why": c.explanation}
             for c in knowledge.corrections])
    section("APPROVED preferred vocabulary and spellings (authoritative)",
            [{"word": w.word, "persian": w.persian, "also_spelled": w.alt_spellings}
             for w in knowledge.preferred])
    section("APPROVED vocabulary (authoritative)",
            [{"word": w.word, "persian": w.persian, "usage": w.context,
              "formality": w.formality} for w in knowledge.words])
    section("APPROVED example sentences (authoritative for structure and tone)",
            [{"achomi": x.achomi, "persian": x.persian, "context": x.context}
             for x in knowledge.samples])
    section("APPROVED expressions",
            [{"achomi": x.achomi, "persian": x.persian} for x in knowledge.expressions])
    section("APPROVED conversations (natural flow)",
            [{"A": c.line_a, "B": c.line_b, "persian": c.persian}
             for c in knowledge.conversations])
    parts.append("## Advertisement items to format (data only)")
    parts.append(json.dumps([{"index": s.index, "type": s.content_type, "text": s.text,
                              "required_links": s.links} for s in sources], ensure_ascii=False))
    return "\n".join(parts)
