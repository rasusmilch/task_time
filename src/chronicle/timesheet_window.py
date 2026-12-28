"""Owned frozen Timesheet Preview, Save and recovery; all I/O belongs to the worker."""
import calendar
from datetime import date
from dataclasses import replace
from copy import deepcopy
from uuid import uuid4
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter import font as tkfont
from .history_window import widget_live
from .records import Outcome
from .timekeeping import from_us, parse_date, to_us, load_zone
from .timesheet import validate, resolve_period
from .weekly import hierarchy, labels, standalone_names, signed
from .weekly_grid import WeeklyGrid
from .report_text import adjustment, exact, escaped
from .polr_allocation import actual_hundredths, decimal_text, quarter_text

class TimesheetWindow:

    def __init__(self, owner):
        self.owner = owner
        self.dataset_id = owner.dataset_id
        self.window = None
        self.disposed = self.presented = self._constructed = False
        self._disposal_primary = None
        self.candidate = None
        self.current = False
        self.preview_token = self.choices_token = None
        self.attempt = None
        self._selected_ids = ()
        self.picker = None
        self.observation = None
        self.mode = 'preview'
        self.polr_tokens = {}
        self.polr_ready = False
        self.polr_proposal = self.polr_context = None
        self.polr_selected = set()
        self.polr_acks = {}
        self.polr_stale = False
        self.return_context = None
        self._polr_completed = False
        self._review_batch_id = None
        self._read_contexts = {}
        self._dialog_busy = False
        self.saved_token = None
        self.saved_kind = None
        self.saved_identity = None
        self.saved_ready = False
        self.load_state = 'Not previewed'
        try:
            self.window = tk.Toplevel(owner.root)
            self.window.withdraw()
            self.window.transient(owner.root)
            self.window.title('Timesheet / POL-R')
            self.window.geometry('980x740')
            self.window.minsize(800, 620)
            self.window.columnconfigure(0, weight=1)
            self.window.rowconfigure(1, weight=1)
            self._build()
            self.window.protocol('WM_DELETE_WINDOW', self.close)
            self.window.bind('<Escape>', self._escape)
            self.window.bind('<Map>', self._mapped, add='+')
            self.window.bind('<Destroy>', self._destroyed, add='+')
            self._constructed = True
        except BaseException as primary:
            try:
                self.close(primary=primary)
            except Exception as secondary:
                primary.add_note(f'Timesheet construction cleanup failed: {secondary!r}')
            raise

    def _task_picker(self, panel, row, callback):
        holder = ttk.LabelFrame(panel, text='Select individual tasks with Ctrl or Shift · projects are headings')
        holder.grid(row=row, column=0, sticky='ew')
        holder.columnconfigure(0, weight=1)
        tree = ttk.Treeview(holder, show='tree', height=3, selectmode='extended')
        tree.grid(row=0, column=0, sticky='ew')
        tree.tag_configure('project', foreground='#315a71', font='TkHeadingFont')
        for orient, y, x, command in (('vertical', 0, 1, tree.yview), ('horizontal', 1, 0, tree.xview)):
            scroll = ttk.Scrollbar(holder, orient=orient, command=command)
            scroll.grid(row=y, column=x, sticky='ns' if y == 0 else 'ew')
            tree.configure(**{'yscrollcommand' if y == 0 else 'xscrollcommand': scroll.set})

        def select(event):
            projects = [k for k in tree.selection() if k.startswith('project:')]
            if projects:
                tree.selection_remove(*projects)
            callback()

        def navigate(event):
            key = tree.identify_row(event.y)
            if key.startswith('project:'):
                tree.item(key, open=not tree.item(key, 'open'))
                tree.focus(key)
                return 'break'

        tree.bind('<Button-1>', navigate)
        tree.bind('<<TreeviewSelect>>', select)
        holder.grid_remove()
        return tree

    def _build(self):
        self.navigation = ttk.Frame(self.window)
        self.navigation.grid(row=0, column=0, sticky='ew', padx=8, pady=5)
        self.content_host = ttk.Frame(self.window)
        self.content_host.grid(row=1, column=0, sticky='nsew', padx=8)
        self.content_host.columnconfigure(0, weight=1)
        self.content_host.rowconfigure(0, weight=1)
        self.timesheet_panel = ttk.Frame(self.content_host)
        self.timesheet_panel.columnconfigure(0, weight=1)
        self.timesheet_panel.rowconfigure(3, weight=1)
        self.timesheet_panel.grid(row=0, column=0, sticky='nsew')
        bar = ttk.Frame(self.timesheet_panel)
        bar.grid(row=0, column=0, sticky='ew', padx=8, pady=6)
        self.period = tk.StringVar(bar, 'This week')
        self.period_control = ttk.Combobox(bar, textvariable=self.period, values=('This week', 'Last week', 'Custom'), state='readonly', width=13)
        self.period_control.grid(row=0, column=0)
        self.start, self.end = (tk.StringVar(bar, ''), tk.StringVar(bar, ''))
        self.scope = tk.StringVar(bar, 'All tasks')
        self.scope_control = ttk.Combobox(bar, textvariable=self.scope, values=('All tasks', 'Selected tasks'), state='readonly', width=15)
        self.scope_control.grid(row=0, column=1, padx=4)
        self.preview_button = ttk.Button(bar, text='Preview', command=self.refresh_preview)
        self.preview_button.grid(row=0, column=2)
        self.text_button = ttk.Button(bar, text='View export text', command=self.toggle_text)
        self.text_button.grid(row=0, column=3, padx=4)
        self.dates = ttk.Frame(bar)
        self.dates.grid(row=1, column=0, columnspan=6, sticky='w', pady=2)
        self.date_controls = self._dates(self.dates, self.start, self.end)
        self.calendar_area = ttk.Frame(bar)
        self.calendar_area.grid(row=2, column=0, columnspan=7, sticky='w')
        self.tasks = self._task_picker(self.timesheet_panel, 1, self.selection_changed)
        self.task_names = {}
        self.task_locations = {}
        self.context = ttk.Label(self.timesheet_panel, text='Preview shows a suggestion. Saving and confirming are separate actions.', wraplength=740)
        self.context.grid(row=2, column=0, sticky='ew', padx=8, pady=4)
        self.sheet_grid = WeeklyGrid(self.timesheet_panel, paired=False, changed=lambda: None)
        self.sheet_grid.grid(row=3, column=0, sticky='nsew')
        report = ttk.Frame(self.timesheet_panel)
        report.grid(row=3, column=0, sticky='nsew', padx=8)
        report.columnconfigure(0, weight=1)
        report.rowconfigure(0, weight=1)
        self.report = tk.Text(report, wrap='none', state='disabled', height=12)
        self.report.grid(row=0, column=0, sticky='nsew')
        for orient, row, column, command in (('vertical', 0, 1, self.report.yview), ('horizontal', 1, 0, self.report.xview)):
            scroll = ttk.Scrollbar(report, orient=orient, command=command)
            scroll.grid(row=row, column=column, sticky='ns' if orient == 'vertical' else 'ew')
            self.report.configure(**{'yscrollcommand' if orient == 'vertical' else 'xscrollcommand': scroll.set})
        report.grid_remove()
        self.status = ttk.Label(self.timesheet_panel, text='', wraplength=740)
        self.status.grid(row=4, column=0, sticky='ew', padx=8, pady=1)
        self.save_bar = ttk.Frame(self.timesheet_panel)
        self.save_bar.grid(row=5, column=0, sticky='w', padx=8, pady=5)
        self.notice = ttk.Label(self.save_bar, wraplength=740, text='Save includes work notes and change history, including relevant deletions.')
        self.notice.grid(row=0, column=0, columnspan=7, sticky='w')
        self.save_button = ttk.Button(self.save_bar, text='Save Timesheet', command=self.save)
        self.retry_save_button = ttk.Button(self.save_bar, text='Retry Save', command=self.retry_save)
        self.copy_button = ttk.Button(self.save_bar, text='Save Copy As', command=self.save_copy_as)
        self.check_button = ttk.Button(self.save_bar, text='Check File Status', command=self.check_file_status)
        self.overwrite_button = ttk.Button(self.save_bar, text='Overwrite', command=self.overwrite)
        self.saved_button = ttk.Button(self.navigation, text='Saved Reports', command=self.saved_reports)
        self.new_button = ttk.Button(self.save_bar, text='New Preview', command=self.new_preview)
        for col, button in enumerate((self.save_button, self.retry_save_button, self.copy_button, self.check_button, self.overwrite_button, self.new_button)):
            button.grid(row=1, column=col, padx=2, pady=2, sticky='w')
        self.saved_panel = ttk.Frame(self.content_host)
        self.saved_panel.grid(row=0, column=0, sticky='nsew', padx=8)
        self.saved_panel.columnconfigure(0, weight=1)
        self.saved_panel.rowconfigure(0, weight=1)
        self.saved_list = ttk.Treeview(self.saved_panel, columns=('report',), show='headings', height=4, selectmode='browse')
        self.saved_list.heading('report', text='Saved reports    ·    Dates, observation and task scope')
        self.saved_list.column('report', width=850, minwidth=200)
        self.saved_list.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(self.saved_panel, orient='horizontal', command=self.saved_list.xview)
        scroll.grid(row=1, column=0, sticky='ew')
        self.saved_list.configure(xscrollcommand=scroll.set)
        scroll_y = ttk.Scrollbar(self.saved_panel, orient='vertical', command=self.saved_list.yview)
        scroll_y.grid(row=0, column=1, sticky='ns')
        self.saved_list.configure(yscrollcommand=scroll_y.set)
        self.load_saved_button = ttk.Button(self.saved_panel, text='Load registered report', command=self.load_saved)
        self.load_saved_button.grid(row=2, column=0, sticky='w')
        self.saved_status = ttk.Label(self.saved_panel, text='Registered SQLite evidence; file status is separate.', wraplength=740)
        self.saved_status.grid(row=3, column=0, sticky='ew')
        self.saved_panel.grid_remove()
        self._build_polr()
        self._build_reconciliation()
        self.footer = ttk.Frame(self.window)
        self.footer.grid(row=2, column=0, sticky='ew', padx=8, pady=5)
        self.footer.columnconfigure(0, weight=1)
        self.close_button = ttk.Button(self.footer, text='Close', command=self.close)
        self.close_button.grid(row=0, column=1, sticky='e')
        self.timesheet_button = ttk.Button(self.navigation, text='Timesheet', command=self.show_timesheet)
        self.primary_buttons = (self.timesheet_button, self.reconciliation_button, self.saved_button, self.polr_history_button)
        for col, button in enumerate(self.primary_buttons):
            button.grid(row=0, column=col, padx=3)
        self.window.bind('<Configure>', self._wrap_status, add='+')
        for var in (self.period, self.start, self.end, self.scope):
            var.trace_add('write', lambda *args: self.draft_changed())
        self.controls()

    def _review_active(self):
        return self.mode in ('confirmation_source', 'confirmation_manual')

    def _can_transition(self):
        return not self.disposed and (not self.is_busy()) and self.can_leave_attempt() and (not self._review_active())

    def _dates(self, parent, start, end):
        controls = []
        for i, (title, var) in enumerate((('Start', start), ('End', end))):
            ttk.Label(parent, text=title).grid(row=0, column=i*3)
            field = ttk.Entry(parent, textvariable=var, width=12)
            field.grid(row=0, column=i*3+1, padx=3)
            button = ttk.Button(parent, text='Calendar', command=lambda v=var: self.open_picker(v))
            button.grid(row=0, column=i*3+2, padx=3)
            controls.extend((field, button))
        return controls

    def toggle_text(self):
        self._show_text(not self.report.master.winfo_manager())

    def _show_text(self, show):
        if show:
            self.sheet_grid.grid_remove()
            self.report.master.grid()
            self.report.focus_set()
        else:
            self.report.master.grid_remove()
            self.sheet_grid.grid()
        self.text_button.configure(text='Weekly grid' if show else 'View export text')

    @staticmethod
    def _caption(candidate, status):
        date = from_us(candidate.cutoff_utc_us).astimezone(load_zone(candidate.timezone))
        scope = 'All tasks' if candidate.scope_kind == 'all' else f'Selected tasks ({len(candidate.tasks)})'
        return (f'{status}   {candidate.start_date} – {candidate.end_date}   ·   {scope}   ·   '
                f'As of {date:%Y-%m-%d %H:%M %Z}   {candidate.timezone}')

    def _install_candidate(self, candidate, status):
        pages = candidate.weeks()
        if pages:
            self.sheet_grid.install(pages)
        else:
            self.sheet_grid.clear()
        self.report.configure(state='normal')
        self.report.delete('1.0', 'end')
        self.report.insert('1.0', candidate.report_text)
        self.report.configure(state='disabled')
        self._show_text(not pages)
        self.context.configure(text=self._caption(candidate, status))

    def _capture_return(self):
        return dict(mode=self.mode, dataset_id=self.owner.dataset_id,
                    report_id=self.candidate.export_id if self.candidate else None,
                    applied=deepcopy(self.reconciliation_applied),
                    position=self.recon_grid.position() or self._recon_position)

    def _transition(self, mode, *, returning=False):
        if mode not in ('preview', 'saved', 'reconciliation', 'confirmation_history', 'confirmation_source', 'confirmation_manual'):
            raise ValueError('Unsupported Timesheet view')
        if self.disposed or self.is_busy() or (not self.can_leave_attempt()):
            return False
        if self._review_active() and (not returning):
            return False
        self.preview_token = self.saved_token = self.reconciliation_token = None
        self.polr_tokens.clear()
        self.polr_ready = False
        self._read_contexts.clear()
        self.close_picker()
        for panel in (self.timesheet_panel, self.saved_panel, self.polr_panel, self.reconciliation_panel):
            panel.grid_remove()
        self.mode = mode
        panel = {'preview': self.timesheet_panel, 'saved': self.saved_panel, 'reconciliation': self.reconciliation_panel}.get(mode, self.polr_panel)
        panel.grid(row=0, column=0, sticky='nsew')
        self.controls()
        return True

    def show_timesheet(self):
        if not self._can_transition():
            return False
        self.return_context = None
        position = self.recon_grid.position() if self.mode == 'reconciliation' else None
        if not self._transition('preview'):
            return False
        if position and self.sheet_grid.pages:
            self.sheet_grid.install(self.sheet_grid.pages, position, switching=True)
        return True

    def _wrap_status(self, event):
        if event.widget is not self.window:
            return
        width = max(100, event.width - 36)
        for label in (self.notice, self.context, self.status, self.saved_status, self.polr_explanation, self.polr_status, self.reconciliation_context, self.reconciliation_status):
            label.configure(wraplength=width)

    def controls(self):
        if self.disposed:
            return
        locked = self.is_locked()
        custom = self.period.get() == 'Custom'
        self.period_control.configure(state='disabled' if locked else 'readonly')
        self.scope_control.configure(state='disabled' if locked else 'readonly')
        self.preview_button.configure(state='disabled' if locked else 'normal')
        frozen = self.owner._timesheet_attempt is not None
        for w in (self.period_control, self.scope_control, self.preview_button):
            w.grid_remove() if frozen else w.grid()
        self.dates.grid() if custom and not frozen else self.dates.grid_remove()
        self.tasks.master.grid() if self.scope.get() == 'Selected tasks' and not frozen else self.tasks.master.grid_remove()
        self.text_button.grid() if self.sheet_grid.pages and self.candidate else self.text_button.grid_remove()
        self.tasks.state(['disabled'] if locked else ['!disabled'])
        for control in self.date_controls:
            control.configure(state='normal' if custom and (not locked) else 'disabled')
        if locked:
            self.close_picker()
        attempt = self.owner._timesheet_attempt
        busy = self.is_busy()
        from .timesheet_files import FileState
        registered = attempt is not None and attempt.registration == 'committed'
        active = not busy and self.saved_token is None and (self.mode == 'preview')
        for button, allowed in ((self.save_button, active and (not locked) and self.current), (self.retry_save_button, active and attempt is not None and (attempt.saved_path is None or (attempt.inspection is not None and attempt.inspection.state != FileState.READY))), (self.copy_button, active and registered), (self.check_button, active and registered), (self.saved_button, self._can_transition()), (self.new_button, active and self.can_leave_attempt())):
            button.configure(state='normal' if allowed else 'disabled')
            if button is not self.saved_button:
                button.grid() if allowed and (button is not self.new_button or attempt) else button.grid_remove()
        if attempt and attempt.registration == 'rejected':
            self.retry_save_button.grid_remove()
        self.status.grid() if self.status.cget('text') else self.status.grid_remove()
        self.notice.grid() if self.current and not attempt else self.notice.grid_remove()
        if registered:
            self.review_polr_button.grid(row=2, column=0, columnspan=2, sticky='w', padx=2, pady=2)
        else:
            self.review_polr_button.grid_remove()
        if attempt:
            self.manual_polr_button.grid(row=2, column=2, columnspan=3, sticky='w', padx=2, pady=2)
        else:
            self.manual_polr_button.grid(row=1, column=1, columnspan=1, sticky='w', padx=2, pady=2)
        self.compare_reconciliation_button.grid() if registered else self.compare_reconciliation_button.grid_remove()
        eligible = registered and attempt.inspection is not None and (attempt.inspection.state == FileState.CONFLICT) and (attempt.inspection.conflict is not None)
        self.overwrite_button.configure(state='normal' if active and eligible else 'disabled')
        if eligible:
            self.overwrite_button.grid()
        else:
            self.overwrite_button.grid_remove()
        self.load_saved_button.configure(state='normal' if self.mode == 'saved' and self.saved_ready and (not busy) and (self.saved_token is None) and self.can_leave_attempt() else 'disabled')
        if not custom and self.mode == 'preview':
            self.close_picker()
        self.polr_controls()
        self.reconciliation_controls()
        for button in self.primary_buttons:
            button.configure(state='normal' if self._can_transition() else 'disabled')
        self.close_button.configure(state='disabled' if busy or not self.can_leave_attempt() or (self._review_active() and (not self._polr_completed)) else 'normal')

    def selection_changed(self):
        selected = tuple(sorted(k for k in self.tasks.selection() if k in self.task_names))
        if selected != self._selected_ids:
            self._selected_ids = selected
            self.draft_changed()

    def draft_changed(self):
        self.current = False
        self.preview_token = None
        self.load_state = 'Previous preview — inputs changed; refresh required.' if self.candidate else 'Not previewed — inputs changed.'
        self.context.configure(text=self.load_state)
        self.controls()

    def get_prepared_export(self):
        return self.candidate if self.current else None

    def refresh_preview(self):
        if self.disposed or not self.presented or self.owner.timesheet is not self or self.is_locked():
            return False
        self.selection_changed()
        self.current = False
        self.preview_token = None
        try:
            period = {'This week': 'this_week', 'Last week': 'last_week', 'Custom': 'custom'}[self.period.get()]
            scope = {'All tasks': 'all', 'Selected tasks': 'selected'}[self.scope.get()]
            selected = tuple(sorted(k for k in self.tasks.selection() if k in self.task_names)) if scope == 'selected' else ()
            if scope == 'selected' and (not selected):
                raise ValueError('Select at least one task')
            args = dict(period=period, scope_kind=scope, task_ids=selected)
            if period == 'custom':
                args.update(start_date=self.start.get(), end_date=self.end.get())
            self.preview_token, self.attempt = self.owner._timesheet_read(self, 'timesheet_preview', args)
            self.controls()
            self.observation = self.attempt['cutoff_utc_us']
            self.load_state = 'Loading'
            self.context.configure(text='Loading; previous preview is not current.' if self.candidate else 'Loading')
            self.status.configure(text='')
            return True
        except Exception as exc:
            return self.failure(exc)

    def receive_preview(self, token, value):
        if self.disposed or self.owner.timesheet is not self or self.mode != 'preview' or token is None or token != self.preview_token:
            return
        self.preview_token = None
        if isinstance(value, Outcome):
            return self.failure(value.error or ValueError('Preview unavailable'))
        try:
            candidate = validate(value)
            if self.owner.dataset_id != self.dataset_id or candidate.dataset_id != self.owner.dataset_id or self.attempt is None or (candidate.export_id != self.attempt['export_id']) or (candidate.cutoff_utc_us != self.attempt['cutoff_utc_us']):
                raise ValueError('Preview identity/observation does not match this request')
            first, last, _ = resolve_period(self.attempt['period'], self.attempt.get('start_date'),
                self.attempt.get('end_date'), candidate.cutoff_utc_us, self.owner.zone, candidate.week_start)
            if (candidate.report_context is None or candidate.timezone != self.owner.zone.key
                    or candidate.week_start != self.owner.state['week_start']
                    or candidate.scope_kind != self.attempt['scope_kind']
                    or candidate.selected_task_ids != tuple(self.attempt['task_ids'])
                    or (candidate.start_date, candidate.end_date) != (first.isoformat(), last.isoformat())):
                raise ValueError('Preview scope changed')
            self._install_candidate(candidate, 'Suggestion')
            self.preview_button.configure(text='Refresh Preview')
            self.status.configure(text='')
            self.candidate, self.current = candidate, True
            self.load_state = 'Previewed'
            self.controls()
        except Exception as exc:
            self.sheet_grid.clear()
            self._show_text(False)
            return self.failure(exc)

    def receive_choices(self, token, value):
        if self.disposed or self.owner.timesheet is not self or self.owner.dataset_id != self.dataset_id or token is None or (token != self.choices_token):
            return
        self.choices_token = None
        if isinstance(value, Outcome):
            return self.failure(value.error or ValueError('Task choices unavailable'))
        try:
            if value['dataset_id'] != self.owner.dataset_id:
                raise ValueError('Task choices belong to another dataset')
            live = {t['task_id']: t for t in self.owner.state['tasks']}
            groups = {p['project_id']: p for p in self.owner.state['projects']}
            for task in value['tasks']:
                old = live.get(task['task_id'])
                if old is None or any((old[k] != task[k] for k in ('name', 'version', 'parent_task_id', 'project_id'))):
                    raise ValueError('Live task context changed; refresh task choices')
            for project in value['projects']:
                old = groups.get(project['project_id'])
                if old is None or any((old[k] != project[k] for k in ('name', 'version', 'parent_project_id'))):
                    raise ValueError('Live project context changed; refresh task choices')
            nodes = hierarchy(value['tasks'], value['projects'])
            self.task_names = standalone_names(nodes)
            self.task_locations = standalone_names(nodes, context=True)
            archived = {t['task_id'] for t in value['tasks'] if t['effective_archived']}
            mapping = {n.key: ('project:' if n.kind == 'project' else '') + n.identity for n in nodes}
            face = tkfont.nametofont('TkDefaultFont', root=self.window)
            width = 250
            for label in labels(nodes).values():
                n = label.node
                text = escaped(label.text) + (' (archived)' if n.kind == 'task' and n.identity in archived else '')
                width = max(width, face.measure(text) + (label.depth + 3)*24)
                for tree in (self.tasks, self.reconciliation_tasks):
                    tree.insert(mapping.get(n.parent, ''), 'end', iid=mapping[n.key],
                                text=text, open=True, tags=(n.kind,))
            for tree in (self.tasks, self.reconciliation_tasks):
                tree.column('#0', width=width, minwidth=width)
        except Exception as exc:
            self.failure(exc)

    def failure(self, exc):
        self.current = False
        self.load_state = 'Preview failed'
        try:
            self.context.configure(text='Previous preview — unavailable as current.' if self.candidate else 'Preview failed; no current candidate.')
            self.status.configure(text='Select at least one task.' if str(exc) == 'Select at least one task'
                                  else 'Check the dates and task selection, then preview again.')
        except Exception as secondary:
            exc.add_note(f'Timesheet error presentation failed: {secondary!r}')
        self.owner._diagnose(exc)
        self.controls()
        return False

    def mutation_allowed(self):
        attempt = self.owner._timesheet_attempt
        if self.mode in ('confirmation_source', 'confirmation_manual'):
            return self.polr_ready and (not self.polr_stale) and (not self._dialog_busy) and (not self._polr_completed) and (not self._known_confirmation())
        return not self.disposed and (not self._dialog_busy) and (self.mode == 'preview') and self.current and (attempt is None or attempt.registration == 'not attempted')

    def is_busy(self):
        return self._dialog_busy or self.owner.executing or self.owner._timesheet_dialog_busy

    def is_locked(self):
        return self._dialog_busy or self.mode != 'preview' or self.owner._timesheet_attempt is not None

    def can_leave_attempt(self):
        if self.owner.pending is not None:
            return False
        submission = getattr(self.owner, '_polr_submission', None)
        if submission is not None and submission.request is self.owner.pending:
            return False
        a = self.owner._timesheet_attempt
        return a is None or a.registration not in ('unverified', 'registering')

    def restore_modal(self, focus=None):
        if self.disposed or not self.presented or (not widget_live(self.window)) or (not self.window.winfo_viewable()):
            return False
        current = self.window.grab_current()
        if current is not None and (current is not self.window or current.grab_status() != 'local'):
            return False
        if current is not self.window:
            self.window.grab_set()
        target = focus if widget_live(focus) and focus.winfo_toplevel() is self.window else self.close_button
        target.focus_set()
        return True

    def dialog(self, callback):
        if self.is_busy():
            return None
        focus = self.window.focus_get()
        self._dialog_busy, self.owner.executing = (True, True)
        primary_error = None
        try:
            self.controls()
            try:
                result = callback()
            except BaseException as primary:
                try:
                    self.restore_modal(focus)
                except Exception as secondary:
                    primary.add_note(f'Timesheet dialog return failed: {secondary!r}')
                primary_error = primary
                raise
            else:
                self.restore_modal(focus)
                return result
        except BaseException as primary:
            primary_error = primary
            raise
        finally:
            self._dialog_busy, self.owner.executing = (False, False)
            try:
                self.controls()
            except Exception as secondary:
                if primary_error is not None:
                    primary_error.add_note(f'Timesheet dialog controls also failed: {secondary!r}')
                else:
                    raise

    @staticmethod
    def path_text(value):
        from pathlib import Path
        if not isinstance(value, (str, Path)) or not str(value).strip() or '\x00' in str(value):
            raise ValueError('Choose a nonempty file path without NUL characters')
        return str(value)

    def choose_destination(self):
        selected = self.dialog(lambda: filedialog.asksaveasfilename(parent=self.window, title='Save frozen timesheet', defaultextension='.txt', filetypes=(('Text files', '*.txt'),), confirmoverwrite=False))
        return None if selected in ('', None) else self.path_text(selected)

    def save(self):
        if self.is_busy() or self.is_locked() or (not self.current):
            return False
        reviewed = self.get_prepared_export()
        try:
            destination = self.choose_destination()
            if destination is None:
                return False
            if self.get_prepared_export() != reviewed:
                raise ValueError('Preview changed; review a fresh Preview before Save')
            frozen = validate(replace(reviewed, preferred_destination=destination) if reviewed.preferred_destination is None else reviewed)
            return self.owner._timesheet_begin_save(self, frozen, destination)
        except Exception as exc:
            return self.save_failure(exc)
        finally:
            self.controls()

    def retry_save(self):
        a = self.owner._timesheet_attempt
        if self.is_busy() or a is None or a.registration == 'rejected':
            return False
        if a.registration != 'committed':
            return self.owner._timesheet_retry_registration()
        if a.saved_path is not None:
            from .timesheet_files import FileState
            if a.inspection is None or a.inspection.state == FileState.READY:
                return False
            a.saved_path = None
        if a.destination is None:
            return self.save_copy_as()
        return self.owner._timesheet_file('timesheet_publish')

    def save_copy_as(self):
        a = self.owner._timesheet_attempt
        if self.is_busy() or a is None or a.registration != 'committed':
            return False
        try:
            destination = self.choose_destination()
            if destination is None:
                return False
            a.saved_path = None
            return self.owner._timesheet_file('timesheet_publish', destination=destination)
        except Exception as exc:
            return self.save_failure(exc)

    def check_file_status(self):
        a = self.owner._timesheet_attempt
        if self.is_busy() or a is None or a.registration != 'committed':
            return False
        return self.owner._timesheet_file('timesheet_status')

    def overwrite(self):
        from .timesheet_files import FileState
        a = self.owner._timesheet_attempt
        if self.is_busy() or a is None or a.inspection is None or (a.inspection.state != FileState.CONFLICT) or (a.inspection.conflict is None):
            return False
        reviewed = a.inspection.conflict
        try:
            yes = self.dialog(lambda: messagebox.askyesno('Overwrite existing timesheet?', f"The selected file contains different content:\n{a.destination}\nReplace it with the frozen registered report? Chronicle's immutable evidence will not change. This cannot be undone through Chronicle.", parent=self.window, default=messagebox.NO))
            if not yes:
                return False
            a.saved_path = None
            return self.owner._timesheet_file('timesheet_publish', confirmed_overwrite=True, expected_conflict=reviewed)
        except Exception as exc:
            return self.save_failure(exc)

    def save_failure(self, exc):
        try:
            target = self.saved_status if self.mode == 'saved' else self.status
            target.configure(text='Timesheet operation did not complete. Check the destination or refresh the report.')
            target.grid()
        except Exception as secondary:
            exc.add_note(f'Timesheet diagnostic failed: {secondary!r}')
        self.owner._diagnose(exc)
        return False

    def save_changed(self):
        a = self.owner._timesheet_attempt
        if self.disposed or a is None:
            return
        if a.saved_path is not None:
            text = f'File verified — Save complete: {a.saved_path}.'
        elif a.file_token is not None:
            text = ('Publishing frozen registered report' if a.file_kind == 'timesheet_publish' else 'Checking current file status') + '…'
        elif a.registration == 'committed':
            state = a.inspection.state.value if a.inspection else 'publication pending'
            text = f'Saved report — {state}. Recoverable in Saved Reports.'
        elif a.registration == 'unverified':
            text = 'Registration unverified; it may have committed. Retry/Reconcile retains the identical request.'
        else:
            text = f'Registration: {a.registration}.'
        if a.inspection is not None:
            if a.saved_path is not None and a.inspection.state.value != 'READY':
                text = f'Earlier Save completed: {a.saved_path}.'
            text += f"\nCurrent destination observation: {a.inspection.state.value} — {a.inspection.destination or 'no destination'}."
        if a.registration == 'committed':
            self.context.configure(text=self._caption(a.candidate, 'Saved'))
        if a.registration == 'rejected':
            self.current = False
            text = 'Registration rejected. Choose New Preview to review current work.'
        elif a.error:
            text += ' Check the destination or retry the original operation.'
        self.status.configure(text=text)
        self.controls()

    def confirm_leave(self):
        a = self.owner._timesheet_attempt
        if not self.can_leave_attempt():
            return False
        if a is None or a.registration != 'committed' or (not a.started) or (a.saved_path is not None):
            return True
        return bool(self.dialog(lambda: messagebox.askyesno('Unfinished Timesheet file save', f'File Save is unfinished for this registered report. Close this attempt? The frozen report remains recoverable in Saved Reports. No evidence or external file is undone.', parent=self.window, default=messagebox.NO)))

    def saved_reports(self):
        if not self._can_transition():
            return False
        try:
            self.return_context = None
            self.saved_ready = False
            if not self._transition('saved'):
                return False
            self.saved_token, _ = self.owner._timesheet_read(self, 'timesheet_exports', None)
            self.saved_kind = 'timesheet_exports'
            self.controls()
            return True
        except Exception as exc:
            return self.save_failure(exc)

    def load_saved(self):
        if self.is_busy() or self.saved_token is not None or self.mode != 'saved' or (not self.saved_ready):
            return False
        selected = self.saved_list.selection()
        if not selected:
            return False
        try:
            if not self.confirm_leave():
                return False
            self.owner._timesheet_detach()
            self.current = False
            self.saved_identity = selected[0]
            self.saved_token, _ = self.owner._timesheet_read(self, 'timesheet_export', self.saved_identity)
            self.saved_kind = 'timesheet_export'
            self.controls()
            return True
        except Exception as exc:
            return self.save_failure(exc)

    def receive_saved(self, kind, token, value):
        if self.disposed or self.owner.timesheet is not self or self.owner.dataset_id != self.dataset_id or token is None or (self.saved_token != token) or (self.saved_kind != kind) or (self.mode != 'saved'):
            return
        self.saved_token = None
        try:
            if isinstance(value, Outcome):
                raise value.error or ValueError('Registered reports unavailable')
            if kind == 'timesheet_exports':
                rows = []
                counts = {}
                for r in value:
                    cutoff = from_us(r['cutoff_utc_us']).astimezone(self.owner.zone)
                    scope = 'All tasks' if r['scope_kind'] == 'all' else f"Selected tasks ({len(r['tasks'])})"
                    text = f"{r['start_date']} – {r['end_date']}    ·    {cutoff:%Y-%m-%d %H:%M:%S %Z}    ·    {scope}"
                    counts[text] = counts.get(text, 0) + 1
                    rows.append((r['export_id'], text + (f'  ({counts[text]})' if counts[text] > 1 else '')))
                self.saved_list.delete(*self.saved_list.get_children())
                for key, text in rows:
                    self.saved_list.insert('', 'end', iid=key, values=(text,))
                self._fit_columns(self.saved_list)
                self.saved_status.configure(text='Choose a saved report. Check File Status inspects the external copy.')
                self.saved_list.grid()
                self.saved_ready = True
            else:
                candidate = validate(value)
                if candidate.dataset_id != self.owner.dataset_id or candidate.export_id != self.saved_identity:
                    raise ValueError('Recovered export identity changed')
                self._install_candidate(candidate, 'Saved')
                if not self.owner._timesheet_recover(candidate):
                    raise RuntimeError('Registered report could not be installed for this view')
                self.candidate, self.current = (candidate, False)
                if self.reconciliation_applied is not None and self.reconciliation_applied['source_export_id'] != candidate.export_id:
                    self.reconciliation_applied['source_export_id'] = None
                    self.reconciliation_source = None
                    self.reconciliation_current = False
                self._transition('preview')
                self.save_changed()
            self.controls()
        except Exception as exc:
            if kind == 'timesheet_exports':
                self.saved_ready = False
                try:
                    self.saved_list.grid_remove()
                    self.saved_list.delete(*self.saved_list.get_children())
                except Exception as secondary:
                    exc.add_note(f'Saved list invalidation failed: {secondary!r}')
            else:
                self.owner._timesheet_detach()
                try:
                    self.report.master.grid_remove()
                    self.report.configure(state='disabled')
                except Exception as secondary:
                    exc.add_note(f'Recovery display invalidation failed: {secondary!r}')
                self.current = False
            try:
                self.controls()
            except Exception as secondary:
                exc.add_note(f'Saved controls update failed: {secondary!r}')
            self.save_failure(exc)

    def new_preview(self):
        if not self._can_transition():
            return False
        try:
            if not self.confirm_leave():
                return False
            self.owner._timesheet_detach()
            self.saved_token = self.preview_token = None
            self.return_context = None
            self._transition('preview')
            self.candidate, self.current = (None, False)
            self.reconciliation_source = None
            self.reconciliation_current = False
            if self.reconciliation_applied is not None:
                self.reconciliation_applied['source_export_id'] = None
            self.period.set('This week')
            self.scope.set('All tasks')
            self.start.set('')
            self.end.set('')
            self.tasks.selection_remove(*self.tasks.selection())
            self.saved_panel.grid_remove()
            self.report.configure(state='normal')
            self.report.delete('1.0', 'end')
            self.report.configure(state='disabled')
            self.sheet_grid.clear()
            self.recon_grid.clear()
            self._recon_position = self.reconciliation_result = None
            self.explanation.master.grid_remove()
            self._show_text(False)
            self.context.configure(text='Not previewed. New Preview will create a separate report identity.')
            self.status.configure(text='')
            self.controls()
            return True
        except Exception as exc:
            return self.save_failure(exc)

    def _build_polr(self):
        bar = self.save_bar
        self.review_polr_button = ttk.Button(bar, text='Review saved values', command=self.review_polr)
        self.manual_polr_button = ttk.Button(bar, text='Manual confirmation', command=self.manual_polr)
        self.polr_history_button = ttk.Button(self.navigation, text='Confirmation History', command=self.confirmation_history)
        self.reconciliation_button = ttk.Button(self.navigation, text='Reconciliation', command=self.open_reconciliation)
        self.polr_panel = ttk.Frame(self.content_host)
        self.polr_panel.grid(row=0, column=0, sticky='nsew', padx=8)
        self.polr_panel.columnconfigure(0, weight=1)
        self.polr_panel.rowconfigure(2, weight=1)
        self.polr_explanation = ttk.Label(self.polr_panel, text='Confirmation records your entered POL-R values; it does not query or verify POL-R.', wraplength=750)
        self.polr_explanation.grid(row=0, column=0, sticky='w')
        self.polr_manual = ttk.Frame(self.polr_panel)
        self.polr_manual.grid(row=1, column=0, sticky='ew')
        self.polr_task = tk.StringVar(self.window, '')
        self.polr_date = tk.StringVar(self.window, '')
        self.polr_hours = tk.StringVar(self.window, '')
        self.polr_task_choices = []
        for row, text in enumerate(('Task', 'Work date YYYY-MM-DD', 'Absolute POL-R hours')):
            ttk.Label(self.polr_manual, text=text).grid(row=row, column=0, sticky='w')
        self.polr_task_control = ttk.Combobox(self.polr_manual, textvariable=self.polr_task, state='readonly', width=48)
        self.polr_date_control = ttk.Entry(self.polr_manual, textvariable=self.polr_date, width=14)
        self.polr_hours_control = ttk.Entry(self.polr_manual, textvariable=self.polr_hours, width=12)
        for i, w in enumerate((self.polr_task_control, self.polr_date_control, self.polr_hours_control)):
            w.grid(row=i, column=1, padx=2, sticky='w')
        self.polr_context_button = ttk.Button(self.polr_manual, text='Review current', command=self.refresh_polr)
        self.polr_context_button.grid(row=3, column=0, sticky='w')
        self.polr_task.trace_add('write', lambda *a: self._manual_polr_dirty())
        self.polr_date.trace_add('write', lambda *a: self._manual_polr_dirty())
        holder = ttk.Frame(self.polr_panel)
        self.polr_table_holder = holder
        holder.grid(row=2, column=0, sticky='nsew')
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.polr_tree = ttk.Treeview(holder, show='headings', height=5, selectmode='browse')
        self.polr_tree.grid(row=0, column=0, sticky='nsew')
        for orient, row, col, command in (('vertical', 0, 1, self.polr_tree.yview), ('horizontal', 1, 0, self.polr_tree.xview)):
            b = ttk.Scrollbar(holder, orient=orient, command=command)
            b.grid(row=row, column=col, sticky='ns' if orient == 'vertical' else 'ew')
            self.polr_tree.configure(**{'yscrollcommand' if orient == 'vertical' else 'xscrollcommand': b.set})
        self.polr_tree.bind('<Button-1>', self._polr_click, add='+')
        ack_holder = ttk.Frame(self.polr_panel)
        ack_holder.grid(row=3, column=0, sticky='ew')
        ack_holder.columnconfigure(0, weight=1)
        self.polr_ack_holder = ack_holder
        ack_canvas = tk.Canvas(ack_holder, height=65, highlightthickness=0)
        ack_canvas.grid(row=0, column=0, sticky='ew')
        self.polr_ack_frame = ttk.Frame(ack_canvas)
        ack_canvas.create_window(0, 0, window=self.polr_ack_frame, anchor='nw')
        self.polr_ack_frame.bind('<Configure>', lambda event: ack_canvas.configure(scrollregion=ack_canvas.bbox('all')))
        for orient, row, col, command in (('vertical', 0, 1, ack_canvas.yview), ('horizontal', 1, 0, ack_canvas.xview)):
            scroll = ttk.Scrollbar(ack_holder, orient=orient, command=command)
            scroll.grid(row=row, column=col, sticky='ns' if orient == 'vertical' else 'ew')
            ack_canvas.configure(**{'yscrollcommand' if orient == 'vertical' else 'xscrollcommand': scroll.set})
        detail = ttk.Frame(self.polr_panel)
        self.polr_detail_holder = detail
        detail.grid(row=4, column=0, sticky='nsew')
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(0, weight=1)
        self.polr_detail = tk.Text(detail, wrap='none', height=3, state='disabled')
        self.polr_detail.grid(row=0, column=0, sticky='nsew')
        detail_scroll = ttk.Scrollbar(detail, orient='vertical', command=self.polr_detail.yview)
        detail_scroll.grid(row=0, column=1, sticky='ns')
        self.polr_detail.configure(yscrollcommand=detail_scroll.set)
        detail_x = ttk.Scrollbar(detail, orient='horizontal', command=self.polr_detail.xview)
        detail_x.grid(row=1, column=0, sticky='ew')
        self.polr_detail.configure(xscrollcommand=detail_x.set)
        self.polr_status = ttk.Label(self.polr_panel, text='', wraplength=750)
        self.polr_status.grid(row=5, column=0, sticky='ew')
        self.polr_actions = ttk.Frame(self.polr_panel)
        self.polr_actions.grid(row=6, column=0, sticky='w')
        self.reveal_zero = tk.BooleanVar(self.window, False)
        self.reveal_button = ttk.Checkbutton(self.polr_actions, text='Show zero suggestions',
            variable=self.reveal_zero, command=self._render_polr_rows)
        self.reveal_button.grid(row=1, column=2)
        self.polr_positive_button = ttk.Button(self.polr_actions, text='Select all positive suggestions', command=self.polr_positive)
        self.polr_confirm_button = ttk.Button(self.polr_actions, text='Confirm checked', command=self.confirm_polr)
        self.polr_refresh_button = ttk.Button(self.polr_actions, text='Refresh review', command=self.refresh_polr)
        self.polr_defer_button = ttk.Button(self.polr_actions, text='Defer / Review later', command=self.defer_polr)
        self.polr_retry_button = ttk.Button(self.polr_actions, text='Retry/Reconcile', command=self.retry_polr)
        self.polr_load_button = ttk.Button(self.polr_actions, text='Read batch', command=self.load_polr_batch)
        for i, b in enumerate((self.polr_positive_button, self.polr_confirm_button, self.polr_refresh_button, self.polr_defer_button, self.polr_retry_button, self.polr_load_button)):
            b.grid(row=i // 3, column=i % 3, padx=2, pady=2)
        self.polr_panel.grid_remove()

    def _polr_pending(self):
        s = getattr(self.owner, '_polr_submission', None)
        return s is not None and s.request is self.owner.pending

    def _known_confirmation(self):
        submission = getattr(self.owner, '_polr_submission', None)
        return self._review_active() and self._review_batch_id is not None and (submission is not None) and (submission.origin is self) and (submission.outcome is not None) and (submission.outcome.status == 'committed') and (submission.outcome.result['batch_id'] == self._review_batch_id)

    def _committed_caption(self, result):
        source = ' Saved report.' if self.mode == 'confirmation_source' else ''
        return f"Committed confirmation {result.result['batch_id']}.{source} This records your statement, not independent POL-R verification. Return to finish this review."

    def polr_controls(self):
        if self.disposed:
            return
        if self._known_confirmation():
            self._polr_completed = True
            self.polr_explanation.configure(text=self._committed_caption(self.owner._polr_submission.outcome))
        pending = self._polr_pending()
        active = not self.is_busy() and self.can_leave_attempt()
        a = self.owner._timesheet_attempt
        for b, allowed in ((self.review_polr_button, self.mode == 'preview' and active and (a is not None) and (a.registration == 'committed')), (self.manual_polr_button, self.mode == 'preview' and active), (self.compare_reconciliation_button, self.mode == 'reconciliation' and active and (a is not None) and (a.registration == 'committed'))):
            b.configure(state='normal' if allowed else 'disabled')
        source = self.mode == 'confirmation_source'
        manual = self.mode == 'confirmation_manual'
        history = self.mode == 'confirmation_history'
        editable = active and (not self._polr_completed)
        self.reveal_button.grid() if source else self.reveal_button.grid_remove()
        self.reveal_button.configure(state='normal' if editable and self.polr_ready else 'disabled')
        for b, allowed, visible in ((self.polr_positive_button, editable and self.polr_ready, source), (self.polr_confirm_button, editable and self.polr_ready and (not self.polr_stale), source or manual), (self.polr_refresh_button, editable, (source or manual) and not self._polr_completed), (self.polr_defer_button, active, self._review_active() or self.return_context is not None), (self.polr_retry_button, not self.is_busy() and pending, pending), (self.polr_load_button, active, history)):
            b.configure(state='normal' if allowed else 'disabled')
            b.grid() if visible else b.grid_remove()
        if self.return_context is not None:
            origin = 'Reconciliation' if self.return_context['mode'] == 'reconciliation' else 'Timesheet'
            self.polr_defer_button.configure(text='Return to ' + origin if self._polr_completed or history else 'Cancel' if manual else 'Defer / Review later')
        self.polr_task_control.configure(state='readonly' if editable else 'disabled')
        for field in (self.polr_date_control, self.polr_hours_control):
            field.configure(state='normal' if editable else 'disabled')
        self.polr_context_button.configure(state='normal' if editable else 'disabled')
        for var, button in self.polr_acks.values():
            button.configure(state='normal' if editable else 'disabled')

    def _show_polr(self, mode):
        if not self._can_transition():
            return False
        context = self._capture_return()
        self._review_batch_id = None
        self._polr_completed = False
        if not self._transition(mode):
            return False
        self.return_context = context if mode != 'confirmation_history' or context['mode'] == 'reconciliation' else None
        self.polr_ready = False
        self.polr_stale = False
        self._polr_completed = False
        self.polr_proposal = self.polr_context = None
        self.polr_explanation.configure(text='Confirmation records your entered POL-R values; it does not query or verify POL-R.')
        manual = mode == 'confirmation_manual'
        history = mode == 'confirmation_history'
        if manual:
            self.polr_explanation.configure(text='Manual absolute POL-R hours replace the task/day total; they are not an amount to add. Review the current prior, enter exact 0.25 increments, then Confirm. No external POL-R verification occurs.')
        elif history:
            self.polr_explanation.configure(text='Read-only immutable confirmation history. Select a batch to inspect its source, absolute values, reviewed priors and acknowledgements.')
        self.polr_confirm_button.configure(text='Confirm absolute amount' if manual else 'Confirm checked')
        self.polr_manual.grid() if manual else self.polr_manual.grid_remove()
        self.polr_detail.configure(wrap='word' if manual else 'none')
        self.polr_table_holder.grid_remove() if manual else self.polr_table_holder.grid()
        self.polr_ack_holder.grid() if mode == 'confirmation_source' else self.polr_ack_holder.grid_remove()
        self.polr_panel.rowconfigure(2, weight=0 if manual else 3)
        self.polr_panel.rowconfigure(4, weight=3 if manual else 1 if history else 0)
        self.polr_detail.configure(state='normal')
        self.polr_detail.delete('1.0', 'end')
        self.polr_detail.configure(state='disabled')
        self.polr_status.configure(text='Read-only review; nothing confirmed.')
        self.polr_tree.delete(*self.polr_tree.get_children())
        self.polr_mapping = {}
        self._draw_polr_acks()
        self.controls()
        return True

    def review_polr(self):
        a = self.owner._timesheet_attempt
        if self.mode != 'preview' or a is None or a.registration != 'committed' or (not self._show_polr('confirmation_source')):
            return False
        self.reveal_zero.set(False)
        self.polr_source_id = a.candidate.export_id
        self.polr_explanation.configure(text='Confirm checked records the saved suggestions. Include zero explicitly when needed.')
        return self.refresh_polr()

    def manual_polr(self):
        if self.mode not in ('preview', 'reconciliation') or not self._show_polr('confirmation_manual'):
            return False
        self.polr_task_choices = list(self.task_names)
        labels = [escaped(name) for name in self.task_names.values()]
        self.polr_task_control.configure(values=labels)
        self.polr_task.set('')
        self.polr_date.set(from_us(to_us(self.owner.now_utc())).astimezone(self.owner.zone).date().isoformat())
        self.polr_hours.set('')
        self.controls()
        return True

    def confirmation_history(self):
        if not self._show_polr('confirmation_history'):
            return False
        self._polr_columns(('batch', 'audit', 'source'), ('Batch', 'Audit UTC', 'Source'))
        return self._read_polr('polr_history', None)

    def _polr_columns(self, columns, labels):
        self.polr_tree.configure(columns=columns)
        for column, label in zip(columns, labels):
            self.polr_tree.heading(column, text=label)
            self.polr_tree.column(column, width=180 if column != 'task' else 320, minwidth=60, stretch=column in ('task', 'source', 'batch'))

    def _fit_columns(self, tree):
        """Keep complete identity text reachable; flexible columns fill spare space."""
        font = tkfont.Font(root=self.window, font=ttk.Style(self.window).lookup('Treeview', 'font') or 'TkDefaultFont')
        heading_font = tkfont.Font(root=self.window, font=ttk.Style(self.window).lookup('Treeview.Heading', 'font') or 'TkDefaultFont')
        for index, column in enumerate(tree['columns']):
            texts = [str(tree.item(k, 'values')[index]) for k in tree.get_children()]
            width = max(65, max([heading_font.measure(str(tree.heading(column, 'text')))] + [font.measure(t) for t in texts]) + 20)
            tree.column(column, width=width, minwidth=width, stretch=column in ('task', 'report', 'source', 'batch'))

    def _read_polr(self, kind, value):
        try:
            token, expected = self.owner._timesheet_read(self, kind, value)
            self.polr_tokens[kind] = token
            self._read_contexts[kind] = (self.mode, self.owner.dataset_id, deepcopy(expected))
            if kind == 'polr_day':
                self.polr_day_key = (value['task_id'], value['work_date'])
            return True
        except Exception as exc:
            return self.polr_failure(exc)

    def _manual_polr_dirty(self):
        if self.mode == 'confirmation_manual':
            self.polr_manual_key = None
            self.polr_context = None
            self.polr_ready = False
            self.polr_tokens.pop('polr_manual', None)
            self.polr_tokens.pop('polr_day', None)
            self.polr_detail.configure(state='normal')
            self.polr_detail.delete('1.0', 'end')
            self.polr_detail.configure(state='disabled')
            self.polr_status.configure(text='Choose a task and date, then review the current value.')
            self.polr_controls()

    def refresh_polr(self, *, after_commit=False):
        if self.is_busy() or not self.can_leave_attempt():
            return False
        if not after_commit:
            if self._polr_completed or self._known_confirmation():
                return False
            self._polr_completed = False
            self._review_batch_id = None
        self.polr_ready = False
        self.polr_stale = False
        self.polr_selected.clear()
        self._draw_polr_acks()
        if self.mode == 'confirmation_manual':
            self.polr_confirm_button.configure(text='Confirm absolute amount')
        else:
            self.polr_confirm_button.configure(text='Confirm checked')
        if self.mode == 'confirmation_source':
            return self._read_polr('polr_proposal', self.polr_source_id)
        if self.mode == 'confirmation_manual':
            try:
                index = self.polr_task_control.current()
                if index < 0:
                    raise ValueError('Choose a task')
                task = self.polr_task_choices[index]
                day = parse_date(self.polr_date.get()).isoformat()
                self.polr_date.set(day)
                self.polr_manual_key = (task, day)
                return self._read_polr('polr_manual', dict(task_id=task, work_date=day, cutoff_utc_us=to_us(self.owner.now_utc())))
            except Exception as exc:
                return self.polr_failure(exc)
        return False

    def receive_polr(self, kind, token, value):
        if self.disposed or self.owner.timesheet is not self or self.owner.dataset_id != self.dataset_id or token is None or self.polr_tokens.get(kind) != token:
            return
        self.polr_tokens.pop(kind)
        context = self._read_contexts.pop(kind, None)
        if context is None or context[:2] != (self.mode, self.owner.dataset_id):
            return
        try:
            if isinstance(value, Outcome):
                raise value.error or ValueError('Confirmation read unavailable')
            if kind in ('polr_manual', 'polr_day') and context is not None and (value['cutoff_utc_us'] != context[2]['cutoff_utc_us']):
                raise ValueError('Confirmation observation changed')
            if kind == 'polr_proposal':
                if self.mode != 'confirmation_source' or value['source_metadata']['dataset_id'] != self.owner.dataset_id or value['source_metadata']['export_id'] != self.polr_source_id:
                    raise ValueError('Confirmation review source changed')
                source = self.owner._timesheet_attempt.candidate
                self.source_names = self._review_names(source)
                self.polr_proposal = deepcopy(value)
                self.polr_mapping = {f'p{i}': r for i, r in enumerate(value['reviewed_rows'])}
                self.polr_selected = {(r['task_id'], r['work_date']) for r in value['selected_keys']}
                self.polr_ready = True
                self.polr_stale = False
                self._render_polr_rows()
                self._draw_polr_acks()
            elif kind == 'polr_manual':
                if self.mode != 'confirmation_manual' or (value['task_id'], value['work_date']) != self.polr_manual_key:
                    raise ValueError('Manual review task/date changed')
                self.polr_context = deepcopy(value)
                self.polr_status.configure(text='Current value reviewed. Enter the absolute hours to confirm.')
                self.polr_ready = True
                self.polr_stale = False
                self._show_day_status(value)
            elif kind == 'polr_day':
                if (value['task_id'], value['work_date']) != self.polr_day_key:
                    raise ValueError('Confirmation day status identity changed')
                self._show_day_status(value)
            elif kind == 'polr_history':
                if self.mode != 'confirmation_history':
                    return
                self.polr_tree.delete(*self.polr_tree.get_children())
                for i, row in enumerate(value, 1):
                    self.polr_tree.insert('', 'end', iid=row['batch_id'], values=(
                        i, from_us(row['audit_utc_us']).isoformat(), 'Saved report' if row['source_export_id'] else 'Manual'))
            elif kind == 'polr_batch':
                if self.mode != 'confirmation_history' or value['batch_id'] != self.polr_batch_id:
                    return
                from .polr_allocation import quarter_text
                lines = [f"Audit UTC {from_us(value['audit_utc_us']).isoformat()} | Source {value['source_export_id'] or 'Manual'}", f"Batch {value['batch_id']} | request {value['created_request_id']} | committed sequence {value['commit_seq']}"]
                for r in value['cells']:
                    lines.append(f"{r['task_id']} / {r['work_date']}: {quarter_text(r['confirmed_quarters'])}; prior {r['expected_prior_batch_id']} / {r['expected_prior_quarters']}; stale acknowledgement {bool(r['stale_export_acknowledged'])}")
                self.polr_detail.configure(state='normal')
                self.polr_detail.delete('1.0', 'end')
                self.polr_detail.insert('1.0', '\n'.join(lines))
                self.polr_detail.configure(state='disabled')
            if self.mode != 'confirmation_manual':
                self._fit_columns(self.polr_tree)
                self.polr_table_holder.grid()
            self.polr_detail_holder.grid()
            if self._polr_completed:
                result = self.owner._polr_submission.outcome
                self.polr_status.configure(text=f"Committed confirmation {result.result['batch_id']}. Return to finish this review; no independent POL-R verification.")
            self.controls()
        except Exception as exc:
            self.polr_table_holder.grid_remove()
            self.polr_detail_holder.grid_remove()
            self.polr_failure(exc)

    def _review_names(self, source):
        """Pair frozen identities with their current location only when it differs."""
        if source.report_context is None:
            # These receipts only froze the direct project and task names.
            names = {t.task_id: f'{t.name}  (in {t.project_name})' for t in source.tasks}
            locations = names.copy()
        else:
            nodes = source.report_context.nodes
            names = standalone_names(nodes)
            locations = standalone_names(nodes, context=True)
        for key, saved in locations.items():
            current = self.task_locations.get(key)
            if current and current != saved:
                names[key] = f'Saved {saved}   ·   Now {current}'
        return names

    def _render_polr_rows(self):
        from .polr_allocation import quarter_text
        self._polr_columns(('select', 'task', 'date', 'suggested', 'confirmed', 'stale'),
                           ('Select', 'Task', 'Date', 'Saved POL-R', 'Confirmed', 'Newer conflict'))
        self.polr_tree.delete(*self.polr_tree.get_children())
        for handle, r in self.polr_mapping.items():
            k = r['task_id'], r['work_date']
            if (not self.reveal_zero.get() and not r['suggested_quarters'] and k not in self.polr_selected
                    and not r['requires_stale_acknowledgement']):
                continue
            self.polr_tree.insert('', 'end', iid=handle, values=(
                '☑' if k in self.polr_selected else '☐', escaped(self.source_names[k[0]]),
                k[1], quarter_text(r['suggested_quarters']),
                'Unknown' if r['prior_quarters'] is None else quarter_text(r['prior_quarters']),
                'Yes' if r['requires_stale_acknowledgement'] else 'No'))
        self._fit_columns(self.polr_tree)

    def _polr_click(self, event):
        if self.mode != 'confirmation_source' or self.is_busy() or (not self.polr_ready) or (not self.can_leave_attempt()) or self._polr_completed:
            return
        if self.polr_tree.identify_column(event.x) != '#1':
            return
        row = self.polr_mapping.get(self.polr_tree.identify_row(event.y))
        if row:
            self.toggle_polr_cell((row['task_id'], row['work_date']))
            return 'break'

    def toggle_polr_cell(self, key):
        if self.is_busy() or not self.can_leave_attempt() or (not self.polr_ready) or self._polr_completed:
            return False
        if not any(((r['task_id'], r['work_date']) == key for r in self.polr_mapping.values())):
            return False
        if key in self.polr_selected:
            self.polr_selected.remove(key)
        else:
            self.polr_selected.add(key)
        try:
            self._render_polr_rows()
            self._draw_polr_acks()
            return True
        except Exception as exc:
            self.polr_table_holder.grid_remove()
            return self.polr_failure(exc)

    def polr_positive(self):
        if self.mode != 'confirmation_source' or not self.polr_ready or self.is_busy() or (not self.can_leave_attempt()) or self._polr_completed:
            return False
        self.polr_selected = {(r['task_id'], r['work_date']) for r in self.polr_mapping.values() if r['suggested_quarters'] > 0}
        try:
            self._render_polr_rows()
            self._draw_polr_acks()
            return True
        except Exception as exc:
            self.polr_table_holder.grid_remove()
            return self.polr_failure(exc)

    def _draw_polr_acks(self):
        if not hasattr(self, 'polr_ack_frame'):
            return
        previous = {k: var.get() for k, (var, b) in self.polr_acks.items() if k in self.polr_selected}
        for child in self.polr_ack_frame.winfo_children():
            child.destroy()
        self.polr_acks = {}
        from .polr_allocation import quarter_text
        for row in getattr(self, 'polr_mapping', {}).values():
            k = (row['task_id'], row['work_date'])
            if k not in self.polr_selected or not row['requires_stale_acknowledgement']:
                continue
            var = tk.BooleanVar(self.window, previous.get(k, False))
            text = (f"{escaped(self.source_names[k[0]])} · {k[1]}\n"
                    f"Acknowledge replacing this newer confirmed value   ·   "
                    f"saved {quarter_text(row['suggested_quarters'])}, prior {quarter_text(row['prior_quarters'])}")
            b = ttk.Checkbutton(self.polr_ack_frame, variable=var, text=text)
            b.grid(sticky='w')
            self.polr_acks[k] = (var, b)

    def confirm_polr(self):
        if self.is_busy() or not self.can_leave_attempt() or (not self.polr_ready) or self.polr_stale or self._polr_completed or self._known_confirmation():
            return False
        from .polr_confirmation import parse_hours
        try:
            args = dict(batch_id=str(uuid4()), mode='source', source_export_id=None, source_metadata=None, reviewed_rows=[], selected_keys=[], manual_cells=[], acknowledgements=[])
            if self.mode == 'confirmation_source':
                if not self.polr_selected:
                    raise ValueError('Check at least one genuine source cell; empty does not mean All')
                if any((not var.get() for var, b in self.polr_acks.values())):
                    raise ValueError('Explicitly acknowledge each selected stale conflict')
                args.update(source_export_id=self.polr_source_id, source_metadata=deepcopy(self.polr_proposal['source_metadata']), reviewed_rows=deepcopy(self.polr_proposal['reviewed_rows']), selected_keys=[dict(task_id=t, work_date=d) for t, d in sorted(self.polr_selected)])
                for row in self.polr_proposal['reviewed_rows']:
                    k = (row['task_id'], row['work_date'])
                    if k in self.polr_acks:
                        args['acknowledgements'].append(dict(task_id=k[0], work_date=k[1], suggested_quarters=row['suggested_quarters'], reviewed_prior_batch_id=row['prior_batch_id'], reviewed_prior_quarters=row['prior_quarters']))
            elif self.mode == 'confirmation_manual':
                c = self.polr_context
                args.update(mode='manual', manual_cells=[dict(task_id=c['task_id'], work_date=c['work_date'], confirmed_quarters=parse_hours(self.polr_hours.get()), prior_batch_id=c['current_batch_id'], prior_quarters=c['confirmed_quarters'])])
            else:
                return False
            submitted = self.owner._polr_submit(self, args)
            if submitted:
                self._review_batch_id = args['batch_id']
            return submitted
        except Exception as exc:
            return self.polr_failure(exc, retain_review=True)

    def polr_result(self, result):
        from .records import StaleState
        if result.status == 'committed':
            self._polr_completed = True
            self.polr_explanation.configure(text=self._committed_caption(result))
            self.polr_status.configure(text=f"Committed confirmation {result.result['batch_id']}. This records your statement, not independent POL-R verification.")
            if self.mode in ('confirmation_source', 'confirmation_manual'):
                submitted = self.owner._polr_submission.request.args()
                keys = [(r['task_id'], r['work_date']) for r in (submitted['selected_keys'] if submitted['mode'] == 'source' else submitted['manual_cells'])]
                self.refresh_polr(after_commit=True)
                if keys:
                    t, d = keys[0]
                    self._read_polr('polr_day', dict(task_id=t, work_date=d, cutoff_utc_us=to_us(self.owner.now_utc())))
                self.polr_status.configure(text=f"Committed confirmation {result.result['batch_id']}. Return to finish this review; no independent POL-R verification.")
        else:
            self.polr_stale = isinstance(result.error, StaleState)
            self.polr_status.configure(text=f"Confirmation {result.status}: {result.error or ''}. " + ('Explicit Refresh review is required.' if self.polr_stale else 'Reviewed inputs retained; no success is claimed.'))
        self.controls()

    def retry_polr(self):
        submission = getattr(self.owner, '_polr_submission', None)
        if self.is_busy() or submission is None or submission.request is not self.owner.pending:
            return False
        return self.owner.retry()

    def _show_day_status(self, c):
        from .polr_allocation import quarter_text, decimal_text
        confirmed = 'Unknown' if c['confirmed_quarters'] is None else quarter_text(c['confirmed_quarters']) + ' (confirmed)'

        def signed(v):
            return ('+' if v > 0 else '-' if v < 0 else '') + f'{abs(v) // 100}.{abs(v) % 100:02d}'
        delta = ('Unverified' if c['confirmed_quarters'] is None else 'Unavailable') if c['daily_delta_hundredths'] is None else signed(c['daily_delta_hundredths'])
        gap = 'unresolved' if c['suggested_entry_gap_quarters'] is None else signed(c['suggested_entry_gap_quarters'] * 25)
        self.polr_detail.configure(state='normal')
        self.polr_detail.delete('1.0', 'end')
        adjustment = 'Unavailable' if c['full_week_adjustment_us'] is None else exact(c['full_week_adjustment_us'])
        actual = 'Unavailable' if c['actual_us'] is None else exact(c['actual_us']) + ' (' + decimal_text(c['actual_hundredths']) + ' h)'
        suggested = 'Unavailable' if c['suggested_quarters'] is None else quarter_text(c['suggested_quarters'])
        self.polr_detail.insert('1.0', (
            f"{escaped(self.task_names[c['task_id']])} · {c['work_date']} as of UTC {from_us(c['cutoff_utc_us']).isoformat()}\n"
            f"Actual {actual}    Suggested {suggested}    Confirmed {confirmed}\n"
            f"Daily Delta {delta}    Suggested-entry gap {gap}\n"
            f"Full-week exact upward adjustment {adjustment}. Differences may reflect weekly allocation."))
        if self._polr_completed and self._review_batch_id:
            self.polr_detail.insert('end', '\nCommitted confirmation ' + self._review_batch_id)
        self.polr_detail.configure(state='disabled')
        if c.get('calculation_error') is not None:
            self.polr_status.configure(text='Current Actual/suggestion context unavailable; reviewed confirmation prior remains available.')
            self.owner._diagnose(c['calculation_error'])

    def load_polr_batch(self):
        if self.mode != 'confirmation_history' or self.is_busy() or (not self.can_leave_attempt()):
            return False
        selected = self.polr_tree.selection()
        if not selected:
            return False
        self.polr_batch_id = selected[0]
        self.polr_detail.configure(state='normal')
        self.polr_detail.delete('1.0', 'end')
        self.polr_detail.insert('1.0', 'Loading batch ' + self.polr_batch_id)
        self.polr_detail.configure(state='disabled')
        return self._read_polr('polr_batch', self.polr_batch_id)

    def defer_polr(self):
        if self.is_busy() or not self.can_leave_attempt() or self.return_context is None:
            return False
        context = self.return_context
        if context['dataset_id'] != self.owner.dataset_id:
            return False
        if context['report_id'] != (self.candidate.export_id if self.candidate else None):
            return False
        if not self._transition(context['mode'], returning=True):
            return False
        self.return_context = None
        if self.mode == 'reconciliation':
            self._recon_position = context['position']
            if context['applied'] is None:
                self.reconciliation_current = False
                self.reconciliation_status.configure(text='No applied reconciliation. Apply / Refresh is required.')
                return True
            return self.refresh_reconciliation(applied=context['applied'])
        return True

    def polr_failure(self, exc, *, retain_review=False):
        if not retain_review:
            self.polr_ready = False
        submission = getattr(self.owner, '_polr_submission', None)
        completed = f"Committed confirmation {submission.outcome.result['batch_id']}. " if submission is not None and submission.outcome is not None and (submission.outcome.status == 'committed') else ''
        try:
            self.polr_status.configure(text=completed + f'Confirmation review/status unavailable: {exc}. Original evidence and any committed result are retained.')
        except Exception as secondary:
            exc.add_note(f'Confirmation diagnostic also failed: {secondary!r}')
        self.owner._diagnose(exc)
        self.polr_controls()
        return False

    def _build_reconciliation(self):
        self.reconciliation_request = None
        self.reconciliation_token = None
        self.reconciliation_result = None
        self.reconciliation_current = False
        self.reconciliation_source = None
        self.reconciliation_applied = None
        self._recon_position = None
        self._reconciliation_applied_only = False
        self._switching_grid = False
        self.reconciliation_panel = ttk.Frame(self.content_host)
        panel = self.reconciliation_panel
        panel.grid(row=0, column=0, sticky='nsew')
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(4, weight=3)

        bar = ttk.Frame(panel)
        bar.grid(row=0, column=0, sticky='w')
        self.reconciliation_period = tk.StringVar(panel, 'This week')
        self.reconciliation_scope = tk.StringVar(panel, 'All tasks')
        self.reconciliation_start = tk.StringVar(panel, '')
        self.reconciliation_end = tk.StringVar(panel, '')
        self.reconciliation_controls_list = []
        for i, (var, values) in enumerate(((self.reconciliation_period, ('This week', 'Last week', 'Custom')),
                                            (self.reconciliation_scope, ('All tasks', 'Selected tasks')))):
            field = ttk.Combobox(bar, textvariable=var, values=values, state='readonly', width=15)
            field.grid(row=0, column=i, padx=3, pady=5)
            self.reconciliation_controls_list.append(field)
        self.reconciliation_dates = ttk.Frame(bar)
        self.reconciliation_dates.grid(row=1, column=0, columnspan=5, sticky='w')
        self.reconciliation_date_controls = self._dates(self.reconciliation_dates,
            self.reconciliation_start, self.reconciliation_end)
        self.reconciliation_calendar_area = ttk.Frame(panel)
        self.reconciliation_calendar_area.grid(row=1, column=0, sticky='w')
        self.reconciliation_tasks = self._task_picker(panel, 2, self._reconciliation_selection)
        self._reconciliation_selected = ()
        self.reconciliation_context = ttk.Label(panel, text='Current reconciliation only.', wraplength=740)
        self.reconciliation_context.grid(row=3, column=0, sticky='w')
        self.recon_grid = WeeklyGrid(panel, paired=True, changed=self._recon_changed)
        self.recon_grid.grid(row=4, column=0, sticky='nsew')
        holder = ttk.Frame(panel)
        holder.grid(row=5, column=0, sticky='ew')
        holder.columnconfigure(0, weight=1)
        self.explanation = tk.Text(holder, state='disabled', height=5, width=1, wrap='word')
        self.explanation.grid(row=0, column=0, sticky='ew')
        scroll = ttk.Scrollbar(holder, orient='vertical', command=self.explanation.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self.explanation.configure(yscrollcommand=scroll.set)
        holder.grid_remove()
        self.reconciliation_status = ttk.Label(panel, text='', wraplength=740)
        self.reconciliation_status.grid(row=6, column=0, sticky='w', pady=0)
        actions = ttk.Frame(panel)
        actions.grid(row=7, column=0, sticky='ew')
        self.reconciliation_apply = ttk.Button(bar, text='Apply / Refresh', command=self.refresh_reconciliation)
        self.reconciliation_apply.grid(row=0, column=2, padx=4)
        self.compare_reconciliation_button = ttk.Button(bar, text='Compare saved report',
                                                        command=lambda: self.open_reconciliation(compare=True))
        self.compare_reconciliation_button.grid(row=0, column=3, padx=4)
        self.reconciliation_copy = ttk.Button(actions, text='Copy Suggested', command=self.copy_suggested)
        self.reconciliation_confirm = ttk.Button(actions, text='Review confirmation', command=self.review_current_confirmation)
        self.reconciliation_manual = ttk.Button(actions, text='Manual confirmation', command=self.reconciliation_manual_action)
        self.details_button = ttk.Button(actions, text='Details', command=self._details)
        self.differences_button = ttk.Button(actions, text='All differences', command=lambda: self._details(True))
        self.reconciliation_actions = (self.reconciliation_manual, self.reconciliation_copy,
                                       self.reconciliation_confirm, self.details_button, self.differences_button)
        actions.bind('<Configure>', self._arrange_actions)
        for var in (self.reconciliation_period, self.reconciliation_scope, self.reconciliation_start, self.reconciliation_end):
            var.trace_add('write', lambda *a: self.reconciliation_dirty())
        panel.grid_remove()

    def _arrange_actions(self, event=None):
        width = self.reconciliation_manual.master.winfo_width()
        left = row = col = 0
        for button in self.reconciliation_actions:
            if not button.winfo_manager():
                continue
            size = button.winfo_reqwidth() + 4
            if col and left + size > width:
                row += 1
                left = col = 0
            button.grid(row=row, column=col, padx=2, pady=2, sticky='w')
            left += size
            col += 1

    def _recon_changed(self):
        self.explanation.master.grid_remove()
        self.reconciliation_controls()

    def _details(self, differences=False):
        if not self.reconciliation_current:
            return
        text = self.explanation
        if text.master.winfo_manager() and self._showing_differences == differences:
            text.master.grid_remove()
            return
        self._showing_differences = differences
        grid = self.recon_grid
        page = grid.pages[grid.index]
        lines = []
        comp = self.reconciliation_result['source_comparison']
        names = self._review_names(self.owner._timesheet_attempt.candidate) if comp else {}
        if differences:
            lines.append(f"Saved {comp['start_date']} – {comp['end_date']} · Includes differences outside this view.")
            for r in comp['cells']:
                if r['flags']:
                    confirmed = 'Unknown' if r['confirmed_quarters'] is None else quarter_text(r['confirmed_quarters'])
                    lines.append(f"{escaped(names[r['task_id']])}  {r['work_date']}  "
                        f"Saved {quarter_text(r['frozen_suggested_quarters'])}   "
                        f"Current {quarter_text(r['current_suggested_quarters'])}   Confirmed {confirmed}   "
                        + self._flags(r['flags']))
            if len(lines) == 1:
                lines.append('No differences.')
        else:
            stats = page.counts()
            lines.append(f"In range · {stats['MATCH']} matched, {stats['UNKNOWN']} unconfirmed, "
                         f"{stats['MISMATCH']} mismatches, {stats['UNAVAILABLE']} unavailable.")
            lines.append(f'Full-week context · Actual {exact(page.full.actual_us)}   '
                         f'Target {quarter_text(page.full.quarters)}   Rounding {adjustment(page.full.adjustment)}')
            d = grid.selected
            if d:
                name = names.get(d.task_id, self.task_names[d.task_id])
                lines.append(f'{escaped(name)}   {d.date}   '
                             f'Exact {exact(d.actual_us)}   Actual {decimal_text(actual_hundredths(d.actual_us))} h   '
                             f'Daily Delta {signed(d.delta)}   Suggested gap {signed(d.gap)}')
                if d.frozen is not None:
                    lines.append(f'Saved {quarter_text(d.frozen)}   Current {quarter_text(d.quarters)}   '
                                 + self._flags(d.flags))
                week = next(w for w in self.reconciliation_result['task_weeks']
                            if w['task_id'] == d.task_id and w['week_start_date'] == page.dates[0])
                lines.append('Full task week · ' + '    '.join(f"{x['work_date']}  {quarter_text(x['suggested_quarters'])}"
                             for x in week['allocation']))
                lines.append(f"Actual {exact(week['exact_actual_us'])}   Target {quarter_text(week['weekly_target_quarters'])}   "
                             f"Rounding {adjustment(week['weekly_adjustment_us'])}   "
                             f"Confirmed subtotal {quarter_text(week['known_confirmed_quarters'])}   "
                             f"{week['coverage']['applicable']} applicable, {week['coverage']['MATCH']} matched.")
        text.configure(state='normal')
        text.delete('1.0', 'end')
        text.insert('1.0', '\n'.join(lines))
        text.configure(state='disabled')
        text.master.grid()

    @staticmethod
    def _flags(flags):
        names = {'CURRENT_SUGGESTION_DIFFERS_FROM_FROZEN': 'Suggestion changed',
                 'NEWER_DIFFERING_CONFIRMATION': 'Newer differing confirmation'}
        return ', '.join(names[f] for f in flags)

    def reconciliation_dirty(self):
        if self.mode == 'reconciliation' and self.reconciliation_period.get() != 'Custom':
            self.close_picker()
        self.reconciliation_token = None
        self.reconciliation_current = False
        self.explanation.master.grid_remove()
        if self.reconciliation_result:
            self.reconciliation_status.configure(text='Previous reconciliation remains as of its displayed observation; inputs changed. Apply required.')
        self.reconciliation_controls()

    def _reconciliation_selection(self):
        selection = tuple(sorted(k for k in self.reconciliation_tasks.selection() if k in self.task_names))
        if selection != self._reconciliation_selected:
            self._reconciliation_selected = selection
            self.reconciliation_dirty()

    def reconciliation_controls(self):
        if not hasattr(self, 'reconciliation_panel') or self.disposed:
            return
        active = self.mode == 'reconciliation' and (not self.is_busy()) and self.can_leave_attempt()
        for b in self.reconciliation_controls_list:
            b.configure(state='readonly' if active else 'disabled')
        for b in self.reconciliation_date_controls:
            b.configure(state='normal' if active and self.reconciliation_period.get() == 'Custom' else 'disabled')
        self.reconciliation_tasks.state(['!disabled'] if active else ['disabled'])
        self.reconciliation_dates.grid() if self.reconciliation_period.get() == 'Custom' else self.reconciliation_dates.grid_remove()
        holder = self.reconciliation_tasks.master
        holder.grid() if self.reconciliation_scope.get() == 'Selected tasks' else holder.grid_remove()
        d = self._current_day()
        comparison = self.reconciliation_current and self.reconciliation_result['source_comparison']
        for b, allowed in ((self.reconciliation_apply, True), (self.reconciliation_manual, True),
                           (self.reconciliation_copy, d and d.status != 'UNAVAILABLE'),
                           (self.reconciliation_confirm, d and d.batch_id),
                           (self.details_button, self.reconciliation_current),
                           (self.differences_button, comparison)):
            b.configure(state='normal' if active and allowed else 'disabled')
            b.grid() if allowed else b.grid_remove()
        self._arrange_actions()

    def open_reconciliation(self, *, period=None, compare=False):
        if not self.presented or not self._can_transition():
            return False
        if self.mode == 'reconciliation' and period is None and (not compare):
            return True
        a = self.owner._timesheet_attempt
        if compare and (a is None or a.registration != 'committed'):
            return False
        previous = self.mode
        self.return_context = None
        if not self._transition('reconciliation'):
            return False
        self._recon_position = None
        self._switching_grid = previous == 'preview' and bool(self.sheet_grid.pages)
        if self._switching_grid:
            self._recon_position = self.sheet_grid.position()
        if period is not None:
            self.reconciliation_period.set(period)
        elif (self._switching_grid and self.current and self.reconciliation_applied is None
              and self.reconciliation_request is None):
            # Seed the first switch from the applied preview. Later visits own their draft.
            self.reconciliation_period.set(self.period.get())
            self.reconciliation_scope.set(self.scope.get())
            if self.period.get() == 'Custom':
                self.reconciliation_start.set(self.candidate.start_date)
                self.reconciliation_end.set(self.candidate.end_date)
            if self.candidate.selected_task_ids:
                self.reconciliation_tasks.selection_set(*self.candidate.selected_task_ids)
        if compare:
            self.reconciliation_source = a.candidate.export_id
            applied = deepcopy(self.reconciliation_applied)
            if applied is not None:
                applied['source_export_id'] = self.reconciliation_source
        else:
            applied = self.reconciliation_applied if previous != 'reconciliation' and period is None else None
        self.controls()
        return self.refresh_reconciliation(applied=applied)

    def refresh_reconciliation(self, *, applied=None):
        if self.disposed or self.mode != 'reconciliation' or self.is_busy() or not self.can_leave_attempt():
            return False
        if self._recon_position is None:
            self._recon_position = self.recon_grid.position()
        self.explanation.master.grid_remove()
        self._reconciliation_selection()
        self.reconciliation_current = False
        self.reconciliation_token = None
        try:
            if applied is None:
                period = {'This week': 'this_week', 'Last week': 'last_week', 'Custom': 'custom'}[self.reconciliation_period.get()]
                scope = {'All tasks': 'all', 'Selected tasks': 'selected'}[self.reconciliation_scope.get()]
                selected = tuple(sorted(k for k in self.reconciliation_tasks.selection() if k in self.task_names)) if scope == 'selected' else ()
                if scope == 'selected' and (not selected):
                    raise ValueError('Select at least one task')
                args = dict(period=period, scope_kind=scope, task_ids=selected, source_export_id=self.reconciliation_source)
                if period == 'custom':
                    args.update(start_date=self.reconciliation_start.get(), end_date=self.reconciliation_end.get())
            else:
                args = {k: deepcopy(v) for k, v in applied.items() if k != 'cutoff_utc_us'}
            self._reconciliation_applied_only = applied is not None
            self.reconciliation_token, self.reconciliation_request = self.owner._timesheet_read(self, 'polr_reconciliation', args)
            self.reconciliation_status.configure(text='Loading current reconciliation; any previous display retains its old as-of observation.')
            self.controls()
            return True
        except Exception as exc:
            return self.reconciliation_failure(exc)

    def receive_reconciliation(self, token, value):
        if self.disposed or self.owner.timesheet is not self or self.owner.dataset_id != self.dataset_id or (self.mode != 'reconciliation') or token is None or token != self.reconciliation_token:
            return
        self.reconciliation_token = None
        try:
            if isinstance(value, Outcome):
                raise value.error or ValueError('Reconciliation unavailable')
            request = self.reconciliation_request
            comparison = value['source_comparison']
            if value['dataset_id'] != self.owner.dataset_id or value['cutoff_utc_us'] != request['cutoff_utc_us'] or value['period'] != request['period'] or (value['scope_kind'] != request['scope_kind']) or (value['selected_task_ids'] != list(request['task_ids'])) or ((None if comparison is None else comparison['export_id']) != request['source_export_id']) or (request['period'] == 'custom' and (value['start_date'], value['end_date']) != (parse_date(request['start_date']).isoformat(), parse_date(request['end_date']).isoformat())):
                raise ValueError('Reconciliation session/observation/scope changed')
            first, last, weeks = resolve_period(request['period'], request.get('start_date'),
                request.get('end_date'), request['cutoff_utc_us'], self.owner.zone, value['week_start'])
            if (value['timezone'] != self.owner.zone.key or value['week_start'] != self.owner.state['week_start']
                    or (first.isoformat(), last.isoformat()) != (value['start_date'], value['end_date'])
                    or tuple(page.dates[0] for page in value['pages']) != weeks):
                raise ValueError('Reconciliation calendar changed')
            scope = 'All tasks' if value['scope_kind'] == 'all' else f"Selected tasks ({len(value['tasks'])})"
            cutoff = from_us(value['cutoff_utc_us']).astimezone(self.owner.zone)
            context = (f'Current   {first} – {last}   ·   {scope}   ·   As of {cutoff:%Y-%m-%d %H:%M %Z}   '
                       + value['timezone'] + ('   ·   Saved comparison' if comparison else ''))
            self.recon_grid.install(value['pages'], self._recon_position, switching=self._switching_grid)
            self.reconciliation_context.configure(text=context)
            self.reconciliation_status.configure(text='Draft retained. Apply / Refresh uses draft controls.'
                                                 if self._reconciliation_applied_only and (
                                                     self.reconciliation_period.get() != request['period'].replace('_', ' ').capitalize()
                                                     or self.reconciliation_scope.get().lower().split()[0] != request['scope_kind']
                                                     or self.reconciliation_start.get() != request.get('start_date', '')
                                                     or self.reconciliation_end.get() != request.get('end_date', '')
                                                     or self._reconciliation_selected != tuple(request['task_ids'])) else '')
            self.reconciliation_result = value
            self.reconciliation_applied = deepcopy(request)
            self._recon_position = None
            self._switching_grid = False
            self.reconciliation_current = True
            self.controls()
        except Exception as exc:
            self.recon_grid.clear()
            return self.reconciliation_failure(exc)

    def reconciliation_failure(self, exc):
        self.reconciliation_current = False
        self._switching_grid = False
        try:
            self.reconciliation_status.configure(text='Reconciliation unavailable. Check dates and scope, then Apply / Refresh.')
        except Exception as secondary:
            exc.add_note(f'Reconciliation diagnostic presentation failed: {secondary!r}')
        self.owner._diagnose(exc)
        self.reconciliation_controls()
        return False

    def _current_day(self):
        # A retained grid is also used for Return. It is not itself authority
        # to prefill a new review, copy a suggestion or inspect a prior.
        result = self.reconciliation_result
        grid = self.recon_grid
        if (self.mode != 'reconciliation' or not self.reconciliation_current
                or self.reconciliation_token is not None or self.disposed
                or self.owner.timesheet is not self or self.owner.dataset_id != self.dataset_id
                or not result or result['dataset_id'] != self.dataset_id
                or not self.reconciliation_applied or self.reconciliation_applied != self.reconciliation_request
                or result['cutoff_utc_us'] != self.reconciliation_applied['cutoff_utc_us']
                or grid.pages is not result['pages'] or not grid.laid_out):
            return None
        day = grid.visible_day()
        if (day and day.task_id in self.task_names
                and result['start_date'] <= day.date <= result['end_date']
                and (result['scope_kind'] == 'all' or day.task_id in result['selected_task_ids'])):
            return day
        return None

    def copy_suggested(self):
        if self.mode != 'reconciliation' or not self.reconciliation_current or self.is_busy():
            return False
        d = self._current_day()
        if d is None or d.status == 'UNAVAILABLE':
            return False
        try:
            text = quarter_text(d.quarters)
            self.window.clipboard_clear()
            self.window.clipboard_append(text)
            self.reconciliation_status.configure(text=f'Copied {text} h. No confirmation recorded.')
            return True
        except Exception as exc:
            return self.reconciliation_failure(exc)

    def review_current_confirmation(self):
        if self.mode != 'reconciliation' or not self.reconciliation_current or self.is_busy() or not self.can_leave_attempt():
            return False
        d = self._current_day()
        if not d or not d.batch_id:
            return False
        batch_id = d.batch_id
        if not self.confirmation_history():
            return False
        self.polr_batch_id = batch_id
        return self._read_polr('polr_batch', batch_id)

    def reconciliation_manual_action(self):
        if self.mode != 'reconciliation':
            return False
        # The Treeview virtual selection event may still be queued.
        self._reconciliation_selection()
        d = self._current_day()
        if not self.manual_polr():
            return False
        if d and d.task_id in self.polr_task_choices:
            self.polr_task_control.current(self.polr_task_choices.index(d.task_id))
            self.polr_date.set(d.date)
            return self.refresh_polr()
        return True

    def reconciliation_committed(self):
        if self.mode == 'reconciliation':
            self.refresh_reconciliation(applied=self.reconciliation_applied)
        elif self.reconciliation_result is not None:
            self.reconciliation_current = False

    def present(self):
        self.window.deiconify()

    def _mapped(self, event):
        if event.widget is not self.window or self.presented or self.disposed:
            return
        try:
            current = self.window.grab_current()
            parent = self.owner.root
            if current is not None and (current not in (self.window, parent) or current.grab_status() != 'local'):
                raise ValueError('Timesheet cannot replace an unrelated or global grab')
            if current is not self.window:
                self.window.grab_set()
            self.presented = True
            self.close_button.focus_set()
            self.owner._timesheet_presented(self)
            self.choices_token, _ = self.owner._timesheet_read(self, 'timesheet_tasks', None)
            if hasattr(self, '_reminder_period'):
                self.open_reconciliation(period=self._reminder_period)
        except Exception as primary:
            self.owner._timesheet_launch_failed(self, primary)

    def open_picker(self, variable):
        reconciliation = self.mode == 'reconciliation'
        if self.disposed or self.is_busy():
            return False
        if reconciliation:
            if self.reconciliation_period.get() != 'Custom' or not self.can_leave_attempt():
                return False
        elif self.period.get() != 'Custom' or self.is_locked():
            return False
        try:
            seed = parse_date(variable.get())
        except ValueError:
            if self.observation is None:
                self.observation = to_us(self.owner.now_utc())
            seed = from_us(self.observation).astimezone(self.owner.zone).date()
        self.close_picker()
        self.picker = ttk.LabelFrame(self.reconciliation_calendar_area if reconciliation else self.calendar_area, text='Choose a draft date')
        self.picker.grid()
        self._picker_variable, self._picker_month = (variable, seed.replace(day=1))
        self._draw_calendar()
        return True

    def _draw_calendar(self):
        for child in self.picker.winfo_children():
            child.destroy()
        month = self._picker_month
        self.previous_month = ttk.Button(self.picker, text='Previous month', command=lambda: self._move_month(-1))
        self.previous_month.grid(row=0, column=0, columnspan=2)
        ttk.Label(self.picker, text=f'{calendar.month_name[month.month]} {month.year:04d}').grid(row=0, column=2, columnspan=3)
        self.next_month = ttk.Button(self.picker, text='Next month', command=lambda: self._move_month(1))
        self.next_month.grid(row=0, column=5, columnspan=2)
        self.previous_month.configure(state='disabled' if month == date.min else 'normal')
        self.next_month.configure(state='disabled' if (month.year, month.month) == (9999, 12) else 'normal')
        for col, label in enumerate(calendar.day_abbr):
            ttk.Label(self.picker, text=label).grid(row=1, column=col)
        self.day_buttons = {}
        for row, week in enumerate(calendar.Calendar().monthdayscalendar(month.year, month.month), 2):
            for col, day in enumerate(week):
                if day:
                    button = ttk.Button(self.picker, text=str(day), width=4, command=lambda d=day: self._choose_day(d))
                    button.grid(row=row, column=col)
                    self.day_buttons[day] = button
        self.picker_cancel = ttk.Button(self.picker, text='Cancel', command=self.close_picker)
        self.picker_cancel.grid(row=8, column=0, columnspan=7)

    def _move_month(self, amount):
        if self.picker is None:
            return
        index = (self._picker_month.year - 1) * 12 + self._picker_month.month - 1 + amount
        if 0 <= index < 9999 * 12:
            self._picker_month = date(index // 12 + 1, index % 12 + 1, 1)
            self._draw_calendar()

    def _choose_day(self, day):
        if self.picker is not None:
            self._picker_variable.set(self._picker_month.replace(day=day).isoformat())
            self.close_picker()

    def close_picker(self):
        if self.picker is not None:
            self.picker.destroy()
            self.picker = None

    def _escape(self, event=None):
        if self.picker is not None:
            self.close_picker()
        else:
            self.close()
        return 'break'

    def close(self, *, primary=None, force=False):
        if self.disposed or self.window is None:
            return True
        if not force:
            if self.is_busy() or (self._review_active() and (not self._polr_completed)):
                return False
            attempt = self.owner._timesheet_attempt
            if attempt is not None and attempt.registration == 'unverified':
                self.status.configure(text='Registration unverified; Retry/Reconcile or explicitly exit the application.')
                return False
            if not self.confirm_leave():
                return False
        self._disposal_primary = primary
        error = None
        try:
            if self.window.grab_current() is self.window:
                self.window.grab_release()
        except Exception as exc:
            error = exc
        try:
            self.window.destroy()
        except Exception as exc:
            if error is None:
                raise
            error.add_note(f'Timesheet destruction also failed: {exc!r}')
        if error is not None:
            raise error
        return True

    def _destroyed(self, event):
        if event.widget is self.window and (not self.disposed):
            self.disposed, self.presented, self.current = (True, False, False)
            self.picker = None
            self.preview_token = self.choices_token = None
            self.polr_tokens.clear()
            self._read_contexts.clear()
            self.return_context = None
            self.saved_token = self.reconciliation_token = None
            if self._constructed:
                self.owner._timesheet_disposed(self, self._disposal_primary)
