# Installing the shared knowledge repository

**This file is for the developer's LLM agent.** The developer asks their
agent to follow it ("set up the shared knowledge repository following
INSTALL.md"); the agent does the work. It works with any agent that can run
shell commands and edit files.

Repository: `bgschf/VIkipedium` on GitHub.

Every step can be run again: if it is already done, check it and move on.
Run the commands from the developer's project unless a step says otherwise.
Commands are shown for a POSIX shell (on Windows, Git Bash runs them as
they are). Chain dependent commands with `&&`, so nothing runs in the wrong
folder when a `cd` fails.

## 1. Explain and ask

Tell the developer, in two sentences, what will happen: a clone of the
knowledge repository outside this project, a small Python environment inside
that clone, and a short block in this project's agent instructions that
points to four skills (search, submit, confirm, review). Nothing is sent to
the repository by the installation. Continue only on an explicit yes.

## 2. Prerequisites

Check each one; when one is missing, say which, how to get it, and stop.
Never install system software without the developer's yes.

- `git --version`
- `gh auth status` (the GitHub CLI, logged in; the installation does not
  need it, but the skills use it to open pull requests, so report it if it is
  missing and continue)
- Python 3.12 or newer: `python --version` (or `python3 --version`)

## 3. Clone

Default location: a folder named `VIkipedium` in the developer's home
directory. Ask before using it; accept any other path, but never one inside
the project folder (the clone must not end up in the project's repository).

- If the folder exists and `git -C <clone> remote get-url origin` points to
  the repository above: `git -C <clone> pull`.
- If the folder exists and is something else: stop and ask for another
  path.
- Otherwise: `git clone https://github.com/bgschf/VIkipedium.git <clone>`.
  Reading needs no login. If it fails, show the developer the error and
  stop; do not change their git or GitHub configuration to work around it.

From here on `<clone>` is the clone's absolute path.

## 4. Environment

With the Python found in step 2 (`python` or `python3`), on Windows:

    cd <clone> && python -m venv .venv && .venv\Scripts\python -m pip install -e . && .venv\Scripts\python -m kb validate

elsewhere:

    cd <clone> && python -m venv .venv && .venv/bin/python -m pip install -e . && .venv/bin/python -m kb validate

The last command must print `OK`. From here on, `<python>` is that
environment's Python (`<clone>\.venv\Scripts\python` or
`<clone>/.venv/bin/python`). If the environment already exists,
re-running `pip install -e .` is enough.

## 5. Project instructions

1. Find the file this project uses for agent instructions: `AGENTS.md`,
   `CLAUDE.md`, or the one your own tool reads. If there are several, or
   none, ask the developer which one (or whether to create `AGENTS.md`).
2. Take the block from `<clone>/adoption/AGENTS-snippet.md`: everything
   from `<!-- VIkipedium:start -->` to `<!-- VIkipedium:end -->`,
   without the four spaces of indentation, with every `<clone>` replaced by
   the real path.
3. If the file already has those markers, replace what is between them
   (markers included); otherwise append the block at the end.
4. Show the developer the change and wait for an explicit yes before
   writing it. Do not commit it; that is the developer's decision.

## 6. Optional native skills

Some agents load skills from a folder of `SKILL.md` files. If yours does,
offer to make the four folders `<clone>/skills/search`, `submit`, `confirm`
and `review` available there: a link (symbolic link or directory junction)
keeps them current after each `git pull`; a copy has to be refreshed by
running this guide again. Skipping this step loses nothing: the block from
step 5 points to the files by path.

## 7. Check and report

1. Read the block back from the project file and check the paths exist.
2. `cd <clone> && <python> -m kb find` lists the Findings.
3. Tell the developer what was done and where: the clone, the environment,
   the file that got the block, and any skill links. Mention that the
   search skill now runs on its own when the topic comes up, and that
   submitting or confirming always asks them first.

## Update

`git -C <clone> pull`, then `cd <clone> && <python> -m pip install -e .`. If `adoption/AGENTS-snippet.md` changed, repeat step 5.

## Uninstall

Remove the block between the markers (markers included) from the project
file, remove any skill links or copies made in step 6, and delete
`<clone>`. Ask before deleting anything that holds uncommitted work
(`git -C <clone> status`).
