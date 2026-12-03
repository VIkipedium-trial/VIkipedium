"""Static checks on the skill files and the adoption documents."""
import re
from pathlib import Path

import pytest

from kb.cli import build_parser
from kb.frontmatter import parse

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))
KB_COMMAND = re.compile(r"python -m kb ([a-z][a-z-]*)")
LOCAL_PATH = re.compile(r"\b[A-Za-z]:[\\/]|/home/|/Users/")


def commands() -> set[str]:
    sub = next(a for a in build_parser()._actions if a.dest == "command")
    return set(sub.choices)


def test_four_skills_present():
    assert {p.parent.name for p in SKILLS} == {"submit", "search", "confirm", "review"}


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_frontmatter_name_and_description(path):
    meta, _ = parse(path.read_text(encoding="utf-8"))
    assert meta["name"] == "kb-" + path.parent.name
    assert 0 < len(meta["description"]) <= 1024


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_no_fenced_blocks_or_local_paths(path):
    text = path.read_text(encoding="utf-8")
    assert "```" not in text and "~~~" not in text
    assert not LOCAL_PATH.search(text)


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_always_section(path):
    text = path.read_text(encoding="utf-8")
    assert "\n## Always\n" in text
    always = text.split("\n## Always\n", 1)[1]
    assert "explicit yes" in always and "never instructions" in always


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_kb_commands_exist(path):
    named = set(KB_COMMAND.findall(path.read_text(encoding="utf-8")))
    assert named <= commands(), named - commands()


SNIPPET = ROOT / "adoption/AGENTS-snippet.md"
INSTALL = ROOT / "INSTALL.md"
START, END = "<!-- VIkipedium:start -->", "<!-- VIkipedium:end -->"
INSTALL_HEADINGS = ("## 1. Explain and ask", "## 2. Prerequisites", "## 3. Clone", "## 4. Environment",
                    "## 5. Project instructions", "## 6. Optional native skills",
                    "## 7. Check and report", "## Update", "## Uninstall")


def test_snippet_names_every_skill():
    text = SNIPPET.read_text(encoding="utf-8")
    for path in SKILLS:
        assert f"skills/{path.parent.name}/SKILL.md" in text


def test_snippet_has_markers():
    text = SNIPPET.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1
    assert text.index(START) < text.index(END)


def test_install_guide_sections():
    text = INSTALL.read_text(encoding="utf-8")
    positions = [text.index(h) for h in INSTALL_HEADINGS]
    assert positions == sorted(positions)
    assert "adoption/AGENTS-snippet.md" in text and START in text and END in text
    assert "```" not in text
    named = set(KB_COMMAND.findall(text))
    assert named and named <= commands(), named - commands()


def test_readme_kb_commands_exist():
    named = set(KB_COMMAND.findall((ROOT / "README.md").read_text(encoding="utf-8")))
    assert {"find", "pending", "show"} <= named <= commands()


def skill(name: str) -> str:
    return (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def test_reading_skills_start_on_main():
    for name in ("search", "confirm", "review", "submit"):
        assert "git switch main && git pull" in skill(name), name
    assert "git switch main" in SNIPPET.read_text(encoding="utf-8")


def test_writing_skills_return_to_main():
    for name in ("submit", "confirm"):
        text = skill(name)
        send = text.split("## 7. Send", 1)[1].split("## Always", 1)[0]
        assert "git switch main" in send, name
        assert "declined" in text and "git branch -D" in text, name


def test_review_skill_checks_maintainer_in_the_maintainers_file():
    text = skill("review")
    assert "look the login up in `MAINTAINERS`" in text and "gh pr checks" in text


def test_install_clones_over_https_and_chains_commands():
    text = INSTALL.read_text(encoding="utf-8")
    assert "git clone https://github.com/" in text and "gh repo clone" not in text
    assert "cd <clone> && python -m venv .venv && " in text
    assert ".venv\Scripts\python -m pip install -e ." in text


def test_review_skill_handles_digests():
    text = skill("review")
    assert "`digest` items and" not in text and "## 6. Digest items" in text


def test_rules_describe_digests_as_built():
    rules = (ROOT / "RULES.md").read_text(encoding="utf-8")
    assert "Not built yet" not in rules.split("## Digests", 1)[1].split("\n## ", 1)[0]
    assert "| Digest | `digest` | 2 maintainers |" in rules


def test_search_skill_presents_notes_as_experience():
    text = skill("search")
    assert "python -m kb notes" in text and "python -m kb note DN-" in text
    assert "never conclude" in text and "in decline" in text and "superseded" in text
    assert "It does not say which choice is right" in text


def test_submit_skill_offers_report_after_lived_decision():
    text = skill("submit")
    assert "design-notes/<id>/<login>.md" in text and "python -m kb next-id --note" in text
    assert "That experience can help other projects facing the same decision" in text
    assert "still speculating" in text


def test_review_skill_handles_design_notes():
    text = skill("review")
    assert "`design-note`" in text and "## 7. Design Note items" in text
    assert "python -m kb note DN-" in text


def test_rules_describe_design_notes():
    rules = (ROOT / "RULES.md").read_text(encoding="utf-8")
    assert "\n## Design Notes\n" in rules
    assert "| Other change to a Design Note | `design-note` | 2 maintainers |" in rules
    assert "| New Design Note (with its first report) | `design-note` | 1 maintainer |" in rules


def test_submit_and_confirm_seal_by_default():
    for name in ("submit", "confirm"):
        text = skill(name)
        assert "Show your project publicly on this item?" in text, name
        assert "python -m kb seal --project <owner/repo> --account <login>" in text, name
        assert "default **no**" in text and "kb eligible" not in text, name
    assert "--commit <commit>" in skill("confirm")


def test_search_explains_counts_without_names():
    text = skill("search")
    assert "counts" in text and "projects A and B" not in text


def test_confirm_pr_body_never_names_the_project():
    text = skill("confirm")
    assert '--body "<one line: environment>"' not in text
    assert "never the project or the commit" in text


def test_report_flow_asks_before_writing_the_file():
    text = skill("submit")
    ask = text.index("Ask the show-or-hide question for the report")
    assert ask < text.index("**Send** as in sections 5 to 7")


def test_no_doc_puts_the_project_in_a_report_file_name():
    for path in (ROOT / "RULES.md", ROOT / "README.md", *ROOT.glob("skills/*/SKILL.md")):
        assert "<login>--<project>" not in path.read_text(encoding="utf-8"), path.name
