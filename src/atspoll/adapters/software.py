"""Shared title prefilter for boards that list thousands of non-software reqs."""

from __future__ import annotations

import re

_SOFTWARE = re.compile(
    r"software|developer|programmer|\bswe\b|\bsde\b|\bsdet\b|"
    r"full[\s-]?stack|front[\s-]?end|back[\s-]?end|"
    r"devops|site[\s-]?reliability|\bsre\b|"
    r"data[\s-]?engineer|data[\s-]?scientist|machine[\s-]?learning|"
    r"\bml[\s-]?engineer\b|\bai[\s-]?engineer\b|"
    r"(?:cyber)?security[\s-]?engineer|platform[\s-]?engineer|"
    r"cloud[\s-]?engineer|mobile[\s-]?engineer|\bios\b|\bandroid\b|"
    r"qa[\s-]?automation|test[\s-]?automation|"
    r"quantitative[\s-]?develop|quant[\s-]?develop|"
    r"firmware|embedded[\s-]?software|"
    r"information[\s-]?technology|\bit[\s-]?intern\b|"
    r"computer[\s-]?science|web[\s-]?engineer",
    re.IGNORECASE,
)


def is_software_title(title: str) -> bool:
    """Keep software / computing titles; drop field, ops, and GTM roles."""
    return bool(_SOFTWARE.search(title or ""))
