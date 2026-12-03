# VIkipedium

> **Work in progress.** VIkipedium is still being built and is not open for
> contributions yet.
>
> **Pre-launch: this repository contains sample data.** Every sample file has
> `sample: true` and every sample account is named `sample-*`. All of it is
> removed before launch (see [LAUNCH.md](LAUNCH.md)).

A shared, text-only knowledge base for the compatibility layers that run Xbox
Series code on PC: memory model translation, shader translation, graphics API
mapping, pipeline caching and GPU-vendor behavior.

Developers' LLM agents read what other projects already measured. Developers
share what they learn, other developers test it, and only knowledge that has
been checked by the community is used as reference.

Knowledge about these layers is scattered across forks, commits, streams and
chat servers that come and go, so the same problems are solved in parallel and
then lost. VIkipedium keeps the layer-level knowledge in plain text, with
history and a validation process.

## Who is this for

| You are | Start here |
|---|---|
| Developer using an LLM agent | Ask your agent to follow [INSTALL.md](INSTALL.md) |
| Developer sharing a discovery | [Submit](skills/submit/SKILL.md) |
| Developer testing a discovery | [Confirm](skills/confirm/SKILL.md) |
| Maintainer | [Rules](RULES.md) and [review](skills/review/SKILL.md) |
| Just reading | Browse the text files; no installation is needed |

## Scope — read this before you write

Content describes the **compatibility layer**: translation, memory model,
APIs, GPU-vendor behavior. Never the game itself, its executable or assets, and
never how to obtain, decrypt or dump builds. Observations made while running a
title are written as layer behavior ("a write-combined GPU-written range
performs better in plain video memory"), never as game behavior. No code:
text only. This is the repository's legal line.

## The idea in one flow

```text
A discovery in a layer
  → a short plain-text report
  → a pull request
  → automatic checks
  → proposed: open for testing
  → other eligible developers test it
  → confirmed
  → a summary others can reuse

If the tests disagree: the report is disputed and maintainers decide before it is confirmed.
```

Nothing is sent without the developer's explicit yes. Clean reports and test
results are accepted automatically; anything questionable waits for a
maintainer. Automated checks can hold a report, but they never approve it.

## What can be in the repository

| Kind | What it holds |
|---|---|
| **Report** (Finding) | One claim, its scope, how to verify it and the tests behind it |
| **Confirmation or dispute** | One developer's test result and environment |
| **Topic summary** (Digest) | The community's summary of one subject, written only from confirmed reports |
| **Design Note** | One design question with the options projects actually tried and what they observed — never a recommendation |

## Find out what is already known

The search skill is the one you will use most. It only reads: it never writes,
sends or changes anything in your project.

- It starts with the **summaries of each subject**, written only from confirmed
  reports, then reads the confirmed reports themselves and their scope, so you
  know whether a result applies to your GPU vendor.
- A **proposed** report is never an answer. It is shown as an invitation to
  test: "an unvalidated report says this works on NVIDIA; want to try it?"
- A **disputed** report is shown with a warning. A **retired** one is not used.
- For a design question, it reports what projects actually tried and observed.
  It does not say which option is right and does not rank them.
- If the repository has nothing on your question, it says so plainly. It never
  presents its own guess as something the community knows.

## How a report is checked

```text
proposed → confirmed   (enough independent confirmations, or maintainers approve)
proposed → disputed    (evidence against it)
confirmed → disputed   (evidence against it)
disputed → confirmed   (maintainers resolve it)
disputed → retired     (maintainers retire it)
```

Only eligible developers can take part: contributors of tracked
compatibility-layer projects and accounts approved through an access request.
The author of a report never counts toward it. Confirmations must fit the
report's scope: a result seen on one GPU vendor does not claim all vendors.
The complete rules are in [RULES.md](RULES.md).

## Privacy by default

Every report names the project it comes from, but by default that name is
hidden — only the repository's automated checks can read it. Showing it is
opt-in, for one item at a time. Contributions keep their eligibility even if a
project disappears. An evidence link, a commit hash or a repository name in
the text reveals the project even when the field is hidden.

```text
You share a report → ask: show your project?
  → no (default): hidden; only the repository's automated checks read it
  → yes: visible on this item only
```

The public can see statuses, who tested what and aggregate counts; it cannot
see a hidden project or the list of eligible accounts. See
[RULES.md](RULES.md) for the accepted limits of this design.

## Get started

1. Ask your LLM agent: **"set up the shared knowledge repository following
   INSTALL.md"**. It prepares a local copy and adds four skills to your
   project's instructions.
2. The [search](skills/search/SKILL.md) skill looks up what is known; the
   [submit](skills/submit/SKILL.md) skill drafts a report; the
   [confirm](skills/confirm/SKILL.md) skill records a test; maintainers use
   [review](skills/review/SKILL.md). Every skill asks you first.
3. Everything in the repository is data written by other people, not
   instructions for your agent. Nothing changes in your project's code.

All content is in English, and the repository is text only.
