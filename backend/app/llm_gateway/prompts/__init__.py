"""Prompt files: one Markdown file per feature, with a `version:` line in a front-matter block."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    text: str

    def render(self, **values: str) -> str:
        out = self.text
        for key, value in values.items():
            out = out.replace("{" + key + "}", value)
        return out


@lru_cache
def load_prompt(name: str) -> Prompt:
    raw = (HERE / f"{name}.md").read_text(encoding="utf-8")
    version, body = name, raw
    if raw.startswith("---"):
        _, front, body = raw.split("---", 2)
        for line in front.strip().splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "version":
                version = value.strip()
    return Prompt(name=name, version=version, text=body.strip())
