"""Connected tests exercise the production worker, window, canvas and file actions."""
import os
from pathlib import Path
import time

import pytest
from chronicle.app import ChronicleApp
from chronicle.launcher_selection import Locations
from chronicle.records import Outcome
from chronicle.startup import StartupWindow
from chronicle.timekeeping import from_us
from chronicle.worker import DatabaseWorker, Message
from report_example import example, CUTOFF
from test_ui import root, ordinary, pump, settled, sheet, project, task, submit, facts
from conftest import uid


def capture(window, name):
    # Optional test-only evidence capture on a dedicated X display.
    if 'CHRONICLE_CAPTURE' in os.environ:
        from PIL import ImageGrab
        directory = Path(os.environ['CHRONICLE_CAPTURE'])
        directory.mkdir(exist_ok=True)
        window.update()
        time.sleep(.1)
        window.update()
        x, y = window.winfo_rootx(), window.winfo_rooty()
        w, h = window.winfo_width(), window.winfo_height()
        ImageGrab.grab((x, y, x+w, y+h), xdisplay=os.environ['DISPLAY']).save(directory/f'{name}-{w}x{h}.png')


def click(grid, key, day, lane=0):
    index = grid.positions['task', key]
    y = grid.header + (index-grid.offset)*grid.row_height + grid.row_height//2
    x = grid.left + grid.col*day + grid.col*(1+lane*2)//4 - grid.pan
    assert y < grid.bottom and x < grid.canvas.winfo_width()
    grid.canvas.event_generate('<Button-1>', x=x, y=y)
    grid.update()


def keypress(grid, key):
    grid.canvas.event_generate('<KeyPress-' + key + '>')
    grid.update()


@pytest.fixture
def chicago(root, client, tmp_path):
    keys = example(client)
    yield from connected(root, client, tmp_path, keys)


def connected(root, client, tmp_path, keys):
    directory = client.store.directory
    client.store.close()
    places = Locations(directory, tmp_path/'selection.json')
    flow = StartupWindow(root, app_factory=ChronicleApp, worker_factory=DatabaseWorker, locations=places)
    try:
        pump(root, lambda: flow.discover_id is None)
        flow.begin(directory, create=False, timezone=None)
        pump(root, lambda: flow.app is not None and flow.app.state.get('report') is not None)
        app = flow.app
        app.now_utc = lambda: from_us(CUTOFF)
        app.refresh()
        settled(app)
        yield app, keys
    finally:
        if flow.worker and flow.worker.is_alive():
            flow.worker.requests.put(Message('shutdown'))
            flow.worker.join(15)
            assert not flow.worker.is_alive()


def test_chicago_grids_and_actual_file(chicago, tmp_path, monkeypatch):
    app, keys = chicago
    s = sheet(app)
    assert not s.tasks.winfo_ismapped() and not s.dates.winfo_ismapped()
    assert not s.save_button.winfo_ismapped()
    s.preview_button.invoke()
    pump(app.root, lambda: s.current)
    preview, grid = s.candidate, s.sheet_grid
    bench, debug = keys['Bench test'], keys['Debug']
    for size in ('980x740', '800x620'):
        s.window.geometry(size)
        app.root.update()
        assert grid.canvas.winfo_ismapped() and not s.report.winfo_ismapped()
        for button in (s.manual_polr_button, s.save_button):
            assert button.winfo_ismapped() and button.winfo_width() >= button.winfo_reqwidth()
        assert len(grid.canvas.find_withtag('date')) == 8
        assert grid.viewport >= 8*grid.col and grid.capacity >= 10
        click(grid, bench, 1)
        assert grid.selection == (bench, '2026-10-20')
        capture(s.window, 'timesheet')
        s.reconciliation_button.invoke()
        pump(app.root, lambda: s.reconciliation_current)
        g = s.recon_grid
        app.root.update()
        assert g.selection == grid.selection and g.page.amount == grid.page.amount
        assert g.viewport >= 8*g.col and g.capacity >= 10, (g.viewport, g.col, g.capacity)
        assert [g.canvas.itemcget(i, 'text') for i in g.canvas.find_withtag('date')] == [
            'Mon 19', 'Tue 20', 'Wed 21', 'Thu 22', 'Fri 23', 'Sat 24', 'Sun 25', 'Week']
        assert len(g.canvas.find_withtag('mismatch')) == len(g.canvas.find_withtag('unknown')) == 2
        assert {'#00695c', '#315aa3'} <= {g.canvas.itemcget(i, 'fill') for i in g.canvas.find_all()
                                       if g.canvas.type(i) == 'text'}
        capture(s.window, 'reconciliation')
        for lane in (0, 1):
            click(g, bench, 1, lane)
            assert g.selected.task_id == bench and g.selected.date == '2026-10-20'
            assert '+0.25' in g.detail.cget('text')
            s.reconciliation_copy.invoke()
            assert s.window.clipboard_get() == '2.50'
            click(g, bench, 2, lane)
            assert g.selected is None and not s.copy_suggested()
        click(g, debug, 4)
        assert '−0.50' in g.detail.cget('text')
        click(g, debug, 7)
        assert not g.selected and not s.copy_suggested()
        click(g, bench, 1)
        assert g.canvas.focus_get() is g.canvas
        keypress(g, 'Up')
        assert g.selection == (keys['Wiring'], None) and not s.copy_suggested()
        keypress(g, 'Down')
        keypress(g, 'Left')
        keypress(g, 'Return')
        assert g.selection == (bench, '2026-10-19')
        keypress(g, 'Right')
        keypress(g, 'Return')
        assert g.selection == (bench, '2026-10-20')
        g.toggle.invoke()
        app.root.update()
        assert keys['Wiring'] not in g.by_id and g.selected.gap == 25
        assert g.page.amount.quarters == 48 and '16.25' in g.suggested.cget('text')
        capture(s.window, 'needs-review')
        s.timesheet_button.invoke()
        app.root.update()
        assert s.candidate is preview and s.current and grid.selected.task_id == bench
        click(grid, keys['Wiring'], 1)
        s.reconciliation_button.invoke()
        pump(app.root, lambda: s.reconciliation_current)
        assert not g.review.get() and g.selected.task_id == keys['Wiring']
        s.timesheet_button.invoke()
        app.root.update()
    grid.collapse.invoke()
    assert not grid.selection and len(grid.rows) == 2
    grid.canvas.focus_set()
    app.root.update()
    keypress(grid, 'Down')
    keypress(grid, 'space')
    assert len(grid.rows) == 4
    grid.expand.invoke()
    assert len(grid.rows) == 10
    s.text_button.invoke()
    app.root.update()
    assert s.report.get('1.0', 'end-1c') == preview.report_text and s.report['state'] == 'disabled'
    target = tmp_path/'Chronicle-POL-R-2026-10-19.txt'
    monkeypatch.setattr('chronicle.timesheet_window.filedialog.asksaveasfilename', lambda **kw: str(target))
    s.save_button.invoke()
    pump(app.root, lambda: app._timesheet_attempt and app._timesheet_attempt.saved_path)
    assert target.read_bytes() == preview.report_utf8
    if 'CHRONICLE_CAPTURE' in os.environ:
        (Path(os.environ['CHRONICLE_CAPTURE'])/target.name).write_bytes(target.read_bytes())
    settled(app)
    assert s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    assert len(s.polr_mapping) == len(preview.cells)
    assert len(s.polr_selected) == 13 and len(s.polr_tree.get_children()) == 13
    assert s.polr_selected == {(c.task_id, c.work_date) for c in preview.cells if c.suggested_quarters}
    s.reveal_button.invoke()
    assert len(s.polr_tree.get_children()) == len(preview.cells)
    k = keys['PCB layout'], '2026-10-22'
    assert s.toggle_polr_cell(k)
    s.reveal_button.invoke()
    assert k in s.polr_selected and len(s.polr_tree.get_children()) == 14
    assert s.defer_polr()
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    s.compare_reconciliation_button.invoke()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.reconciliation_result['source_comparison']['export_id'] == preview.export_id
    s.differences_button.invoke()
    assert 'No differences.' in s.explanation.get('1.0', 'end')
    s.differences_button.invoke()
    app.root.update()
    click(s.recon_grid, bench, 1)
    for button in s.reconciliation_actions:
        assert button.winfo_ismapped() and button.winfo_width() >= button.winfo_reqwidth()
        assert button.winfo_rootx()+button.winfo_width() <= s.window.winfo_rootx()+s.window.winfo_width()
    assert s.close() and not app.root.errors


def test_picker_partial_paging_scroll_and_stale_results(ordinary):
    app, _, _ = ordinary
    p = project(app)
    parent = task(app, p, name='Parent')
    submit(app, 'add_date_only_work', task_id=parent, entry_id=uid(), work_date='2026-10-19',
           duration_text='0:01', comment='Prior leaf')
    leaf = task(app, p, parent, name='Very long label ' * 40 + 'end')
    for day in ('2026-10-19', '2026-10-28'):
        submit(app, 'add_date_only_work', task_id=leaf, entry_id=uid(), work_date=day,
               duration_text='123456:05', comment='Scrolling')
    s = sheet(app)
    s.window.geometry('800x620')
    s.period.set('Custom')
    s.scope.set('Selected tasks')
    app.root.update()
    assert s.tasks.winfo_ismapped() and s.dates.winfo_ismapped()
    assert s.tasks.parent(leaf) == parent
    assert s.open_picker(s.start)
    s.day_buttons[19].invoke()
    s.end.set('2026-10-28')
    assert s.start.get() == '2026-10-19'
    s.tasks.selection_set(s.tasks.parent(parent))
    app.root.update()
    assert not s.refresh_preview() and not s.current
    s.tasks.selection_set(parent, leaf)
    app.root.update()
    assert s.refresh_preview()
    pump(app.root, lambda: s.current)
    grid = s.sheet_grid
    app.root.update()
    c = s.candidate
    assert set(c.selected_task_ids) == {parent, leaf} and len(c.cells) == 20
    assert len(grid.pages) == 2 and grid.page.partial and grid.names.winfo_ismapped()
    assert grid.page.included == (False, True, True, True, True, True, True)
    click(grid, parent, 1)
    assert grid.selected.task_id == parent
    click(grid, leaf, 1)
    grid.canvas.event_generate('<Button-1>', x=23, y=grid.header+grid.row_height+10)
    app.root.update()
    assert not grid.selection and leaf not in grid.by_id
    grid.expand.invoke()
    grid.pan_names('moveto', '1')
    assert grid.name_pan and any('end' in grid.canvas.itemcget(i, 'text')
                                 and 10 < grid.canvas.bbox(i)[2] <= grid.left
                                 for i in grid.canvas.find_all() if grid.canvas.type(i) == 'text')
    grid.pan_names('moveto', '0')
    grid.next.invoke()
    app.root.update()
    assert grid.page.dates[0] == '2026-10-25' and grid.by_id[leaf].days[3].actual_us
    assert not grid.by_id.get(parent) and s.current and s.candidate is c
    click(grid, leaf, 3)
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.recon_grid.index == 1 and s.recon_grid.selection == (leaf, '2026-10-28')
    assert set(s.reconciliation_applied['task_ids']) == {parent, leaf}
    assert s.show_timesheet()
    app.root.update()
    assert grid.index == 1 and grid.selection == (leaf, '2026-10-28')
    grid.previous.invoke()
    assert grid.index == 0
    assert s.refresh_preview()
    old = s.preview_token
    s.start.set('2026-10-20')
    s.receive_preview(old, c)
    assert not s.current and not s.save()
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    assert g.col*8 > g.viewport
    g.pan_cells('moveto', '1')
    assert g.pan > 0
    g.pan_cells('moveto', '0')
    click(g, leaf, 1, 1)
    s.details_button.invoke()
    assert 'Daily Delta Unknown' in s.explanation.get('1.0', 'end')
    assert s.refresh_reconciliation()
    token = s.reconciliation_token
    result = s.reconciliation_result
    s.receive_reconciliation(token, Outcome('unavailable', error=ValueError('Test read refused')))
    s.receive_reconciliation(token, result)
    assert not s.reconciliation_current and not s.copy_suggested()
    assert 'unavailable' in s.reconciliation_status.cget('text')
    assert s.close()
    assert [str(exc) for exc in app.root.errors] == ['Select at least one task', 'Test read refused']


def test_connected_manual_confirmation_and_current_batch(chicago):
    app, keys = chicago
    s = sheet(app)
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    app.root.update()
    click(g, keys['Debug'], 4, 1)
    s.reconciliation_confirm.invoke()
    pump(app.root, lambda: not s.polr_tokens)
    assert keys['Debug'] in s.polr_detail.get('1.0', 'end')
    assert s.defer_polr()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.recon_grid.selection == (keys['Debug'], '2026-10-23')
    g.toggle.invoke()
    app.root.update()
    click(g, keys['Bench test'], 1)
    s.reconciliation_manual.invoke()
    pump(app.root, lambda: s.polr_ready)
    assert s.polr_manual_key == (keys['Bench test'], '2026-10-20')
    s.polr_hours.set('2.50')
    assert s.confirm_polr()
    req = app.pending
    pump(app.root, lambda: app.pending is None and s._polr_completed and not s.polr_tokens)
    assert req.args()['batch_id'] in s.polr_status.cget('text')
    assert not s.refresh_polr() and not s.confirm_polr()
    assert s.defer_polr()
    pump(app.root, lambda: s.reconciliation_current)
    assert not g.selection and keys['Bench test'] not in g.by_id
    assert g.pages[0].counts()['MISMATCH'] == 1 and not s.copy_suggested()
    assert s.close() and not app.root.errors


def test_connected_scroll_and_header_alignment(chicago):
    app, _ = chicago
    s = sheet(app)
    s.window.geometry('800x620')
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    s.reconciliation_period.set('Custom')
    s.reconciliation_start.set('2026-10-19')
    s.reconciliation_end.set('2026-10-25')
    s.reconciliation_scope.set('Selected tasks')
    s.reconciliation_tasks.selection_set(*s.task_names)
    app.root.update()
    s.reconciliation_apply.invoke()
    pump(app.root, lambda: s.reconciliation_current)
    app.root.update()
    assert g.capacity < len(g.rows)
    g.canvas.focus_set()
    app.root.update()
    for _ in range(5):
        keypress(g, 'Down')
    assert g.offset > 0 and g.positions[g.cursor]-g.offset < g.capacity
    assert g.by_id[g.selection[0]].label.text == 'Bench test'
    headings = [g.canvas.coords(i) for i in g.canvas.find_withtag('date')]
    g.scroll('moveto', '0')
    assert g.offset == 0 and headings == [g.canvas.coords(i) for i in g.canvas.find_withtag('date')]
    g.canvas.event_generate('<Button-1>', x=25, y=g.header+8)
    assert not g.selection and not s.copy_suggested()
    g.expand.invoke()
    g.scroll('moveto', '1')
    click(g, next(k for k, r in g.by_id.items() if r.label.text == 'Bench test'), 1)
    assert g.selected.gap == 25
    g.scroll('moveto', '0')
    assert g.selected and not g.visible_day()
    assert s.reconciliation_manual_action()
    assert s.polr_task_control.current() == -1 and not s.polr_tokens
    assert s.defer_polr()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.close() and not app.root.errors


@pytest.mark.parametrize('first', [1, 2], ids=['pair', 'third'])
def test_duplicate_selection_and_explicit_confirmation(ordinary, tmp_path, monkeypatch, first):
    app, _, _ = ordinary
    p = project(app, name='Machine')
    keys = [task(app, p, name='Debug') for _ in range(3)]
    for k, minutes in zip(keys, (15, 30, 45)):
        submit(app, 'add_date_only_work', task_id=k, entry_id=uid(), work_date='2026-10-19',
               duration_text=f'0:{minutes}', comment='Recorded')
    s = sheet(app)
    s.scope.set('Selected tasks')
    app.root.update()
    assert [s.tasks.item(k, 'text') for k in keys] == ['Debug [1]', 'Debug [2]', 'Debug [3]']
    selected = keys[first:]
    s.tasks.selection_set(*selected)
    app.root.update()
    assert s.refresh_preview()
    pump(app.root, lambda: s.current)
    for k in selected:
        row = s.sheet_grid.by_id[k]
        assert (row.label.text, row.amount.quarters) == (s.tasks.item(k, 'text'), keys.index(k)+1)
    assert set(s.sheet_grid.by_id) == set(selected)
    assert all(k not in str(s.candidate.content()) for k in keys[:first])
    prefix = 'duplicate' if first == 1 else 'third'
    click(s.sheet_grid, keys[2], 1)
    s.tasks.see(keys[2])
    capture(s.window, prefix + '-selection')
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    g.toggle.invoke()
    app.root.update()
    assert set(g.by_id) == set(selected)
    for i in range(first, 3):
        assert g.by_id[keys[i]].label.text == s.reconciliation_tasks.item(keys[i], 'text') == f'Debug [{i+1}]'
        assert g.by_id[keys[i]].days[1].quarters == i+1
    click(g, keys[2], 1, 1)
    s.reconciliation_tasks.see(keys[2])
    capture(s.window, prefix + '-reconciliation')
    s.reconciliation_manual.invoke()
    pump(app.root, lambda: s.polr_ready)
    assert s.polr_task.get() == 'Debug [3]' and s.polr_manual_key == (keys[2], '2026-10-19')
    assert 'Debug [3]' in s.polr_detail.get('1.0', 'end')
    assert 'Current value reviewed' in s.polr_status.cget('text')
    assert s.polr_detail.xview() == (0.0, 1.0)
    capture(s.window, prefix + '-manual')
    s.polr_date.set('2026-10-20')
    assert not s.polr_detail.get('1.0', 'end-1c') and not s.polr_manual_key
    assert not s.polr_ready and not s.confirm_polr()
    assert s.defer_polr()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.show_timesheet()
    target = tmp_path/('Selected-Debug.txt' if first == 1 else 'Third-Debug.txt')
    monkeypatch.setattr('chronicle.timesheet_window.filedialog.asksaveasfilename', lambda **kw: str(target))
    assert s.save()
    pump(app.root, lambda: app._timesheet_attempt and app._timesheet_attempt.saved_path)
    settled(app)
    assert target.read_bytes() == s.candidate.report_utf8
    text = target.read_text(encoding='utf-8')
    for i in range(3):
        assert text.count(f'Debug [{i+1}]') == (2 if i >= first else 0)
    if 'CHRONICLE_CAPTURE' in os.environ:
        (Path(os.environ['CHRONICLE_CAPTURE'])/target.name).write_bytes(target.read_bytes())
    assert s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    for handle in s.polr_tree.get_children():
        row = s.polr_mapping[handle]
        assert s.polr_tree.set(handle, 'task') == f"Debug [{keys.index(row['task_id'])+1}]"
    capture(s.window, prefix + '-saved')
    assert s.polr_selected == {(k, '2026-10-19') for k in selected}
    if first == 1:
        assert s.toggle_polr_cell((keys[1], '2026-10-19'))
    assert s.polr_selected == {(keys[2], '2026-10-19')}
    assert s.confirm_polr()
    batch = app.pending.args()['batch_id']
    pump(app.root, lambda: app.pending is None and s._polr_completed and not s.polr_tokens)
    assert batch in s.polr_status.cget('text') and not s.confirm_polr()
    import sqlite3
    file = Path(app.worker.directory)/'chronicle.sqlite3'
    db = sqlite3.connect(file.as_uri()+'?mode=ro', uri=True)
    try:
        assert db.execute('SELECT task_id,work_date,confirmed_quarters,batch_id FROM polr_confirmation_cells').fetchall() == [
            (keys[2], '2026-10-19', 3, batch)]
    finally:
        db.close()
    assert s.defer_polr() and s.close() and not app.root.errors


@pytest.mark.parametrize('cause', ['period', 'tasks', 'pending', 'error'])
def test_no_stale_manual_prefill(chicago, cause):
    app, keys = chicago
    s = sheet(app)
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    before = facts(app)
    g = s.recon_grid
    click(g, keys['Bench test'], 1, 1)
    pair = g.selection
    assert pair == (keys['Bench test'], '2026-10-20')
    old = s.reconciliation_result
    if cause == 'period':
        s.reconciliation_period.set('Last week')
    elif cause == 'tasks':
        s.reconciliation_scope.set('Selected tasks')
        s.reconciliation_tasks.selection_set(keys['Debug'])
        app.root.update()
    else:
        assert s.refresh_reconciliation()
        token = s.reconciliation_token
        if cause == 'error':
            s.receive_reconciliation(token, Outcome('unavailable', error=ValueError('Refused read')))
    assert not s.reconciliation_current and not s.copy_suggested()
    if cause == 'pending':
        assert s.reconciliation_manual_action()
    else:
        s.reconciliation_manual.invoke()
    assert s.mode == 'confirmation_manual'
    assert not s.polr_tokens and not s.polr_ready and not s.polr_context
    assert s.polr_task_control.current() == -1 and s.polr_date.get() != pair[1]
    assert not s.confirm_polr()
    if cause in ('pending', 'error'):
        s.receive_reconciliation(token, old)
        assert s.mode == 'confirmation_manual' and not s.polr_ready
    assert s.defer_polr()
    pump(app.root, lambda: s.reconciliation_current)
    assert s.reconciliation_applied['period'] == 'this_week'
    assert s.reconciliation_applied['scope_kind'] == 'all'
    if cause == 'period':
        assert s.reconciliation_period.get() == 'Last week'
    if cause == 'tasks':
        assert s.reconciliation_tasks.selection() == (keys['Debug'],)
    assert g.selection == pair and facts(app) == before
    assert s.close()
    assert [str(e) for e in app.root.errors] == (['Refused read'] if cause == 'error' else [])


def placeholder_events(grid):
    c = grid.canvas
    c.focus_set()
    grid.update()
    for y in (3, c.winfo_height()//2):
        c.event_generate('<Button-1>', x=90, y=y)
    for key in ('Up', 'Down', 'Left', 'Right', 'space', 'Return'):
        keypress(grid, key)
    c.event_generate('<MouseWheel>', delta=-120)
    c.event_generate('<Button-4>')
    grid.scroll('moveto', '1')
    grid.pan_cells('scroll', '1', 'pages')
    grid.pan_names('moveto', '0.5')
    grid.update()
    assert not grid.selection and grid.selected is None and not grid.cursor


def test_native_placeholders_and_recovery(ordinary):
    app, _, _ = ordinary
    s = sheet(app)
    s.window.clipboard_clear()
    s.window.clipboard_append('unchanged')
    before = facts(app)
    g = s.sheet_grid
    placeholder_events(g)
    assert not app.root.errors
    assert s.refresh_preview()
    s.receive_preview(s.preview_token, Outcome('unavailable', error=ValueError('Refused preview')))
    placeholder_events(g)
    assert s.refresh_preview()
    pump(app.root, lambda: s.current)
    assert not g.page.rows
    placeholder_events(g)
    assert s.new_preview()
    placeholder_events(g)
    assert s.open_reconciliation()
    s.receive_reconciliation(s.reconciliation_token, Outcome('unavailable', error=ValueError('Refused first read')))
    placeholder_events(s.recon_grid)
    assert s.refresh_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    assert not s.recon_grid.page.rows
    placeholder_events(s.recon_grid)
    assert not s.copy_suggested() and s.window.clipboard_get() == 'unchanged' and facts(app) == before
    assert s.close()
    assert [str(e) for e in app.root.errors] == ['Refused preview', 'Refused first read']


def test_failed_grid_install_invalidates_lookup_and_recovers(ordinary, monkeypatch):
    app, _, _ = ordinary
    k = task(app, project(app))
    submit(app, 'add_date_only_work', task_id=k, entry_id=uid(), work_date='2026-10-19',
           duration_text='0:30', comment='Recorded')
    s = sheet(app)
    assert s.open_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    click(g, k, 1)
    before = facts(app)
    with monkeypatch.context() as patch:
        def refuse():
            raise ValueError('Refused layout')
        patch.setattr(g, '_measure', refuse)
        assert s.refresh_reconciliation()
        pump(app.root, lambda: not s.reconciliation_token)
    assert not s.reconciliation_current and not g.pages and not g.by_id and not g.positions
    assert not g.detail.cget('text') and not s.copy_suggested()
    placeholder_events(g)
    assert s.refresh_reconciliation()
    pump(app.root, lambda: s.reconciliation_current)
    for lane in (0, 1):
        click(g, k, 1, lane)
        assert g.selected.task_id == k and g.selected.date == '2026-10-19'
    assert facts(app) == before and s.close()
    assert [str(e) for e in app.root.errors] == ['Refused layout']


@pytest.fixture
def renamed(root, client, tmp_path):
    h = client
    h.send('set_week_start', week_start=0, expected_week_start=6)
    p = h.project(name='Machine')
    q = h.project(name='Workshop')
    _, _, k = [h.task(p, name='Debug') for _ in range(3)]
    h.dated(k, '0:45')
    saved = h.export(k)
    h.manual(k, 2)
    h.send('move_task_branch', **h.move_args(k, q))
    h.send('rename_task', task_id=k, expected_version=2, name='Rework')
    yield from connected(root, client, tmp_path, (k, saved))


def test_source_and_comparison_distinguish_renamed_branch(renamed):
    app, (k, saved) = renamed
    s = sheet(app)
    assert s.saved_reports()
    pump(app.root, lambda: s.saved_ready)
    s.saved_list.selection_set(saved.export_id)
    assert s.load_saved()
    pump(app.root, lambda: s.mode == 'preview' and s.candidate is not None)
    assert s.sheet_grid.by_id[k].label.text == 'Debug [3]' and s.task_names[k] == 'Rework'
    assert s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    pair = (k, '2026-10-19')
    assert pair in s.polr_acks and not s.polr_acks[pair][0].get()
    row, = s.polr_tree.get_children()

    def both(text):
        assert k not in text
        for part in ('Machine', 'Debug [3]', 'Rework', 'Workshop'):
            assert part in text

    both(s.polr_tree.set(row, 'task'))
    both(s.polr_acks[pair][1].cget('text'))
    capture(s.window, 'renamed-review')
    assert s.defer_polr() and s.open_reconciliation(compare=True)
    pump(app.root, lambda: s.reconciliation_current)
    g = s.recon_grid
    click(g, k, g.page.dates.index(pair[1]))
    for differences in (False, True):
        s._details(differences)
        both(s.explanation.get('1.0', 'end'))
    assert s.show_timesheet() and s.new_preview()
    for grid in (s.sheet_grid, g):
        assert not grid.by_id and not grid.detail.cget('text')
        placeholder_events(grid)
    assert s.close() and not app.root.errors


def capture_sizes(s, name):
    for size in ('980x740', '800x620'):
        s.window.geometry(size)
        s.window.update()
        assert (s.window.winfo_width(), s.window.winfo_height()) == tuple(map(int, size.split('x')))
        capture(s.window, name)


def reopen_report(app, saved):
    s = sheet(app)
    assert s.saved_reports()
    pump(app.root, lambda: s.saved_ready)
    s.saved_list.selection_set(saved.export_id)
    assert s.load_saved()
    pump(app.root, lambda: s.mode == 'preview' and s.candidate is not None)
    assert s.candidate == saved
    return s


@pytest.fixture
def later_duplicate(root, client, tmp_path):
    h = client
    h.send('set_week_start', week_start=0, expected_week_start=6)
    p, q = h.project(name='Controls'), h.project(name='Power')
    k = h.task(p, name='Debug')
    h.dated(k, '0:45')
    saved = h.export(k)
    other = h.task(q, name='Debug')
    h.dated(other, '0:30')
    h.manual(k, 2)
    yield from connected(root, h, tmp_path, (saved, k, other))


def test_new_ambiguity_after_save(later_duplicate):
    app, (saved, k, other) = later_duplicate
    before = facts(app)
    s = reopen_report(app, saved)
    assert s.manual_polr()
    choices = dict(zip(s.polr_task_choices, s.polr_task_control['values']))
    assert '"Controls"' in choices[k] and '"Power"' in choices[other]
    assert s.defer_polr() and s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    row, = s.polr_tree.get_children()
    assert s.polr_tree.set(row, 'task') == choices[k]
    assert 'Now' not in choices[k] and k not in choices[k]
    cell = (k, '2026-10-19')
    checked, ack = s.polr_acks[cell]
    assert not checked.get() and choices[k] in ack.cget('text')
    capture_sizes(s, 'debug-after-save')
    assert s.defer_polr() and s.open_reconciliation(compare=True)
    pump(app.root, lambda: s.reconciliation_current)
    click(s.recon_grid, k, 0)
    for differences in (False, True):
        s._details(differences)
        assert choices[k] in s.explanation.get('1.0', 'end')
    assert s.candidate.report_utf8 == saved.report_utf8 and before == facts(app)
    assert s.close() and not app.root.errors


@pytest.fixture
def distinct_branches(root, client, tmp_path):
    h = client
    p = h.project(name='Controls')
    child = h.project(p, name='Motor')
    literal = h.project(name='Motor under Controls')
    a, b = [h.task(q, name='Bench') for q in (child, literal)]
    for k in (a, b):
        h.dated(k, '0:45')
    saved = h.export()
    yield from connected(root, h, tmp_path, (saved, a, b))


def verify_one_cell(app, batch, key, quarters, label):
    import json
    import sqlite3
    path = Path(app.worker.directory)/'chronicle.sqlite3'
    conn = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    try:
        rows = conn.execute('SELECT task_id,work_date,confirmed_quarters FROM polr_confirmation_cells '
                            'WHERE batch_id=?', (batch,)).fetchall()
        assert rows == [(key, '2026-10-19', quarters)]
        if 'CHRONICLE_CAPTURE' in os.environ:
            with (Path(os.environ['CHRONICLE_CAPTURE'])/'confirmed-cells.txt').open('a', encoding='utf-8') as out:
                print(json.dumps(dict(label=label, batch=batch, expected_task=key, stored=rows)), file=out)
    finally:
        conn.close()


def test_distinct_bench_choices_and_durable_cells(distinct_branches):
    app, (saved, a, b) = distinct_branches
    s = reopen_report(app, saved)
    for key, caption in ((a, 'nested'), (b, 'literal')):
        assert s.manual_polr()
        control = s.polr_task_control
        names = dict(zip(s.polr_task_choices, control['values']))
        assert names[a] != names[b] and '"Motor"' in names[a] and '"Motor under Controls"' in names[b]
        control.current(control['values'].index(names[key]))
        s.polr_date.set('2026-10-19')
        assert s.refresh_polr()
        pump(app.root, lambda: s.polr_ready)
        assert s.polr_manual_key == (key, '2026-10-19')
        assert names[key] in s.polr_detail.get('1.0', 'end') and key not in names[key]
        s.polr_hours.set('0.75')
        capture_sizes(s, 'bench-' + caption)
        assert s.confirm_polr()
        batch = app.pending.args()['batch_id']
        pump(app.root, lambda: not app.pending and s._polr_completed and not s.polr_tokens)
        assert batch in s.polr_status.cget('text')
        verify_one_cell(app, batch, key, 3, names[key])
        if key == a:
            capture_sizes(s, 'bench-confirmed')
        assert s.defer_polr()
    assert s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    rows = {s.polr_mapping[r]['task_id']: s.polr_tree.set(r, 'task') for r in s.polr_tree.get_children()}
    assert rows == names
    capture_sizes(s, 'bench-saved')
    assert s.toggle_polr_cell((a, '2026-10-19'))
    assert s.polr_selected == {(b, '2026-10-19')} and s.confirm_polr()
    batch = app.pending.args()['batch_id']
    pump(app.root, lambda: not app.pending and s._polr_completed and not s.polr_tokens)
    verify_one_cell(app, batch, b, 3, rows[b])
    assert s.defer_polr() and s.close() and not app.root.errors


@pytest.fixture
def archive_choices(root, client, tmp_path):
    h = client
    p = h.project(name='Machine')
    a, b = [h.task(p, name=n) for n in ('Debug', 'Debug (archived)')]
    q = h.project(name='Retired')
    child = h.task(q, name='Calibration')
    h.lifecycle('task', a)
    h.lifecycle('project', q)
    yield from connected(root, h, tmp_path, (a, b, child))


def test_separate_archive_status_in_both_pickers(archive_choices):
    app, (archived, literal, inherited) = archive_choices
    s = sheet(app)
    before = facts(app)
    for tree, scope, name in ((s.tasks, s.scope, 'timesheet'),
                              (s.reconciliation_tasks, s.reconciliation_scope, 'reconciliation')):
        if name == 'reconciliation':
            assert s.open_reconciliation()
            pump(app.root, lambda: s.reconciliation_current)
        scope.set('Selected tasks')
        app.root.update()
        assert tree.item(archived, 'text') == 'Debug' and tree.item(literal, 'text') == 'Debug (archived)'
        assert tree.set(archived, 'status') == tree.set(inherited, 'status') == 'Archived'
        assert tree.set(literal, 'status') == ''
        tree.focus_set()
        tree.see(archived)
        app.root.update()
        x, y, w, h = tree.bbox(archived, 'status')
        assert w > 0 and x + w <= tree.winfo_width()
        tree.event_generate('<Button-1>', x=x+5, y=y+h//2)
        tree.event_generate('<ButtonRelease-1>', x=x+5, y=y+h//2)
        app.root.update()
        assert tree.selection() == (archived,)
        tree.event_generate('<KeyPress-Down>')
        app.root.update()
        assert tree.selection() == (literal,)
        capture_sizes(s, 'archive-' + name)
        tree.see(inherited)
        app.root.update()
        assert tree.bbox(inherited, 'status')
        tree.selection_set(tree.parent(inherited))
        app.root.update()
        assert not tree.selection()
    assert facts(app) == before and s.close() and not app.root.errors


def test_registration_acknowledgement_needs_context_digest(ordinary, tmp_path, monkeypatch):
    app, _, _ = ordinary
    s = sheet(app)
    assert s.refresh_preview()
    pump(app.root, lambda: s.current)
    original = app._timesheet_registration_result

    def incomplete(request, token, result):
        payload = dict(result.result)
        payload.pop('report_context_sha256', None)
        original(request, token, Outcome(result.status, payload))

    dest = tmp_path/'after-verification.txt'
    monkeypatch.setattr('chronicle.timesheet_window.filedialog.asksaveasfilename', lambda **kw: str(dest))
    with monkeypatch.context() as patch:
        patch.setattr(app, '_timesheet_registration_result', incomplete)
        assert s.save()
        pump(app.root, lambda: app._timesheet_attempt.registration in ('unverified', 'committed'))
    attempt = app._timesheet_attempt
    assert attempt.registration == 'unverified' and app.pending is attempt.request and not dest.exists()
    assert app.root.errors == [attempt.error]
    assert app._timesheet_retry_registration()
    pump(app.root, lambda: attempt.saved_path)
    assert dest.read_bytes() == attempt.candidate.report_utf8
    assert len(facts(app)['timesheet_exports']) == 1 and s.close()


@pytest.fixture
def moved_bench(root, client, tmp_path):
    h = client
    controls = h.project(name='Controls')
    motor = h.project(controls, name='Motor')
    literal = h.project(name='Motor under Controls')
    key = h.task(motor, name='Bench')
    h.dated(key, '0:45')
    saved = h.export(key)
    h.send('move_task_branch', **h.move_args(key, literal))
    nested = h.task(motor, name='Bench')
    special = h.task(h.project(name='Motor "A" \\ bench'), name='Bench')
    imitation = h.task(controls, name='Bench  (in "Motor" under "Controls")')
    yield from connected(root, h, tmp_path, (saved, key, nested, special, imitation))


def test_typed_move_and_escaped_manual_choices(moved_bench):
    app, (saved, key, nested, special, imitation) = moved_bench
    s = reopen_report(app, saved)
    before = facts(app)
    assert s.manual_polr()
    control = s.polr_task_control
    names = dict(zip(s.polr_task_choices, control['values']))
    assert len(set(names.values())) == 4
    assert names[nested] == 'Bench  (in "Motor" under "Controls")'
    assert names[key] == 'Bench  (in "Motor under Controls")'
    assert names[special] == r'Bench  (in "Motor ""A"" \\ bench")'
    assert names[imitation] == '"Bench  (in ""Motor"" under ""Controls"")"'
    for k in (special, imitation):
        control.current(control['values'].index(names[k]))
        s.polr_date.set('2026-10-19')
        assert s.refresh_polr()
        pump(app.root, lambda: s.polr_ready)
        assert s.polr_manual_key == (k, '2026-10-19')
        assert names[k] in s.polr_detail.get('1.0', 'end')
    assert s.defer_polr() and s.review_polr()
    pump(app.root, lambda: s.polr_ready)
    row, = s.polr_tree.get_children()
    assert s.polr_tree.set(row, 'task') == f'Saved {names[nested]}   ·   Now {names[key]}'
    assert s.candidate.report_utf8 == saved.report_utf8 and facts(app) == before
    assert s.defer_polr() and s.close() and not app.root.errors
