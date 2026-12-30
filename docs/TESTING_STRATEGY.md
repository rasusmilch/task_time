# Chronicle current testing strategy

## Applicability

Only the current schema-5 application is supported. The clean replacement removes
historical task_timer, schema-specific runtime fixtures, candidate transaction adapters,
compatibility/backup/recovery suites and obsolete native qualification collectors.
Prior counts, archives, node authorizations and filesystem skip ledgers are not
current acceptance evidence. Git history retains the removed implementations.

## Current behavior coverage

| Selection | Purpose |
| --- | --- |
| [test_store.py](../tests/test_store.py) | Fresh exact schema/profile, complete verification, ownership, reopen, invalid current evidence and no-overwrite behavior. |
| [test_services.py](../tests/test_services.py) | Real projects, mandatory task membership, nested depth, movement, lifecycle, templates, timer and immutable work corrections. |
| [test_reporting.py](../tests/test_reporting.py) | Independent C–G values, frozen registration/readback, text publication, movement, explicit source/manual/zero confirmation, Delta, mismatches and reminders. |
| [test_transactions.py](../tests/test_transactions.py) | BEGIN IMMEDIATE, receipt identity, atomic rollback, lost acknowledgement, explicit reconciliation and no-retry Delete. |
| [test_evidence.py](../tests/test_evidence.py) | Corruption refusal and independent current receipt reconstruction without mutation implementation calls. |
| [test_worker.py](../tests/test_worker.py) | Actual worker/store ownership, serialized requests, semantic readiness, unresolved isolation and cleanup. |
| [test_ui.py](../tests/test_ui.py) | Actual startup handoff, explicit-project task dialog, modal/focus lifecycle, Main/Mini/Move/Apply/Archived and Timesheet/POL-R behavior on real Tk. |
| [test_startup.py](../tests/test_startup.py) | Cancel/error handling, profile containment, remembered selection versus a valid default, explicit Open and Create in real source processes. |
| [test_timekeeping.py](../tests/test_timekeeping.py), [test_polr_allocation.py](../tests/test_polr_allocation.py) | Useful retained pure integer/time/DST/allocation controls, free of obsolete runtime dependencies. |

[Chicago fixture](../tests/report_example.py) supplies the independent October
19–25, 2026 example. [Weekly tests](../tests/test_weekly.py) exercise amounts,
attribution, visible hierarchy, large catalogs and audit scope.
[Registration tests](../tests/test_report_integrity.py) cover authoritative
checks, uncertainty, corruption, restart and older committed schema-5 bytes.
[Connected weekly tests](../tests/test_weekly_ui.py) exercise actual worker reads,
selection, navigation, actions and file output. On a dedicated X display, setting
CHRONICLE_CAPTURE to a fresh external directory additionally captures native
window pixels with test-only Pillow and saves a copy of the materialized file.
Check both window sizes, duplicate selection, manual and saved review, stale
reads, placeholder events and the exact Chicago export digest.

The [pre-weekly](../tests/fixtures/parent-export.json) and
[first weekly](../tests/fixtures/reviewed-export.json) observations came from
real registrations at `2a5e96e216dab8fe45b706f956afbc2a420d3ab0` and
`6c3dd7f9b0bff55419de5247b69a6f9da4c97a23` respectively. They retain the
relevant typed rows and committed bytes from disposable stores. Load these
unchanged facts with current guards and forbid rendering on recovery. Test
stripped weekly context separately with guards restored before verification.
The [numbered observation](../tests/fixtures/numbered-export.json) from
`aae5dcc824b0183af642d48182cbcd11d9560f76` preserves a selected Debug [3]
without a marker. Exercise damage to new context and result fields separately,
including after Delete. Check every public report use and failed publication.

Inspect both Bench paths, saved Debug after a new duplicate and both archive
columns at 980×740 and 800×620. Match each single-cell batch against a separate
read-only SQLite connection for task, date and absolute quarters.

Run `test_polr_explicit_return` in [test_ui.py](../tests/test_ui.py) on managed
Tk. Exercise Close, the window protocol, Escape and direct close separately
after Manual and registered Source commits. Check the visible UUID, local grab
and single durable batch through Return and History. Cover lost acknowledgement,
follow-up rendering failure and restoration of applied scope and unapplied drafts.

[conftest.py](../tests/conftest.py) builds Requests over actual SQLiteStore and
RuntimeService. It never implements a transaction coordinator or synthetic readiness.
SQL corruption controls operate only on disposable files, restoring guards when the
test intends complete semantic rather than structural refusal.

## Commands and evidence

Use the existing supported interpreter, with source imports from this checkout:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -B -m pytest -q -ra -p no:cacheprovider -o addopts='' tests/ --basetemp /tmp/chronicle-unique-run --junitxml /tmp/chronicle-unique-run.xml
```

Use a fresh basetemp/JUnit for each invocation and retain raw logs, command, environment,
source identity, exits, counts and hashes outside the repository. Report overlapping
selections separately. Preserve preliminary failures and diagnostics. Compilation/import
checks complement behavior tests; they never substitute for execution.

## Connected and platform evidence

GUI claims require executed real Tk tests. Use an isolated managed Xvfb/Openbox display
when available, record DISPLAY/WM/Tcl/Tk/scaling and reap owned processes. A display
skip does not establish GUI success. Source-launch tests use independent processes.
No historical native focus driver or runner is current schema-5 qualification. Linux
SQLite and X11 passes do not establish Windows GUI/NTFS, actual Sleep or employer POL-R
policy acceptance. Native validation requires separately reviewed current evidence.
No system configuration, personal desktop or user database is changed for tests.

### Source-launch isolation

Use a fresh test-owned temporary tree per mode and a dedicated managed session.
The parent and [private child](../tests/_startup_child.py) check the real resolver
against paths derived from the test root before seeding or launching. The child
receives that root and mode separately from its limited environment. Keep the
profile bases, datasets, preference and temporary files disposable. Never use a
personal profile, a dummy DISPLAY or capture settings for these tests.

The remembered case must read and open the saved nondefault UUID and complete
the real writer after verified handoff. Explicit Open and Create must bypass
discovery and leave the unrelated preference intact. Inspect the child event
stream separately from parent preparation and readback. Require the initial
report, ordinary close, stopped worker, zero exit and matching independent
reopen. Retain partial output on deadline or failure. A caught refusal still
fails the case. Only the precise missing-display error from real Tk on an
unconfigured X host permits a source-process display skip.

`test_launcher_storage_routes` and `test_launcher_containment` run headlessly.
They check explicit resolver inputs and guarded refusals before access. Windows,
macOS, XDG and Unix home routing on Linux establish no native behavior on
another OS. No Windows execution or qualification follows from these tests.

### Bounded Windows storage check

The [operator command](../RUNNING.md#optional-windows-storage-check) starts
[PowerShell setup](../qualify.ps1) from the updated feature checkout.
[Preparation](../tools/prepare_storage.py) checks the caller's branch, full
history, origin and cleanliness, requires the reviewed commit as an ancestor
and permits only the launcher, its helper and controls, RUNNING, the testing
strategy and changelog to differ. A product or runner change requires a new
review. All Git transfers use local objects. The caller's branch, index,
working files and Python environment stay in place.

Setup creates a fresh protected directory under the local user profile.
The source copy, venv and work parent are separate children. Creation grants
inheritable access to the account, SYSTEM and local Administrators and leaves
existing permissions alone. Setup uses owned jobs with separate limits of
60 seconds per Git command, 120 for venv and 180 for wheel installation.
Only package setup needs a configured source of packages. A setup failure
cannot offer an archive. The foreground runner owns all test results,
interrupt handling during qualification and archive delivery. Retain setup
diagnostics in the private session alongside the raw test data.

Run `python -B -m pytest tools/test_prepare_storage.py` for the separate
[setup controls](../tools/test_prepare_storage.py). They cover Git transfer,
drift and refusal, the package command, stop conditions and launch wiring.
Portable controls do not establish PowerShell, NTFS, ACL or native job behavior.

The [controller](../scripts/qualify_windows_storage.py) runs from the private
checkout. Its supplied revision 970a25e4437a317c000f8518b240558651c43cfc must have
sole parent 5f315a61a9b9cbd911a7c37c8f931ec24c521956 with parent tree
f0b1902f455380d9db5a9e45594408944b029b47 for Task 4d. Both trees contain the
same 92 regular paths. Exactly six files change contents. They are the
controller, source helper, runner tests, RUNNING.md, this strategy and the
root changelog. The evidence, Windows and inventory helpers remain byte-identical.
The operator must trust the bootstrap, interpreter, packages and local Git before
invocation. The command cannot establish workplace permission, absence of
sync agents or exclusive control against another writer with equivalent rights.

* [Windows admission](../scripts/_storage_windows.py) checks build, architecture,
  elevation, fixed NTFS mappings, path components, known redirects and the
  private owner's access list. It binds cmd/git.exe under the machine's
  registered Git for Windows installation (Program Files/Git if unregistered),
  checks the interpreter image and environment, and holds a named mutex.
  Unsupported ACLs, token or job restrictions, nonstandard installations and
  uncertain identities can refuse the run. The runner never changes an ACL.
* [Local source checks](../scripts/_storage_source.py) require an ordinary full
  clone with a local .git directory, simple configuration, the exact HTTPS
  origin and clean feature/chronicle-rewrite. They verify commit, tree and
  blob bytes and the complete path delta, allowing whole-file LF to CRLF
  checkout conversion. Helper pins in the trusted entry are SHA-256 of LF
  source bytes. Only regular Git blobs enter the short snapshot. The source
  and snapshot are rechecked during finalization when safe.
* The [fixed inventory](../scripts/_storage_cases.py) runs once in groups of
  11 and 6. Isolated children add explicit package and snapshot paths without
  site initialization. They check compilation, import origins and time zones,
  without opening Tk. The observer admits exact collection and records the
  ordered stages to a pre-opened stream. The controller owns the output
  handles and checks completed events, native exit, JUnit, console and the
  Chicago test's own original and exclusive copy.
* Compared with the six manual blocks, the single invocation allows a trusted
  standalone or virtual interpreter and either PowerShell host. It automates
  the gates, stops at the first problem and bounds child lifetime from creation
  with a private kill-on-close job. A failed group prevents the next group.
  The 240 UTF-16 unit path budget includes temporary, journal and staging names.
  The runner never searches for a user dataset.

The initial limits in seconds are 120 through runtime admission, 30 per Git
command, 180 per group, 90 without meaningful child progress, 15 for cleanup,
60 for final checks and delivery, and 600 overall with cleanup and reporting
reserved. A watchdog reports elapsed and idle time independently of the
worker. Blocking kernel, storage, console and process creation calls cannot
always be interrupted synchronously. Late success cannot establish a pass.

The worker classifies failures under the watchdog lock before diagnostics,
termination or recheck. The first established phase and reason survive later
stops and cleanup problems. Equality with a deadline counts as expiry, including
at classification. Diagnostic time preserves the original stop. Host release
or watchdog cleanup expiry freezes timing, counts and eligibility once. The
watchdog uses only synchronized facts. An early matching verified diagnostic
with confirmed cleanup can support exit 4. A late stop after a PASS archive
yields exit 3 and withholds that file unchanged.

The controller reserves `l/outcome.pending` exclusively before child work and
binds its non-inherited descriptor, identity and directory chain. One reporter
writes, flushes, syncs and closes that handle outside the lock. It checks the
bound names and promotes the closed file once without replacement. Windows
uses same-directory rename. Portable Linux tests use an exclusive hard link
and leave the pending alias untouched. Only `l/outcome.json` is authoritative.
The pending name, numbered logs, timing decision and archive are provisional.
Failed recording yields exit 3, OUTCOME and no ZIP. An earlier cause and any
cleanup uncertainty remain visible. No rollback, content reopen or retry is
required. A foreign file never counts as this run's record.

Ctrl+C retains ordinary cancellation semantics through host release and
the timing decision. Staging, sync, close and the final identity and name
checks remain interruptible. Only the reporting main thread then installs
a temporary non-raising SIGINT handler. It consumes late signals without
replay through one promotion attempt and the in-memory completion write.
The successful filesystem operation commits the frozen result, including
nonzero outcomes. Guard setup or promotion failure withholds the ZIP.
The previous disposition is restored before terminal output. A restoration
error interrupts reporting and leaves the installed decision intact.

Disk and console cannot commit atomically. Retain everything privately on
any reporting anomaly, missing or inconsistent status, absent record,
uncertain cleanup or no ZIP. Never rerun automatically. Only the exact ZIP and
matching digest named by agreeing final records can be considered for manual
review and permitted sharing.

An assertion requires an exact passing prefix, a failed call with passing
setup and teardown, matching JUnit identity and both exits 1. The ordered
pytest console must agree on progress, one full case-sensitive FAILED node,
including literal parameters, the stop footer and totals. Details stay private.
A contradiction preserves the independently observed assertion and marks the
group unverified with a separate console issue and exit 3.

The [evidence format](../scripts/_storage_evidence.py) uses schema 1. Fixed
summary fields distinguish the first cause, subsequent evidence problems,
verified groups and unverified scope. All 17 case rows distinguish unfinished
work from work never started. Only validated event fields and the byte-pinned
synthetic report are eligible. The checksum list covers every other member.
The controller checks the exact archive twice and records actual delivery
separately in the private run and terminal. Never share the raw directory,
including the snapshot, logs, databases, paths or JUnit.

| Exit | Meaning |
| --- | --- |
| 0 | Both groups, Chicago bytes, cleanup, recheck, delivery and private commit verified |
| 1 | Admitted behavioral assertion failed with verified diagnostics |
| 2 | Invocation or prerequisite blocked before the selection |
| 3 | Incomplete harness, evidence, cleanup, source or delivery |
| 4 | Deadline or cancellation with verified cleanup and diagnostic delivery |

The [runner controls](../tests/test_windows_storage_runner.py) use disposable
local repositories and real children. Held rechecks after a verified assertion
cover timeout and cancellation. A post-sync close fault, publication barrier,
name collisions and substituted identities exercise final authority. Controls
also cover late host release with controlled clocks, mutations of real assertion
summaries, first and later failures in both groups, and exact helper discovery
with conflicting imports. Isolated Linux children exercise real SIGINT during
supervision, staging and promotion. They check signal delivery, refusal,
nonzero decisions and handler restoration. Separate Cloud probes observe the
real link return and Linux directory notification.
Only the guarded Windows tests execute the Windows helper. Discovery on
Linux is a portable control.
Synthetic fixtures keep the unchanged helpers in the parent. Separately check
the real commit and fetched copy with the published pins in disposable full
clones. Count ordinary selectors separately. Linux process groups do not
exercise native job objects.
Windows Ctrl+C delivery, host admission, ACLs, path and interpreter behavior,
both PowerShell hosts, Git for Windows, nested job containment, shutdown
and NTFS delivery remain unverified until observed there. A future pass covers
only those 17 assertions on that installation. Independent process exclusion, raw Windows
file identity, launcher, focus, dialogs, layout, clock, sleep and power loss
remain outside scope. Stage 4 remains IN PROGRESS. Stage 5 remains NOT STARTED.
