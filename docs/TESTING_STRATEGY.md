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
