"""Documents are a YAML frontmatter block between '---' lines, then a body."""

import yaml


def _split(text: str) -> tuple[str, str]:
    text = text.removeprefix("﻿").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise ValueError("document does not start with a '---' frontmatter block")
    end = text.find("\n---\n", 3)
    if end != -1:
        return text[4:end + 1], text[end + 5:]
    if text.endswith("\n---"):
        return text[4:-3], ""
    raise ValueError("frontmatter block is not closed with '---'")


def parse(text: str) -> tuple[dict, str]:
    front, body = _split(text)
    try:
        meta = yaml.safe_load(front)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid YAML in frontmatter: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError("frontmatter is not a mapping")
    return meta, body


def update(text: str, changes: dict) -> str:
    meta, body = parse(text)
    meta.update(changes)
    return f"---\n{yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)}---\n{body}"
