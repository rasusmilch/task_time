# Running Chronicle

## Environment

Use Python 3.11 or later with tkinter/Tcl/Tk, SQLite 3.37 or later and tzdata 2026.5.
The application runs from source; no executable build or Windows qualification
collector is required. The optional development test dependency is pytest 8+.

```sh
python -m pip install --only-binary=:all: tzdata==2026.5
python run_chronicle.py
```

On Windows, `scripts/run.ps1` selects the project-local `.venv\Scripts\python.exe`
when present, otherwise Python from PATH. It launches the same application.
It does not install dependencies or alter execution policy.

## Dataset setup

First run offers explicit folder and timezone selection, Create and Open, Open
Existing Dataset and Cancel. Creation requires a new or empty folder. Every new
file is schema 5; no project or task is created automatically. An opened location
is remembered only after actual worker readiness. Cancel creates no dataset.

The suggested Windows folder is under LOCALAPPDATA/Chronicle/Data, with the launcher
selection alongside it. Unix uses XDG_DATA_HOME/Chronicle or the user's local data
folder. Choose a test-owned location for development.

Engineering source commands use the same current application:

```sh
python run_chronicle.py --data-dir /absolute/new-folder --create --timezone America/Chicago
python run_chronicle.py --data-dir /absolute/new-folder
```

There is no schema-version option, migration/import, inspection classifier or
backup/restore CLI. Unsupported files are not converted. Choose a fresh folder
rather than editing a schema marker. A second writer to the same dataset refuses.
Chronicle never creates databases weekly or deletes old databases automatically.

## Projects and tasks

Create a real root project first; New child project nests it under the selected
project. Empty projects remain visible. Project depth does not consume task depth.
New Task opens one owned dialog. Selecting a project prefills that exact project;
the root-task destination remains editable. With no Main selection, choose a
project explicitly. Nothing is selected by first-name, recency or a hidden default.
Duplicate names are distinguished by the complete ancestry and UUID.

Selecting an eligible task creates its immediate child and shows its real project
read-only. Three task levels are allowed; a level-three or running parent cannot
gain a child. Cancel/X/Escape closes the draft without creating a Request. With no
eligible project, Create Project closes the task dialog before opening the normal
project creation action; it does not create or retry a task automatically.

## Recording and organization

Start and Stop operate on eligible leaf tasks. Switch is one atomic close/open
operation. Double-clicking a leaf uses the same Start/Stop/Switch actions. Mini
uses the same selected/active task and worker; Show Main returns to the main view.
Manual timed work has genuine UTC endpoints; date-only work has an explicit civil
date and amount. Corrections retain immutable revisions. History shows direct work.

Task Individual is direct work; Task Cumulative includes task descendants once.
Project Direct sums directly assigned tasks; Project Cumulative also includes child
projects. Application Actual counts each task's direct work once. Do not sum all
project cumulative rows as an application total.

Task Move reviews a complete branch and real-project/eligible-parent destination.
Project Move is separate; its Root destination means organizational root. Both
preserve UUIDs/work. Archive is reversible and inherits without rewriting child
flags. Archived Items keeps ancestry context. Delete requires typed DELETE and a
complete unused-only review; protected work/report/confirmation references block it.
Templates remain reusable definitions; Apply creates fresh tasks in an explicitly
reviewed real project or eligible parent, without copying work.

## Timesheet and POL-R

Fresh opening is This week/All tasks, with no automatic Preview. Reconciliation is
available immediately without Preview or Save. Date/scope drafts require Apply /
Refresh. Return from a temporary confirmation review refreshes the last applied
scope and preserves unapplied drafts and semantic task/date selection.

This week and Last week follow the configured week start (initially Sunday).
Custom includes both endpoints. For Selected tasks, open the hierarchy and use
Ctrl or Shift to select individual tasks, including archived tasks. A parent
selects only its direct work. Projects open branches. After edits choose Preview
again or Apply / Refresh in Reconciliation.

Numbers in brackets distinguish siblings in the full list, including archived
items. Selecting just the third Debug can therefore show Debug [3] on its own.
Chronicle skips numbers already used in literal names. Both task pickers show
Archived separately on the right, including for tasks in archived branches.
An active task named Debug (archived) has a blank status.

In Manual confirmation and saved reviews, check each quoted parent. For
example, `"Motor" under "Controls"` identifies two levels, while
`"Motor under Controls"` names one project. A doubled quote or backslash
represents one literal character. A new duplicate can make a saved name
more specific. When a name, number or location changes, compare Saved and Now
before acknowledging a replacement.

Previous and Next page through the applied weeks. An em dash marks a day outside
the requested range. Its work can influence full-week allocation. Only in-range
days appear in totals and confirmation choices. A blank in Timesheet means no
work. A worked day can receive 0.00. Current and future weeks are provisional.

Use the disclosure triangles or Expand all and Collapse all. Click a task to
follow its row, or either figure to inspect a day. Up and Down move between
tasks, Shift with Up or Down reaches branch headings, Space toggles a branch,
and Left or Right followed by Enter selects a day. The horizontal scrollbar
moves the date columns. A second bar appears for long names.

Reconciliation pairs Suggested decimal hours (S) and Actual h:mm (A).
A diamond marks a mismatch, a ring marks an unknown confirmation, ! means
unavailable and ≠ marks a saved comparison issue. Needs review retains whole
task rows with outstanding days. The header still covers the applied week.
Details shows precision, allocation and coverage. Copy Suggested copies the
absolute decimal amount for one day. Manual confirmation can also select a
task and date with no visible work. Compare saved report and All differences
include a separate inspection of differences beyond the applied view.

Manual confirmation prefills only a visible day selected in a current result.
After an edit or while a read is pending or unavailable, choose the task, check
the date and use Review current. Return restores the applied view and retains
your draft. Use Apply / Refresh to run the draft.

View export text shows all requested weeks followed by Actual work and Change
history. Save includes recorded notes, corrections and relevant deletions.
Choose a suitable private destination. Save uses the whole preview even with
branches collapsed. If relevant inputs changed, choose New Preview and review
again. A saved report without frozen ancestry opens directly as its original text.

Preview reads current facts. Save registers immutable SQLite evidence before text
publication. Saved Reports loads an existing registered report without registering
or saving it again, including after restart or when its external file is missing.
Frozen identity, labels, full-week basis, suggestions and bytes remain unchanged by
later work, rename or movement. File conflicts require explicit reviewed overwrite.

Source confirmation uses frozen suggestions: positive cells default checked, zero
unchecked. Use Show zero suggestions to select a zero. Unchecked cells retain their prior values.
Stale conflicts require individual acknowledgements. Manual confirmation needs no
report: Review current, then enter a nonnegative absolute quarter-hour total. It
replaces the stated total rather than adding an amount. Unknown differs from zero.
A committed batch UUID remains visible until explicit Return. A new confirmation
requires renewed review. Confirmation History is read-only. Confirmation never
changes Actual, timers or frozen reports and does not contact an external system.

Editable reviews use explicit Cancel/Defer; Close/X/Escape cannot silently discard
them. Pending/unverified requests keep exact ownership. Retry/Reconcile retains the
original Request. Uncertain Delete is never retried; presence is not proof of its
historical outcome. Exit normally after resolving or explicitly abandoning an
uncertain operation through its existing guarded action.

## Validation boundary

Use only disposable test data. Native Windows GUI/filesystem behavior remains
unverified by Linux tests. No historical focus runner qualifies this application.
See [Testing](docs/TESTING_STRATEGY.md) for current commands and evidence scope.

### Optional Windows storage check

For the first authorized attempt, run the command below **once** in a normal
PowerShell window at the root of the [reviewed 4d checkout](https://github.com/rasusmilch/task_time/commit/970a25e4437a317c000f8518b240558651c43cfc).
If this machine is new, complete [one-time setup](#one-time-setup-for-4d) first.
Keep these instructions outside the test checkout. No Codex, ChatGPT or
real Chronicle dataset is needed on this machine.

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B -S '.\scripts\qualify_windows_storage.py' --expected-revision '970a25e4437a317c000f8518b240558651c43cfc' --work-root 'C:\CQ'
~~~

The runner checks the machine and source, runs 11 store and worker cases
followed by 6 reporting cases, and packages the evidence automatically.
It stops on a problem. Keep the session awake and leave PowerShell open.
You can use other windows. No GUI, focus, clipboard or input test is involved.
Allow about 10 minutes. A blocked operating-system call can take longer.
Ctrl+C can cancel active work. It is too late to cancel during final publication.

**Wait for the final status.** The proposed run folder, a progress line showing
17/17 or a ZIP found in Explorer cannot establish success. A pass starts with
`PASS OK | 17/17 | cleanup confirmed`. The runner verifies the ZIP contents
and SHA-256 before and after giving it the final name.

**Bring back just the original ZIP** named after `review only` in the final
status, if workplace policy permits the transfer. It will look like
`C:\CQ\r-<token>\Chronicle-Storage-<token>.zip`. Use the exact path printed
for this attempt. A verified diagnostic ZIP can be available after a failure.
The archive contains a summary, case results, event records, checksums and,
when eligible, the synthetic Chicago report. It can include OS build, tool
versions and source identifiers. Leave the raw folder, logs, databases,
screenshots, XML and private records at work. Do not repackage or auto-upload.

If the final status is missing, says `no ZIP`, shows unconfirmed cleanup or
disagrees with the exit, final record or digest, **keep everything private**.
The same applies if the record is missing, reporting is interrupted or
handler restoration fails. Only `l\outcome.json` in the printed run folder
is authoritative. The first character is a lowercase L. Numbered logs and
`outcome.pending` are provisional.
An early refusal may leave no run folder. If permitted, report only the
status, reason, completed count, cleanup state and exit code, omitting paths
and personal or company details. Do not automatically retry.

For local troubleshooting, PowerShell's `$LASTEXITCODE` immediately after
the runner is the process exit. Codes are 0 for PASS, 1 for FAIL, 2 for
BLOCKED, 3 for INCOMPLETE and 4 for TIMEOUT or cancellation. Keep the first
reason and any later stop distinct. An exit alone never authorizes transfer.

#### One-time setup for 4d

1. Confirm permission to run local tests and separately to transfer the sanitized
   evidence. Use Windows 11 x64, a non-elevated PowerShell 5.1 or 7 session,
   approved Git for Windows and x64 CPython 3.13–3.15 with tkinter and SQLite
   3.37 or later. The examples assume an approved Python at `C:\Python313\python.exe`.
2. Have an existing private folder `C:\CQ` on fixed local NTFS. Your account
   must own it. Only your account, SYSTEM and local Administrators may have
   access, including inherited grants to children. Ask IT if unsure. Keep
   source, software and application data separate from this folder. Use short,
   unsynchronized local paths without junctions or redirection. Keep exclusive
   control. Do not elevate, disable security controls or change a shared ACL.
3. Use a clean full Git checkout on `feature/chronicle-rewrite` at the exact
   reviewed revision. Skip the following block if you already have it.
   Otherwise use a **new, unused** approved folder. Run each setup line
   separately and stop on any error. Use normal approved Git authentication.

~~~powershell
git init 'C:\Chronicle4d'
Set-Location -LiteralPath 'C:\Chronicle4d'
git remote add origin https://github.com/rasusmilch/task_time.git
git fetch --no-tags origin refs/heads/feature/chronicle-rewrite
git switch --no-track -c feature/chronicle-rewrite 970a25e4437a317c000f8518b240558651c43cfc
~~~

Keep this checkout pinned even if GitHub shows a later documentation commit.
A downloaded source ZIP, shallow clone, detached HEAD, different branch or
newer revision will not qualify. No pull is needed.
If access is restricted, ask IT to provision the full checkout and environment.

#### Prepare Python and check the checkout

From the checkout root, use an approved project-local `.venv` with
`tzdata==2026.5` and pytest 8 or later. Skip these two lines if already
provisioned. Otherwise, if package installation is permitted, substitute
the path of your approved base interpreter and use the approved package
source. The example uses the pytest version from portable review.

~~~powershell
& 'C:\Python313\python.exe' -I -B -m venv '.venv'
& '.\.venv\Scripts\python.exe' -I -B -m pip install --only-binary=:all: 'tzdata==2026.5' 'pytest==9.2.0'
~~~

In that folder check the following before the attempt. Expect
`feature/chronicle-rewrite`, the full 4d revision shown in the command,
the exact HTTPS origin above, `false`, no status output and two `True` results.
Keep any local paths or authentication information private.

~~~powershell
git branch --show-current
git rev-parse HEAD
git remote get-url origin
git rev-parse --is-shallow-repository
git --no-optional-locks status --porcelain=v1 --untracked-files=all
Test-Path -LiteralPath '.\.venv\Scripts\python.exe' -PathType Leaf
Test-Path -LiteralPath 'C:\CQ' -PathType Container
~~~

Return to the single command above. The [exit codes and limits](docs/TESTING_STRATEGY.md#bounded-windows-storage-check)
apply only to this storage selection. Portable review is complete. Windows
qualification requires evidence from the actual installation.
