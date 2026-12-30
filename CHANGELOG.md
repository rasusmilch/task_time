# Changelog

## Unreleased

- Run the Windows storage check with `.\qualify.ps1` from the updated feature
  branch. Private setup now selects the reviewed source and creates the test
  environment automatically. The existing runner still verifies and names
  the only ZIP eligible for permitted review. Windows execution remains pending.

- Publish the ready-to-copy PowerShell command for the first Windows storage
  check. The setup instructions pin a dedicated checkout to the reviewed 4d
  revision. The existing runner builds and verifies the sanitized ZIP.

- Keep the storage runner's committed result when Ctrl+C arrives during
  final publication. Active work can still be cancelled. Failed publication
  still withholds the ZIP. The 4d portable repair passed
  independent review. Native Windows behavior remains unverified.

- Preserve the first storage failure through later stops and report cleanup
  separately. Commit the private outcome only after closing its reserved
  stage. Withhold delivery on recording errors, even after 17 passes.

- Settle the storage runner result after host release and withhold earlier
  archives on late stops. Require exact pytest failure summaries and resolve
  the Windows controls from the reviewed checkout. Independent review and
  native Windows execution remain outstanding.

- Add an optional one-command Windows storage check for the current 17 store,
  worker and frozen-report cases. Validate a private source snapshot, observe
  both pytest groups and verify a sanitized review archive. Portable controls
  cover the runner. Independent review and native qualification remain open.

- Keep the committed POL-R batch ID visible in Manual and saved report
  reviews until explicit Return. Close, the window X and Escape leave the
  receipt open, even if the follow-up display fails.

- Isolate source-launch tests in disposable profiles. Verify that remembered
  startup chooses the saved dataset over a valid default and that explicit
  Open and Create leave the launcher preference untouched.

- Distinguish POL-R choices with quoted parent names and separate archive
  indicators. Show the saved path when new duplicates appear. Check the
  frozen display and work context against a separate digest on every new
  registration. Existing reports retain their original bytes.

- Keep project and task labels stable across weekly selection, text export
  and confirmation. Show changed names and locations in saved reviews.
  Reject damaged weekly evidence before file recovery. Prevent stale manual
  prefill and clear canvas actions until a weekly page is ready.

- Align Timesheet and Reconciliation in weekly task grids. Add individual task
  selection, review filtering, daily comparisons and exact text inspection.
  Include local sessions, notes and scoped change history in one frozen UTF-8
  export. Bind the hierarchy and immutable work references to the protected
  registration request. Keep schema 5, allocation and explicit confirmation
  unchanged. Implementation awaits independent review.

- Replace the multi-generation development tree with one schema-5 Chronicle
  application. Consolidate the accepted SQL, domain algorithms and independent
  semantic checks into current modules; remove task_timer, historical schema paths,
  test bridges/adapters, compatibility/backup/private-recovery machinery and obsolete
  qualification scripts. Integrate the existing worker/store/startup and nested Tk
  views directly, with explicit real-project New Task, inherited child ownership and
  no Unassigned destinations. Preserve recording, accounting, templates, immutable
  Timesheet/Save and absolute POL-R workflows, validated by current production-component
  and managed-Tk tests. No migration, automatic data deletion, Windows qualification,
  release or pilot authorization is implied.
