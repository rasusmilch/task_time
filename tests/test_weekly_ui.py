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
from test_ui import root, ordinary, pump, settled, sheet, project, task, submit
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
    assert s.close() and not app.root.errors
