"""Batch acquisition and scoped immutable references for one reporting observation."""
from collections import defaultdict
from dataclasses import asdict, dataclass

from .accounting import timed_portions
from .polr_allocation import civil
from .records import integer, uuid_text
from .timekeeping import instant
from .weekly import Node
from .work_history import build_history


@dataclass(frozen=True)
class WorkRef:
    task_id: str
    entry_id: str
    created_request_id: str
    origin: str
    request_id: str
    event: str
    version: int


@dataclass(frozen=True)
class ReportContext:
    nodes: tuple[Node, ...]
    references: tuple[WorkRef, ...]
    format: int | None = 1

    def content(self):
        """The exact context object used for registration, installation and verification."""
        nodes = [asdict(n) for n in self.nodes]
        value = dict(nodes=nodes, references=[asdict(r) for r in self.references])
        if self.format is not None:
            value['format'] = self.format
        else:
            # Preserve the original shape of committed, unmarked weekly trees.
            for node in nodes:
                if node['display_ordinal'] is None:
                    del node['display_ordinal'], node['qualify']
        return value


def decode_context(value, *, committed):
    if type(value) is not dict:
        raise ValueError('Missing report context')
    if set(value) == {'format', 'nodes', 'references'}:
        marker = integer(value['format'], 'Report context format', 1, 1)
    elif committed and set(value) == {'nodes', 'references'}:
        marker = None
    else:
        raise ValueError('Invalid report context fields')

    def records(key, cls):
        if type(value[key]) is not list:
            raise ValueError('Invalid report context array')
        fields = set(cls.__dataclass_fields__)
        # Only a complete, previously committed unnumbered tree may omit
        # both display fields. Mixed shapes and explicit nulls are invalid.
        if cls is Node and marker is None and value[key] and isinstance(value[key][0], dict):
            original = fields - {'display_ordinal', 'qualify'}
            if set(value[key][0]) == original:
                fields = original
        for row in value[key]:
            if type(row) is not dict or set(row) != fields:
                raise ValueError('Invalid report context record')
            if 'display_ordinal' in fields:
                integer(row['display_ordinal'], 'Display ordinal', 0, 2**63-1)
                if type(row['qualify']) is not bool or (row['qualify'] and row['kind'] != 'task'):
                    raise ValueError('Invalid task qualifier')
            yield cls(**row)

    nodes = tuple(records('nodes', Node))
    seen = set()
    for n in nodes:
        uuid_text(n.identity)
        instant(n.created_utc_us)
        if n.kind not in ('task', 'project') or type(n.name) is not str or not n.name.strip():
            raise ValueError('Invalid report node')
        if n.parent_id is not None:
            uuid_text(n.parent_id)
            if n.parent_kind not in ('task', 'project') or n.parent not in seen:
                raise ValueError('Invalid report ancestry')
        elif n.kind != 'project' or n.parent_kind is not None:
            raise ValueError('Missing report parent')
        if n.key in seen or (n.kind == 'project' and n.parent_kind == 'task'):
            raise ValueError('Invalid report hierarchy')
        seen.add(n.key)
    refs = tuple(records('references', WorkRef))
    for r in refs:
        for key in (r.task_id, r.entry_id, r.created_request_id, r.request_id):
            uuid_text(key)
        integer(r.version, 'Work version', 1, 2**63-1)
        if (('task', r.task_id) not in seen or r.origin not in ('start_timer', 'switch_timer',
                'add_timed_work', 'add_date_only_work') or r.event not in
                ('running', 'effective', 'correction', 'edit', 'deletion')):
            raise ValueError('Invalid report work reference')
    return ReportContext(nodes, refs, marker)


@dataclass(frozen=True)
class Change:
    entry: dict
    before: dict
    after: dict
    event: str


@dataclass
class Snapshot:
    work: list[dict]
    active: dict | None
    entries: dict[str, dict]
    changes: list[Change]
    sequence: dict[str, int]

    def scoped(self, ids, first, last, basis_first, basis_last, cutoff, zone):
        """A transition belongs if either side touches the requested work dates."""
        bounds = civil(first), civil(last)
        basis = civil(basis_first), civil(basis_last)
        refs, changes = [], []

        def touches(row, dates):
            if row.get('is_deleted'):
                return False
            if row['kind'] == 'date_only':
                return dates[0] <= civil(row['work_date']) <= dates[1]
            start = row['start_utc_us']
            stop = row['stop_utc_us'] if row.get('stop_utc_us') is not None else cutoff
            return stop > start and next(timed_portions(start, stop, cutoff, zone, *dates), None) is not None

        def reference(entry, row, event):
            refs.append(WorkRef(entry['task_id'], entry['entry_id'], entry['created_request_id'],
                                entry['origin'], row['request_id'], event,
                                row.get('revision') or row['version']))

        work = []
        for row in self.work:
            if row['task_id'] in ids and touches(row, basis):
                reference(self.entries[row['entry_id']], row, 'effective')
                work.append(row)
        active = self.active
        if active and active['task_id'] in ids and touches(active, basis):
            reference(self.entries[active['entry_id']], active, 'running')
        else:
            active = None
        for change in self.changes:
            if change.entry['task_id'] in ids and (touches(change.before, bounds)
                                                   or touches(change.after, bounds)):
                changes.append(change)
                reference(change.entry, change.after, change.event)
        refs.sort(key=lambda r: (self.sequence[r.request_id], r.entry_id, r.event))
        changes.sort(key=lambda change: self.sequence[change.after['request_id']])
        portions = build_history(work, active, cutoff, zone, *bounds)
        portions.sort(key=lambda p: (p['work_date'], p['kind'] == 'date_only',
                                     p['segment_start_utc_us'] or 0, self.sequence[p['created_request_id']]))
        return tuple(refs), portions, changes


def read_snapshot(c):
    facts = {name: [dict(r) for r in c.execute('SELECT * FROM ' + name)]
             for name in ('work_entries', 'work_revisions', 'active_start_corrections')}
    facts['committed_requests'] = c.execute(
        'SELECT request_id, commit_seq, operation, action_utc_us FROM committed_requests').fetchall()
    return snapshot(facts)


def snapshot(facts, before_seq=None):
    """Reconstruct membership by commit sequence, independently of wall clocks.

    In particular a timer that is now closed can have been running at registration.
    Do not consult today's active pointer, revision pointer or hierarchy here.
    """
    receipts = {r['request_id']: r for r in facts['committed_requests']
                if before_seq is None or r['commit_seq'] < before_seq}
    sequence = {key: r['commit_seq'] for key, r in receipts.items()}
    revisions, corrections = defaultdict(list), defaultdict(list)
    for table, index in (('work_revisions', revisions), ('active_start_corrections', corrections)):
        for row in facts[table]:
            if row['request_id'] in receipts:
                index[row['entry_id']].append(row)
    entries, work, changes, active = {}, [], [], None
    for item in facts['work_entries']:
        created = receipts.get(item['created_request_id'])
        if created is None:
            continue
        key = item['entry_id']
        common = {k: item[k] for k in ('task_id', 'original_start_utc_us', 'created_request_id')}
        rows = sorted(revisions[key], key=lambda r: r['revision'])
        entry = entries[key] = dict(**common, entry_id=key, origin=created['operation'],
                                    recorded=created['action_utc_us'])
        stop = rows[0]['stop_utc_us'] if rows else None
        running = dict(**common, entry_id=key, kind='timed', start_utc_us=item['original_start_utc_us'],
                       stop_utc_us=stop, version=1, request_id=item['created_request_id'],
                       audit_utc_us=entry['recorded'], comment='')
        for correction in sorted(corrections[key], key=lambda r: r['version']):
            revised = dict(running, **correction, start_utc_us=correction['corrected_start_utc_us'])
            changes.append(Change(entry, running, revised, 'correction'))
            running = revised
        if not rows:
            if active is not None or item['kind'] != 'timed':
                raise ValueError('Invalid reporting timer history')
            active = running
            continue
        for before, after in zip(rows, rows[1:]):
            changes.append(Change(entry, before, after, 'deletion' if after['is_deleted'] else 'edit'))
        if not rows[-1]['is_deleted']:
            work.append(dict(rows[-1], **common))
    return Snapshot(work, active, entries, changes, sequence)
