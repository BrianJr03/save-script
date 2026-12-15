# SaveScript project instructions

Global rules in `~/.claude/CLAUDE.md` apply.

## Board

- ThorSM (`BrianJr03/thor-script-manager`, cloned at `../ThorSM`) manages this script as a built-in profile (`SaveScriptProfile`). Renaming a shipped file, the runtime dir, the pid/lock path, the log name, the boot-line marker or a command changes ThorSM too: update its profile in the same batch.

## Shell rules

- POSIX sh only. It must run under Android's mksh with toybox and under dash in CI. Quote everything, including `|` inside `${x%%...}` patterns (mksh reads an unquoted `|` differently).
- No busybox and no GNU-only flags (`find -printf`, `stat` GNU-only formats beyond `-c`). Detect tools at startup and fall back.
- Every launcher is a `# comment` line plus exactly ONE `sh "$(find ...)" <args>` line: the firmware's Run script as Root runs a file line by line.
- Every absolute path goes through `SB_ROOT` (empty on the device), including `/proc`. Android tools are stubbed with PATH shims in `tests/harness.py`.
- `/data/boot_start.sh` is shared with AynRamScript: add or remove only our one marked line, never rewrite other lines, and our line must never contain `dropcache_body`.
- Never delete backups (`DEST`), not even on uninstall.
- New shipped files go in `SAVESCRIPT/`, in CI's zip check and in `tests/test_package.py`.

## Releases

- Tag `v<VERSION>` where VERSION is the line in `SAVESCRIPT/savescript_ctl.sh`; CI checks they match, builds `SaveScript.zip` and publishes it with its sha256.
- Run the harness under mksh and dash before every PR.

## Release

- Ships from: `main`, directly.
- Cut: tag push `v<VERSION>`; CI checks it matches `SAVESCRIPT/savescript_ctl.sh`, builds `SaveScript.zip` and publishes it with its sha256.
- Version: the `VERSION` line in `SAVESCRIPT/savescript_ctl.sh`.
- Build check: `python -m pytest -v` under mksh and dash.
- Hotfix: not set up (ship a patch version).
- Install: no app (shell scripts installed through ThorSM).

## Release notes

- No release-notes file. The release is the tagged GitHub release (`SaveScript.zip` plus its sha256); write its notes in the release body, following the `release-notes` skill.
- Version: the `VERSION` line in `SAVESCRIPT/savescript_ctl.sh`; the tag `v<VERSION>` must match (CI checks).

## Squad

- Board: **#6** "ThorSM" (owner `BrianJr03`), https://github.com/users/BrianJr03/projects/6, shared with ThorSM.
- Base branch: `main`, with PRs.
- Build + test: `python -m pytest -v` (the harness), under both mksh and dash before every PR.
- Verification: device runs touch `/data` and the shared `/data/boot_start.sh`; ask before running anything on the Thor.
