import pytest
from conftest import uid, M
from report_example import example, MINUTES, QUARTERS, CUTOFF
from chronicle.weekly import Amount
from chronicle.report_text import width


def test_chicago_week_and_registered_bytes(client, tmp_path):
    h = client
    keys = example(h)
    c = h.service.prepare_timesheet_preview(export_id=uid(), cutoff_utc_us=CUTOFF)
    assert c.report_sha256 == '67564104d73aad95791f97a4e7bd44936282f66214ce9a2e9352562befc19625'
    page, = c.weeks()
    assert [r.label.text for r in page.rows] == [
        'Controls', 'Motor drive', 'Design review', 'Schematic', 'PCB layout', 'Debug',
        'Test fixture', 'Assembly', 'Wiring', 'Bench test']
    for name, key in keys.items():
        cells = [d for d in c.cells if d.task_id == key]
        assert [d.actual_us for d in cells] == [m*M for m in MINUTES[name]]
        assert tuple(d.suggested_quarters for d in cells) == QUARTERS[name]
    assert page.amount == Amount(966*M, 65) and page.full.adjustment == 9*M
    assert [d.actual_us for d in page.daily] == [m*M for m in (206, 352, 0, 287, 121, 0, 0)]
    assert [d.quarters for d in page.daily] == [15, 23, 0, 19, 8, 0, 0]
    text = c.report_text
    for word in ('16:06', '16.25', '16:15', '+9 min', '15 entries', 'Wed 21', '10:15', '11:45',
                 'Wired the fixture harness.', 'Bench log shows', 'Started the timer', 'Duplicate of'):
        assert word in text
    assert text.count('  Reason') == 3 and sum('Bench test' in line and 'Timer' in line for line in text.splitlines()) == 5
    assert all(x not in text for x in (*keys.values(), 'Last week only', 'Never used', 'SAMPLE', '\t', '\r'))
    assert text.endswith('\n') and not text.startswith('\ufeff')
    assert len({width(line) for line in text.splitlines() if line.count('|') == 9 and 'POL-R (h)' not in line}) == 1
    h.send('register_timesheet_export', candidate=c.content())
    path = tmp_path/'Chronicle-POL-R-2026-10-19.txt'
    assert h.service.materialize_registered_timesheet_export(c.export_id, path).verified
    assert path.read_bytes() == h.service.read_registered_timesheet_export(c.export_id).report_utf8 == c.report_utf8
    result = h.service.read_polr_reconciliation(cutoff_utc_us=CUTOFF)
    current, = result['pages']
    assert current.amount == page.amount
    assert current.counts() == {'MATCH': 12, 'UNKNOWN': 2, 'MISMATCH': 2}
    filtered = current.filtered()
    assert filtered.amount == Amount(711*M, 48)
    assert [r.label.text for r in filtered.rows if r.amount] == ['Schematic', 'PCB layout', 'Debug', 'Bench test']
    assert filtered.rows[-1].days[1].gap == 25 and filtered.rows[5].days[4].gap == -50


def test_large_catalog_and_empty_week(client, record_testsuite_property):
    from time import perf_counter
    h = client
    empty = h.preview()
    assert not empty.weeks()[0].rows and 'No work' in empty.report_text
    h.send('register_timesheet_export', candidate=empty.content())
    p = h.project()
    nodes = [dict(node_id=uid(), name=f'Idle {i}', parent_node_id=None, position=i) for i in range(500)]
    h.send('create_template', template_id=uid(), name='Catalog', nodes=nodes)
    h.send('apply_template', **h.apply_args(h.state()['templates'][0], p))
    task = h.task(p, name='Visible')
    h.dated(task)
    start = perf_counter()
    c = h.preview()
    middle = perf_counter()
    r = h.service.read_polr_reconciliation(cutoff_utc_us=h.now)
    end = perf_counter()
    record_testsuite_property('catalog_501_preview_seconds', round(middle-start, 4))
    record_testsuite_property('catalog_501_reconciliation_seconds', round(end-middle, 4))
    assert len(c.tasks) == 501 and len(c.basis) == 3507 and len(c.cells) == 1002
    assert 'Idle' not in c.report_text and len(r['pages'][0].rows) == 2
    assert len(r['daily_cells']) == 3507
    assert r['pages'][0].dates[0] == '2026-10-18'
    assert not h.service.read_polr_reconciliation(cutoff_utc_us=h.now, period='last_week')['pages'][0].rows


def test_deep_duplicate_archived_selected_and_parent_work(client):
    from chronicle.weekly import hierarchy, labels
    h = client
    p = h.project()
    for i in range(8):
        p = h.project(p, name=f'Sub {i}')
    a = h.task(p, name='Parent')
    h.dated(a)
    b = h.task(p, a, 'Middle')
    left = h.task(p, b, 'Same')
    right = h.task(p, b, 'Same')
    h.dated(left)
    h.dated(right)
    h.lifecycle('project', p)
    c = h.preview()
    rows = c.weeks()[0].rows
    assert [r.label.text for r in rows[-4:]] == ['Parent', 'Middle', 'Same [1]', 'Same [2]']
    assert rows[-4].amount.actual_us == 15*M and rows[-4].branch
    assert c.weeks()[0].amount.actual_us == 45*M
    assert len(h.preview(a).tasks) == 1 and not h.preview(a).weeks()[0].rows[-1].branch
    selected = h.export(right)
    assert len(selected.tasks) == 1 and len(selected.weeks()[0].rows) == 12
    assert selected.weeks()[0].rows[-3].amount is None
    assert selected.weeks()[0].rows[-1].amount.actual_us == 15*M
    # Unlimited project depth is iterative, independent of the Python recursion limit.
    projects = []
    for i in range(1150):
        projects.append(dict(project_id=uid(), name='Deep', created_utc_us=i, is_archived=0,
                             parent_project_id=projects[-1]['project_id'] if projects else None))
    assert max(l.depth for l in labels(hierarchy([], projects)).values()) == 1149


def test_escaped_fixed_columns_and_ambiguous_logs(client):
    h = client
    name = '測試e\u0301' * 38 + '|\\\nend'
    p = h.project(name='One')
    q = h.project(name='Two')
    for group in (p, q):
        key = h.task(group, name=name)
        h.send('add_date_only_work', task_id=key, entry_id=uid(), duration_text='1:00',
               work_date='2026-10-19', comment='|\\\x00\t\nCHANGE HISTORY\r\x1b' + 'a'*300 + 'done')
    c = h.preview()
    assert h.preview().report_utf8 == c.report_utf8
    assert '\\|' in c.report_text and '\\u000a' in c.report_text and '\\u001b' in c.report_text
    assert all(ch not in c.report_text for ch in '\t\x00\x1b\r')
    assert c.report_text.count('done') == 2
    for glyph in ('測', '試', 'e\u0301'):
        assert c.report_text.count(glyph) == 38*4
    assert all(line.count('e\u0301') == line.count('\u0301') for line in c.report_text.splitlines())
    log = c.report_text.split('ACTUAL WORK')[1]
    assert '  One\n' in log and '  Two\n' in log
    assert all(width(line) <= 108 for line in c.report_text.splitlines())
    assert c.report_text.count('\nCHANGE HISTORY') == 1


def test_partial_multiperiod_change_membership_and_commit_order(client):
    h = client
    p = h.project()
    key = h.task(p, name='Chosen')
    second = h.task(p, name='Not selected')
    h.dated(key, '1:08')
    h.dated(key, '1:07', '2026-10-20')
    omitted = h.dated(second)
    outside = h.dated(key, day='2026-09-21')
    for t, entry in ((second, omitted), (key, outside)):
        h.send('delete_work_entry', task_id=t, entry_id=entry, expected_revision=1, comment='PRIVATE')
    entry = h.dated(key, day='2026-10-15')
    h.send('edit_date_only_work', task_id=key, entry_id=entry, expected_revision=1,
           work_date='2026-10-28', duration_text='0:31', comment='Into range')
    h.now -= 3*M
    h.send('edit_date_only_work', task_id=key, entry_id=entry, expected_revision=2,
           work_date='2026-11-03', duration_text='0:10', comment='Out of range')
    h.send('delete_work_entry', task_id=key, entry_id=entry, expected_revision=3, comment='PRIVATE')
    args = dict(cutoff_utc_us=h.now, period='custom', start_date='2026-10-20', end_date='2026-10-29',
                scope_kind='selected', task_ids=[key])
    c = h.service.prepare_timesheet_preview(export_id=uid(), **args)
    data = c.report_text
    assert 'PRIVATE' not in data and 'Not selected' not in data and '2026-09-21' not in data
    assert data.index('Into range') < data.index('Out of range')
    assert data.count('Partial week') == 2 and 'Rounding (complete weeks)' not in data
    assert data.count('Full-week rounding context') == 2 and '—' in data
    assert len(c.basis) == 14 and len(c.cells) == 10
    assert c.cells[0].suggested_quarters == 4 and c.cells[0].actual_us == 67*M
    assert c.weeks()[0].daily[:2] == (None, None)
    assert not c.weeks()[1].rows and data.index('No work') < data.index('ACTUAL WORK')
    h.manual(key, 4, '2026-10-20')
    assert not h.service.read_polr_reconciliation(**args)['coverage']['complete']
    h.send('register_timesheet_export', candidate=c.content())
    assert h.service.read_registered_timesheet_export(c.export_id) == c


def test_live_timer_precision_switch_and_cross_midnight(client):
    from report_example import stamp
    h = client
    p = h.project()
    a, b = h.task(p, name='A'), h.task(p, name='B')
    first, second = uid(), uid()
    h.now = stamp(19, '23:59:58.654321') - 1_000_000
    h.send('start_timer', task_id=a, entry_id=first, expected_task_version=1)
    h.now = stamp(20, '00:01') - 1_000_000
    h.send('switch_timer', expected_active_entry_id=first, expected_active_version=1,
           next_task_id=b, next_entry_id=second, expected_task_version=1)
    h.now += 1_234_567
    c = h.preview()
    assert c.weeks()[0].amount.actual_us == M + 1_345_679 + 1_234_567
    assert 'Continued' in c.report_text and 'Continues' in c.report_text
    for token in ('2 entries', '23:59:58.654321', '0:00:01.234567', 'Running as of', '<1 min', 'Timer'):
        assert token in c.report_text
    h.now += 20*M
    h.send('register_timesheet_export', candidate=c.content())
    assert h.state()['active']['entry_id'] == second
    h.send('stop_timer', entry_id=second, expected_version=1)
    assert h.service.read_registered_timesheet_export(c.export_id) == c
    h.send('register_timesheet_export', expect='rejected', candidate=dict(c.content(), export_id=uid()))


def test_dst_both_transitions_and_date_only_deletion(client):
    from datetime import datetime, timezone
    from chronicle.timekeeping import to_us
    h = client
    task = h.task(h.project())
    h.now = to_us(datetime(2026, 12, 1, tzinfo=timezone.utc))
    for day, end, first, last in (('2026-03-08', '03:30', None, None), ('2026-11-01', '01:30', 'first', 'second')):
        h.send('add_timed_work', task_id=task, entry_id=uid(), start_date=day, end_date=day,
               start_time='01:30', end_time=end, start_occurrence=first, end_occurrence=last, comment='DST')
        c = h.service.prepare_timesheet_preview(export_id=uid(), cutoff_utc_us=h.now, period='custom',
                                               start_date=day, end_date=day)
        assert c.cells[0].actual_us == 60*M and 'Manual' in c.report_text
        if first:
            assert '01:30 -0500' in c.report_text and '01:30 -0600' in c.report_text
    entry = h.dated(task)
    h.send('delete_work_entry', task_id=task, entry_id=entry, expected_revision=1, comment='Duplicate')
    c = h.export()
    assert 'No work' in c.report_text and '0 entries' in c.report_text
    assert 'Duplicate' in c.report_text.split('CHANGE HISTORY')[1]
    assert 'Duplicate' not in c.report_text.split('CHANGE HISTORY')[0]


def test_scoped_labels_survive_retirement_move_and_restart(client, monkeypatch, tmp_path):
    from chronicle.sqlite_store import SQLiteStore
    from chronicle.weekly import standalone_names
    from conftest import Client
    h = client
    p = h.project(name='Motor drive')
    q = h.project(name='Other')
    unused, b, c = [h.task(p, name='Debug') for _ in range(3)]
    h.dated(b, '0:30')
    h.dated(c, '0:45')
    h.lifecycle('task', unused)
    candidate = h.preview(c)
    assert candidate.weeks()[0].rows[-1].label.text == 'Debug [3]'
    assert 'Debug [3]' in candidate.report_text and unused not in str(candidate.content())
    assert [t.name for t in candidate.tasks] == ['Debug']
    h.send('register_timesheet_export', candidate=candidate.content())
    review = h.service.read_delete_preview('task', unused)
    assert review['eligible'], review['reasons']
    h.send('delete_task', task_id=unused, expected_version=2, review=review, confirmed_text='DELETE')
    current = h.preview(c)
    assert current.weeks()[0].rows[-1].label.text == 'Debug [2]'
    names = standalone_names(candidate.report_context.nodes, current=current.report_context.nodes)
    assert names[c] == 'Saved Debug [3]  (in "Motor drive")   ·   Now Debug [2]  (in "Motor drive")'
    h.send('move_task_branch', **h.move_args(c, q))
    h.send('rename_task', task_id=c, expected_version=2, name='Rework')
    root = h.store.directory
    h.store.close()
    monkeypatch.setattr('chronicle.timesheet.render', lambda *a: pytest.fail('Unexpected rendering'))
    db = SQLiteStore(root)
    try:
        service = Client(db).service
        stored = service.read_registered_timesheet_export(candidate.export_id)
        assert stored == candidate and standalone_names(stored.report_context.nodes)[c] == 'Debug [3]'
        assert [r.label.text for r in stored.weeks()[0].rows] == ['Motor drive', 'Debug [3]']
        out = tmp_path/'frozen.txt'
        assert service.materialize_registered_timesheet_export(candidate.export_id, out).verified
        assert out.read_bytes() == candidate.report_utf8
    finally:
        db.close()


def test_reserved_literals_project_context_and_changes(client):
    from chronicle.weekly import standalone_names, labels, hierarchy
    h = client
    p, q, literal = [h.project(name=name) for name in ('Controls', 'Controls', 'Controls [1]')]
    a, b, named = [h.task(p, name=name) for name in ('Debug', 'Debug', 'Debug [1]')]
    sub = h.project(q, name='Motor')
    other = h.task(sub, name='Debug')
    for key in (a, b, named, other):
        entry = h.dated(key)
        h.send('edit_date_only_work', task_id=key, entry_id=entry, expected_revision=1,
               work_date='2026-10-19', duration_text='0:30', comment='Adjusted')
    state = h.state()
    nodes = hierarchy(state['tasks'], state['projects'])
    catalog = labels(nodes)
    assert [catalog['project', k].text for k in (p, q, literal)] == ['Controls [2]', 'Controls [3]', 'Controls [1]']
    assert [catalog['task', k].text for k in (a, b, named)] == ['Debug [2]', 'Debug [3]', 'Debug [1]']
    for key in (a, b, named, other):
        c = h.export(key)
        label = catalog['task', key].text
        assert c.weeks()[0].rows[-1].label.text == label
        assert c.report_text.count(label) == 3
        assert key not in c.report_text
    # Duplicate task parents must also remain recognizable in a standalone review.
    parents = [h.task(q, name='Assembly') for _ in range(2)]
    children = [h.task(q, parent, name='Wiring') for parent in parents]
    for k in children:
        h.dated(k)
    tasks = standalone_names(h.preview().report_context.nodes)
    for i, k in enumerate(children, 1):
        assert f'Assembly [{i}]' in tasks[k] and 'Controls [3]' in tasks[k]
    # Ambiguous names in separate branches need visible context even with duplicate projects.
    x, y = [h.task(h.project(parent, name='Assembly'), name='Wiring') for parent in (p, q)]
    for key in (x, y):
        h.dated(key)
    names = standalone_names(h.preview().report_context.nodes)
    assert 'Controls [2]' in names[x] and 'Controls [3]' in names[y] and names[x] != names[y]
    for key in (x, y):
        c = h.preview(key)
        assert standalone_names(c.report_context.nodes)[key] == names[key]


def test_label_change_requires_fresh_preview(client):
    h = client
    p = h.project()
    a, b = h.task(p, name='Debug'), h.task(p, name='Debug')
    h.dated(b)
    c = h.preview(b)
    h.send('rename_task', task_id=a, expected_version=1, name='Other')
    h.send('register_timesheet_export', expect='rejected', candidate=c.content())


def test_final_choice_components_and_literal_imitation(client):
    from chronicle.weekly import standalone_names, hierarchy
    h = client
    p = h.project(name='Controls')
    motor = h.project(p, name='Motor')
    literal = h.project(name='Motor under Controls')
    special = h.project(name='Motor "A" \\ bench')
    keys = [h.task(branch, name='Bench') for branch in (motor, literal, special)]
    state = h.state()
    names = standalone_names(hierarchy(state['tasks'], state['projects']))
    assert len(set(names.values())) == 3
    assert '"Motor"' in names[keys[0]] and '"Controls"' in names[keys[0]]
    assert '"Motor under Controls"' in names[keys[1]]
    assert 'A' in names[keys[2]] and '\\' in names[keys[2]]
    fake = h.task(p, name=names[keys[0]])
    h.task(p, name='Plain')
    state = h.state()
    all_names = standalone_names(hierarchy(state['tasks'], state['projects']))
    assert len(set(all_names.values())) == len(all_names) and 'Plain' in all_names.values()
    for k in (*keys, fake):
        single = h.preview(k)
        assert standalone_names(single.report_context.nodes) == {k: all_names[k]}
        assert k not in all_names[k]
