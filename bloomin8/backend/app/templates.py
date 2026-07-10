"""`{{PLACEHOLDER}}` substitution shared by every widget renderer, plus one
guard rail (ported from the desktop `widgets/template.rs`): if any
`{{ALL_CAPS}}`-shaped token survives substitution, that's a bug — fail loudly
rather than ship half-templated HTML to the device.

The leftover check only flags tokens shaped like our placeholder syntax
(`{{`, one or more `A-Z`/`_`, `}}`) so prose/CSS comments that merely mention
`{{ ... }}` don't false-positive.
"""
from __future__ import annotations

import re
from pathlib import Path

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")


def load_template(name: str) -> str:
    return (_TEMPLATE_DIR / name).read_text()


def render(template: str, values: dict[str, str]) -> str:
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    leftover = _PLACEHOLDER_RE.search(out)
    if leftover:
        raise ValueError(
            f"template still has unresolved placeholder after substitution: "
            f"{leftover.group(0)}"
        )
    return out
