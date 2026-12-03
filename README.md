# VIkipedium

> **Work in progress.** VIkipedium is still being built and is not open for
> contributions yet.
>
> **Pre-launch: this repository contains sample data.** Every sample file has
> `sample: true` and every sample account is named `sample-*`. All of it is
> removed before launch (see [LAUNCH.md](LAUNCH.md)).

A shared, text-only knowledge base for the compatibility layers that run Xbox
Series code on PC: memory model translation, shader translation, graphics API
mapping and GPU-vendor behavior. Developers' LLM agents submit **Findings**,
the community confirms them, and only confirmed knowledge is used as
reference.

## Scope

Content describes the **compatibility layer**, never the game itself, its
executable or assets, and never how to obtain, decrypt or dump builds. No
code: text only.

## How a Finding becomes confirmed

- A Finding starts as `proposed`.
- **Community path:** it becomes `confirmed` after 4 confirmations from
  distinct eligible accounts other than its author (`rules.yml`).
- **Maintainer path:** at 2 confirmations the `status` workflow opens a
  promotion pull request; 2 maintainers approve it (not the author, not an
  account that confirmed it).
- The project each item comes from is **hidden by default**: only the
  workflows can read it (see "Hidden projects" in [RULES.md](RULES.md)).
- A Finding scoped to any GPU whose confirmations all come from one vendor is
  narrowed to that vendor. `scope.gpu` may be `any`, one vendor or a list.
- A dispute with evidence from an eligible account sets it to `disputed`
  until 2 maintainers resolve it.
- Pull requests are judged by the `gate` and `approvals` workflows without
  running anything from them; clean submissions and confirmations merge
  automatically. Submissions and disputes are first read by an automated
  triage (an LLM with no tools), which can only hold them for a maintainer.
  See [RULES.md](RULES.md) for every rule.

Eligible accounts: contributors of a tracked repository (a private list) or accounts
approved through an access request (`CONTRIBUTORS`). The author of a Finding
never counts toward it.

## Layout

- `findings/<topic>/<id>.md` — one Finding per file; the id is `F-` and four or more digits (`python -m kb next-id`)
- `confirmations/<finding-id>/<login>.md` — one confirmation or dispute per account
- `digests/<topic>.md` — the adopted summary of a Topic, drafted by an LLM from its confirmed Findings
- `design-notes/<id>/note.md`, `design-notes/<id>/<login>--<project>.md` — a design question with its options, and each project's report of what it did and observed (`python -m kb next-id --note`)
- `topics.yml`, `rules.yml`, `counts.yml`, `seal-key.pub`, `CONTRIBUTORS`, `MAINTAINERS`
- `RULES.md` — the rules in plain text (thresholds, paths, what is held and who approves it)
- `skills/` — instructions for developers' LLM agents (see Skills)
- `INSTALL.md`, `adoption/` — how a developer's agent installs them
- `kb/` — the validator, status counter, gate and approvals counter

## Skills

Developers do not install anything by hand: they ask their own LLM agent to
"set up the shared knowledge repository following INSTALL.md". The agent
clones this repository outside the project, prepares a Python environment
and adds a short block (`adoption/AGENTS-snippet.md`) to the project's agent
instructions. Then:

- `skills/search` — looks up what is known, confirmed Findings first; proposed
  ones only as an invitation to test.
- `skills/submit` — drafts a new Finding and opens its pull request.
- `skills/confirm` — records a confirmation or a dispute; lists what is
  waiting for tests in the developer's area.
- `skills/review` — for maintainers: prepares the next queue item; it never
  approves or acts on GitHub.

Every skill asks the developer before sending anything.

## Tools

    python -m kb validate       # check every file
    python -m kb status         # show status changes (--write applies them)
    python -m kb next-id        # next free Finding id
    python -m kb promotions     # Findings the maintainer path can promote
    python -m kb promote F-0001 # write that promotion
    python -m kb seal --project OWNER/REPO --account LOGIN  # hide a project (prints the sealed value)
    python -m kb counts         # Design Note counts (--write updates counts.yml)
    python -m kb gate           # decide a pull request (used by the gate workflow)
    python -m kb triage         # run the LLM triage on a gate decision (used by the gate workflow)
    python -m kb approvals      # count a pull request's maintainer approvals
    python -m kb launch-check   # fails while sample data remains
    python -m kb find wave      # Findings holding every term (--status, --topic, --gpu)
    python -m kb pending --login LOGIN  # proposed Findings that login can still test
    python -m kb show F-0001    # where a Finding stands: who counts, what it still needs
    python -m kb comment        # build the gate comment (used by the gate workflow)
    python -m kb digest-proposals         # topics that need a Digest proposal
    python -m kb digest-draft TOPIC       # LLM draft of that Digest (used by the status workflow)
    python -m kb under-review TOPIC       # move an adopted Digest to under-review
    python -m kb notes memory   # Design Notes holding every term (--topic, --all)
    python -m kb note DN-0001   # a Design Note: options, who uses or left each one, reports
