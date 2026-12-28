"""Verify whole registrations, historical reconstruction, source consent and recovery."""
from dataclasses import replace
import hashlib
import json

import pytest
from conftest import uid, Client
from chronicle.records import canonical
from chronicle.sqlite_store import SQLiteStore


@pytest.mark.parametrize('damage', [
    'missing context', 'missing ancestor', 'fake name', 'creation', 'version', 'source',
    'ordinal', 'bool ordinal', 'qualifier', 'lost labels', 'partial labels',
    'missing work', 'bool', 'forged note', 'fake log', 'scope', 'basis', 'date',
])
def test_fabricated_request_is_atomic(client, damage):
    h = client
    key = h.task(h.project(h.project()), name='Example')
    h.dated(key)
    c = h.preview(key)
    data = c.content()
    nodes = data['report_context']['nodes']
    refs = data['report_context']['references']
    if damage == 'missing context':
        del data['report_context']
    elif damage == 'ordinal':
        nodes[-1]['display_ordinal'] = 4
    elif damage == 'bool ordinal':
        nodes[-1]['display_ordinal'] = False
    elif damage == 'qualifier':
        nodes[-1]['qualify'] = True
    elif damage in ('lost labels', 'partial labels'):
        for node in nodes if damage == 'lost labels' else nodes[:1]:
            del node['display_ordinal'], node['qualify']
    elif damage == 'missing ancestor':
        del nodes[0]
        nodes[0].update(parent_id=None, parent_kind=None)
    elif damage == 'fake name':
        nodes[0]['name'] = 'Forged'
    elif damage == 'creation':
        refs[0]['created_request_id'] = uid()
    elif damage == 'version':
        refs[0]['version'] += 1
    elif damage == 'bool':
        refs[0]['version'] = True
    elif damage == 'source':
        refs[0]['origin'] = 'start_timer'
    elif damage == 'missing work':
        refs.clear()
    elif damage == 'scope':
        data['selected_task_ids'] = []
    elif damage == 'date':
        data['end_date'] = '2026-10-21'
    elif damage == 'basis':
        # A consistent allocation and derived cells, from a different amount.
        data['basis'][1]['actual_us'] -= 1
        data['cells'][0]['actual_us'] -= 1
    elif damage == 'forged note':
        data['report_text'] = c.report_text.replace('Reviewed work', 'Fabricated')
    else:
        data['report_text'] += 'Invented timer session\n'
    data['report_sha256'] = hashlib.sha256(data['report_text'].encode()).hexdigest()
    h.send('register_timesheet_export', expect='rejected', candidate=data)


def test_changed_facts_vs_prior_resolution_and_typed_dependencies(client, tmp_path, monkeypatch):
    h = client
    root = h.project(name='Root')
    p = h.project(root, 'Sub')
    q = h.project(name='Other')
    parent = h.task(p, name='Parent')
    k = h.task(p, parent, 'Child')
    entry = h.dated(k)
    c = h.preview(k)
    h.send('rename_project', project_id=root, expected_version=1, name='Reviewed')
    h.send('register_timesheet_export', expect='rejected', candidate=c.content())
    c = h.preview(k)
    h.manual(k, 0)
    h.send('dismiss_polr_reminder_today', local_date='2026-10-19')
    req = h.request('register_timesheet_export', candidate=c.content())
    commit = h.store._commit

    def lost(conn):
        commit(conn)
        raise OSError('lost registration acknowledgement')

    monkeypatch.setattr(h.store, '_commit', lost)
    assert h.service.execute(req).status == 'unverified'
    assert h.service.reconcile_request(replace(req)).status == 'unavailable'
    assert h.service.reconcile_request(req).status == 'committed'
    monkeypatch.undo()
    old = h.preview(k)
    h.send('edit_date_only_work', task_id=k, entry_id=entry, expected_revision=1, duration_text='0:17',
           work_date='2026-10-19', comment='Adjusted')
    h.send('register_timesheet_export', expect='rejected', candidate=old.content())
    h.send('move_task_branch', **h.move_args(k, q))
    h.send('rename_task', task_id=k, expected_version=2, name='Later')
    h.lifecycle('task', k)
    h.send('set_week_start', week_start=0, expected_week_start=6)
    before = h.facts()
    assert h.service.execute(req).status == 'committed' and h.facts() == before

    def forbid(*a, **kw):
        raise AssertionError('Committed reads and Delete must never render')

    monkeypatch.setattr('chronicle.timesheet.render', forbid)
    for kind, key in (('project', root), ('task', parent)):
        review = h.service.read_delete_preview(kind, key)
        assert not review['eligible'] and req.request_id in str(review)
    directory = h.store.directory
    h.store.close()
    store = SQLiteStore(directory)
    try:
        service = Client(store).service
        assert service.read_registered_timesheet_export(c.export_id) == c
        path = tmp_path/'new.txt'
        assert service.materialize_registered_timesheet_export(c.export_id, path).verified
        assert path.read_bytes() == c.report_utf8
    finally:
        store.close()


def change_receipt(h, request_id, edit):
    """Deliberate corruption on a disposable file, with all guards restored."""
    conn = h.store.connection
    guards = conn.execute("SELECT name, sql FROM sqlite_schema WHERE type='trigger' AND tbl_name='committed_requests'").fetchall()
    for name, _ in guards:
        conn.execute('DROP TRIGGER ' + name)
    content = json.loads(conn.execute('SELECT request_bytes FROM committed_requests WHERE request_id=?',
                                     (request_id,)).fetchone()[0])
    edit(content['arguments']['candidate'])
    conn.execute('UPDATE committed_requests SET request_bytes=? WHERE request_id=?', (canonical(content), request_id))
    for _, sql in guards:
        conn.execute(sql)


@pytest.mark.parametrize('field', ['nodes', 'references', 'ordinal', 'qualifier'])
def test_committed_receipt_cannot_prove_itself(client, field):
    h = client
    k = h.task(h.project(h.project()))
    h.dated(k)
    c = h.preview(k)
    req, _ = h.send('register_timesheet_export', candidate=c.content())
    def damage(data):
        if field == 'ordinal':
            data['report_context']['nodes'][-1]['display_ordinal'] = 2
        elif field == 'qualifier':
            data['report_context']['nodes'][-1]['qualify'] = True
        elif field == 'nodes':
            data['report_context']['nodes'][0]['name'] = 'Not historical'
        else:
            data['report_context']['references'][0]['request_id'] = uid()
    change_receipt(h, req.request_id, damage)
    with pytest.raises(ValueError, match='history changed'):
        h.service.read_registered_timesheet_export(c.export_id)


@pytest.mark.parametrize('era,commit', [
    ('parent', '2a5e96e216dab8fe45b706f956afbc2a420d3ab0'),
    ('reviewed', '6c3dd7f9b0bff55419de5247b69a6f9da4c97a23'),
])
def test_genuine_registered_observations(tmp_path, monkeypatch, era, commit):
    """Rows captured after real Client.export calls at each fixture's exact commit."""
    from pathlib import Path
    fixture = json.loads((Path(__file__).parent/'fixtures'/f'{era}-export.json').read_text(encoding='utf-8'))
    assert fixture['commit'] == commit
    path = tmp_path/'observed'
    with monkeypatch.context() as patch:
        patch.setattr('chronicle.sqlite_store.uuid4', lambda: fixture['dataset_id'])
        db = SQLiteStore(path, create=True, timezone='America/Chicago')
    # Install the recorded facts in a disposable current store, with all guards intact.
    try:
        db.connection.execute('BEGIN')
        for table, rows in fixture['tables'].items():
            for row in rows:
                values = [v.encode() if k in ('report_utf8', 'request_bytes', 'result_bytes') else v
                          for k, v in row.items()]
                db.connection.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?'*len(row))})",
                                      values)
        db.connection.commit()
    finally:
        db.close()
    monkeypatch.setattr('chronicle.timesheet.render', lambda *a: pytest.fail('No committed rendering'))
    expected, = fixture['tables']['timesheet_exports']
    receipt = fixture['tables']['committed_requests'][-1]
    original = json.loads(receipt['request_bytes'])['arguments']['candidate']
    db = SQLiteStore(path)
    try:
        h = Client(db)
        before = h.facts()
        c = h.service.read_registered_timesheet_export(expected['export_id'])
        assert c.content() == original and c.report_utf8 == expected['report_utf8'].encode()
        assert len(c.cells) == 2 and c.cells[0].suggested_quarters == 1
        if era == 'parent':
            assert c.report_context is None and c.weeks() == ()
        else:
            # The original second sibling was displayed without a suffix in this Selected report.
            assert c.weeks()[0].rows[-1].label.text == 'Debug'
        out = tmp_path/'copy.txt'
        assert h.service.materialize_registered_timesheet_export(c.export_id, out).verified
        assert out.read_bytes() == c.report_utf8 and h.facts() == before
        assert h.service.read_polr_confirmation_proposal(c.export_id)['selected_keys']
        monkeypatch.undo()
        h.send('register_timesheet_export', expect='rejected', candidate=dict(original, export_id=uid()))
    finally:
        db.close()


@pytest.mark.parametrize('damage', ['missing', 'null', 'empty', 'references', 'nodes'])
def test_redesigned_report_requires_context_on_every_read(client, tmp_path, damage):
    h = client
    project = h.project()
    k = h.task(project)
    h.dated(k)
    c = h.preview(k)
    req, _ = h.send('register_timesheet_export', candidate=c.content())

    def strip(data):
        if damage == 'missing':
            del data['report_context']
        elif damage in ('null', 'empty'):
            data['report_context'] = None if damage == 'null' else {}
        else:
            data['report_context'][damage].clear()

    change_receipt(h, req.request_id, strip)
    path = h.store.directory
    output = tmp_path/'must-not-exist.txt'
    for action in (lambda: h.service.read_registered_timesheet_export(c.export_id),
                   lambda: h.service.read_delete_preview('project', project),
                   lambda: h.service.read_polr_confirmation_proposal(c.export_id),
                   lambda: h.service.read_polr_reconciliation(cutoff_utc_us=h.now, source_export_id=c.export_id),
                   lambda: h.service.materialize_registered_timesheet_export(c.export_id, output)):
        with pytest.raises(ValueError):
            action()
    assert not output.exists()
    assert h.store.connection.execute('SELECT report_utf8 FROM timesheet_exports').fetchone()[0] == c.report_utf8
    h.store.close()
    with pytest.raises(ValueError):
        SQLiteStore(path).close()


def test_context_free_header_requires_both_exact_lines(client):
    from chronicle.timesheet import from_content
    c = client.preview()
    header = f'Chronicle Timesheet / POL-R\nReport ID: {c.export_id}\n'
    for malformed in ('', header.rstrip(), header.replace(': ', ':'), header.replace('\n', '\r\n'),
                      header.replace(c.export_id, uid()), 'prefix'+header, header.lower()):
        value = c.content()
        del value['report_context']
        value.update(report_text=malformed, report_sha256=hashlib.sha256(malformed.encode()).hexdigest())
        with pytest.raises(ValueError):
            from_content(value, committed=True)


def test_comparison_only_and_confirmation_only_days_and_prior_change(client):
    h = client
    t = h.task(h.project())
    entry = h.dated(t)
    frozen = h.export()
    h.send('delete_work_entry', task_id=t, entry_id=entry, expected_revision=1, comment='Removed')
    args = dict(period='custom', start_date=frozen.start_date, end_date=frozen.end_date,
                source_export_id=frozen.export_id)
    current = h.service.read_polr_reconciliation(cutoff_utc_us=h.now, **args)
    day = current['pages'][0].filtered().rows[-1].days[1]
    assert day.status == 'NOT_APPLICABLE' and day.review and day.frozen == 1 and day.quarters == 0
    assert day.delta is None and day.gap is None
    source = h.service.read_polr_confirmation_proposal(frozen.export_id)
    altered = dict(source, reviewed_rows=source['reviewed_rows'][:-1])
    common = dict(mode='source', source_export_id=frozen.export_id, manual_cells=[], acknowledgements=[])
    h.send('confirm_polr_absolute', expect='rejected', batch_id=uid(), **common, **altered)
    h.manual(t, 2)
    h.send('confirm_polr_absolute', expect='rejected', batch_id=uid(), **common, **source)
    current = h.service.read_polr_reconciliation(cutoff_utc_us=h.now, **args)
    day = current['pages'][0].rows[-1].days[1]
    assert day.status == 'MISMATCH' and len(day.flags) == 2 and day.gap == -50 and day.actual_us == 0
    args.update(start_date='2026-10-20')
    result = h.service.read_polr_reconciliation(cutoff_utc_us=h.now, **args)
    assert not result['pages'][0].rows and result['pages'][0].amount.quarters == 0
    assert len(result['source_comparison']['cells'][0]['flags']) == 2
