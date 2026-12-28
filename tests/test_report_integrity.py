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


@pytest.mark.parametrize('field', ['nodes', 'references'])
def test_committed_receipt_cannot_prove_itself(client, field):
    h = client
    k = h.task(h.project(h.project()))
    h.dated(k)
    c = h.preview(k)
    req, _ = h.send('register_timesheet_export', candidate=c.content())
    def damage(data):
        if field == 'nodes':
            data['report_context']['nodes'][0]['name'] = 'Not historical'
        else:
            data['report_context']['references'][0]['request_id'] = uid()
    change_receipt(h, req.request_id, damage)
    with pytest.raises(ValueError, match='history changed'):
        h.service.read_registered_timesheet_export(c.export_id)


def test_precontext_committed_bytes_never_rerender(client, monkeypatch):
    h = client
    k = h.task(h.project())
    h.dated(k)
    c = h.preview(k)
    req, _ = h.send('register_timesheet_export', candidate=c.content())
    change_receipt(h, req.request_id, lambda data: data.pop('report_context'))
    monkeypatch.setattr('chronicle.timesheet.render', lambda *a: pytest.fail('No committed rendering'))
    read = h.service.read_registered_timesheet_export(c.export_id)
    assert read.report_context is None and read.weeks() == ()
    assert read.report_utf8 == c.report_utf8 and read.cells == c.cells
    h.send('register_timesheet_export', expect='rejected', candidate=dict(read.content(), export_id=uid()))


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
