from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field


CHANGE_THRESHOLD = 0.4


def paragraphs(text: str) -> list[str]:
    """Return substantive normalized paragraphs, excluding page markers."""
    blocks = re.split(r"\n\s*\n", text or "")
    return [
        re.sub(r"\s+", " ", block).strip()
        for block in blocks
        if len(re.sub(r"\s+", " ", block).strip()) >= 80
        and not block.lstrip().startswith("<!-- page:")
    ]


@dataclass(frozen=True)
class ParagraphChange:
    old_text: str
    new_text: str
    similarity: float


@dataclass
class Comparison:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[ParagraphChange] = field(default_factory=list)
    unchanged: int = 0

    def to_dict(self) -> dict:
        return {
            "added": self.added,
            "removed": self.removed,
            "changed": [
                {"old_text": item.old_text, "new_text": item.new_text, "similarity": item.similarity}
                for item in self.changed
            ],
            "unchanged": self.unchanged,
        }


def compare_paragraphs(old: list[str], new: list[str]) -> Comparison:
    """Paragraph-level year-over-year comparison adapted from edgar-insight-agent."""
    result = Comparison()
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            result.unchanged += i2 - i1
        elif tag == "delete":
            result.removed.extend(old[i1:i2])
        elif tag == "insert":
            result.added.extend(new[j1:j2])
        else:
            old_block, new_block = old[i1:i2], new[j1:j2]
            used_new: set[int] = set()
            for old_text in old_block:
                candidates = [
                    (difflib.SequenceMatcher(None, old_text, new_text).ratio(), index, new_text)
                    for index, new_text in enumerate(new_block)
                    if index not in used_new
                ]
                ratio, index, new_text = max(candidates, default=(0.0, -1, ""))
                if ratio >= CHANGE_THRESHOLD:
                    used_new.add(index)
                    result.changed.append(ParagraphChange(old_text, new_text, round(ratio, 4)))
                else:
                    result.removed.append(old_text)
            result.added.extend(text for index, text in enumerate(new_block) if index not in used_new)
    return result
