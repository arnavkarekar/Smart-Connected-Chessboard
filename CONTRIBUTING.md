# Working on this repo

Notes for anyone pushing changes here — in particular the electronics and
laser-cutting work in `02 Electronics/` and `03 Fabrication/`.

## Before anything works: you need access

Pushing requires write access to
[arnavkarekar/Smart-Connected-Chessboard](https://github.com/arnavkarekar/Smart-Connected-Chessboard).
Arnav has to add you: **repo → Settings → Collaborators → Add people**. You'll
get an email invitation; accept it. Without this, every `git push` fails with
`403 Permission denied` no matter how your git is set up.

## Starting from the zip

Unzip it anywhere. It is a complete repository — full history, remote already
pointed at GitHub — not just a copy of the files. Check it's wired up:

```bash
cd Smart-Connected-Chessboard
git status          # should say "On branch main", nothing to commit
git remote -v       # should show the GitHub URL
```

If you'd rather start fresh once you have access, this is equivalent and
skips the zip entirely:

```bash
git clone https://github.com/arnavkarekar/Smart-Connected-Chessboard.git
```

## One-time setup

Tell git who you are — this is what shows up next to your commits:

```bash
git config --global user.name  "Your Name"
git config --global user.email "you@example.com"
```

The remote uses HTTPS. The first `git push` asks for a username and password —
**your GitHub password will not work**, GitHub stopped accepting it in 2021.
Use one of these instead:

- **GitHub CLI** (easiest). Install `gh`, then `gh auth login` and
  `gh auth setup-git`. It handles the rest in a browser.
- **Personal access token.** github.com → Settings → Developer settings →
  Personal access tokens → Tokens (classic) → Generate, tick the **repo**
  scope. Paste the token when git asks for the *password*. Run
  `git config --global credential.helper store` first if you don't want to
  paste it every time.

## The loop

```bash
git pull                       # always start here, before you change anything
# ... do your work ...
git add "02 Electronics"       # or whichever paths you touched
git commit -m "Short note about what changed"
git push
```

`git pull` first, every time. It's what keeps you from a merge conflict, and
conflicts in binary files like `.kicad_pcb` or `.stl` can't be auto-merged —
one version wins and the other has to be redone by hand. If two people might
touch the same board file, say so before you start.

Check what you're about to commit if you're unsure:

```bash
git status                     # what changed
git diff --cached --stat       # what's staged, by file
```

## What goes where

| Folder | What belongs in it |
| --- | --- |
| `01 Software/Final Chessboard Software/` | The live firmware, Pi code and dashboard. Its own README explains how to run it. |
| `01 Software/Earlier Work/` | Earlier prototypes. Reference only — read, don't edit. |
| `02 Electronics/` | KiCad projects (`controller`, `sensor_4x4`) and gerbers. |
| `03 Fabrication/` | Laser files for the acrylic plates, and the printable pieces. |
| `04 Media/` | Photos and the short GIFs the README uses. |

## Things that are deliberately not in the repo

- `04 Media/Videos/` — the full-length demo clips, 33 MB. The README uses
  5-second GIFs in `04 Media/Clips/` instead, because GitHub can't play a
  committed video anyway.
- `node_modules/`, `.venv/`, `__pycache__/`, build output — rebuilt from
  `package.json` and `pyproject.toml`, never committed.
- `01 Software/Final Chessboard Software/pi/config.json` — local board
  settings. `config.example.json` is the template.

Don't add a file over 100 MB; GitHub rejects the push outright. Over 50 MB it
warns. The largest file here, `chess-set-1.8x-12x3-hex-magnets.stl`, is 54 MB
and already triggers that warning.

## Two folders that used to be their own repos

`01 Software/Earlier Work/Chessboard Software/` and
`.../chessboard-cloud-dashboard/` each have a `.git.parked/` directory. That is
their original history, set aside so their files could be tracked here. Leave
it alone. Renaming one back to `.git` turns that folder into a standalone repo
again — and breaks it as part of this one.
