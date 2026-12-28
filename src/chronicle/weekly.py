"""Immutable, identity-based presentation shared by the two grids and the file."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta

from .hierarchy import ProjectForest, task_paths
from .polr_allocation import Q, actual_hundredths, civil, complete_week
from .project_ui import installation_order

Key = tuple[str, str]


@dataclass(frozen=True)
class Node:
    kind: str
    identity: str
    parent_kind: str | None
    parent_id: str | None
    name: str
    created_utc_us: int
    display_ordinal: int | None = None
    qualify: bool = False

    @property
    def key(self):
        return self.kind, self.identity

    @property
    def parent(self):
        return (self.parent_kind, self.parent_id) if self.parent_id else None


def connecting(nodes, ids):
    """Include the paths to direct rows once. Reverse preorder avoids recursion."""
    wanted = {('task', k) for k in ids}
    for node in reversed(nodes):
        if node.key in wanted and node.parent:
            wanted.add(node.parent)
    return tuple(n for n in nodes if n.key in wanted)


def hierarchy(tasks, projects, ids=None):
    forest = ProjectForest(projects)
    task_paths(tasks)
    nodes = {}
    children = {'': []}
    for kind, rows in (('project', projects), ('task', tasks)):
        for item in rows:
            parent = item.get('parent_task_id')
            parent_kind = 'task' if parent else 'project'
            if not parent:
                parent = item['project_id'] if kind == 'task' else forest.parents[item['project_id']]
            node = Node(kind, item[kind + '_id'], parent_kind if parent else None,
                        parent, item['name'], item['created_utc_us'])
            nodes[node.key] = node
            children.setdefault(node.parent or '', []).append(node.key)
            children.setdefault(node.key, [])
    for group in children.values():
        group.sort(key=lambda k: (k[0], nodes[k].created_utc_us, k[1]))
    ordered = tuple(_assign(tuple(nodes[key] for key in installation_order(children))))
    return ordered if ids is None else connecting(ordered, ids)


@dataclass(frozen=True)
class Label:
    node: Node
    depth: int
    text: str


def _assign(nodes, *, reserve_literals=True):
    """Number in presentation order, once, while every sibling is present."""
    def group(n):
        # A project and a task can both be parents under the same project.
        return (n.parent, n.name) if reserve_literals else (n.parent, n.kind, n.name)

    counts = Counter(map(group, nodes))
    reserved = defaultdict(set)
    branches = defaultdict(set)
    assigned = []
    for n in nodes:
        if reserve_literals:
            reserved[n.parent].add(n.name)
        if n.kind == 'task':
            branches[n.name].add(n.parent)
    last = Counter()
    for n in nodes:
        key = group(n)
        ordinal = 0
        if counts[key] > 1:
            ordinal = last[key] + 1
            while f'{n.name} [{ordinal}]' in reserved[n.parent]:
                ordinal += 1
            last[key] = ordinal
            if reserve_literals:
                reserved[n.parent].add(f'{n.name} [{ordinal}]')
        text = f'{n.name} [{ordinal}]' if ordinal else n.name
        assigned.append((n, ordinal, text))
        if n.kind == 'task':
            branches[text].add(n.parent)
    for n, ordinal, text in assigned:
        qualify = n.kind == 'task' and (len(branches[n.name]) > 1 or len(branches[text]) > 1)
        yield replace(n, display_ordinal=ordinal, qualify=qualify)


def labels(nodes):
    # The first weekly receipts recorded only their scoped tree. Preserve its
    # original numbering, including its treatment of literal suffixes.
    if nodes and nodes[0].display_ordinal is None:
        nodes = _assign(nodes, reserve_literals=False)
    result = {}
    for n in nodes:
        suffix = f' [{n.display_ordinal}]' if n.display_ordinal else ''
        depth = result[n.parent].depth + 1 if n.parent else 0
        result[n.key] = Label(n, depth, n.name + suffix)
    return result


def frozen_nodes_agree(saved, observed, *, retired):
    """Compare the registration prefix with the protected, scoped tree."""
    if saved == observed:
        return True
    if not saved or len(saved) != len(observed):
        return False
    original = saved[0].display_ordinal is None
    if not original and not retired:
        return False
    # Earlier weekly requests froze just the raw tree. Delete can also retire
    # administrative receipts for unused, unprotected siblings. In both cases
    # every raw node field and its position must still match.
    previous = {}
    literals = {(n.parent, n.name) for n in observed}
    for old, n in zip(saved, observed):
        if old != replace(n, display_ordinal=old.display_ordinal, qualify=old.qualify):
            return False
        if not original:
            # Losing siblings can only reduce the numbers still required.
            k = n.parent, n.name
            number = old.display_ordinal
            if (number < n.display_ordinal or number <= previous.get(k, -1)
                    or (number and (n.parent, f'{n.name} [{number}]') in literals)):
                return False
            previous[k] = number
    return True


@dataclass(frozen=True)
class _Part:
    key: Key
    name: str
    text: str


def _choices(nodes):
    """Keep path identity separate from the decision to show that path."""
    tree = labels(nodes)
    tasks = [label for label in tree.values() if label.node.kind == 'task']
    counts = Counter(label.text for label in tasks)
    for task in tasks:
        path = []
        label = task
        while label:
            path.append(_Part(label.node.key, label.node.name, label.text))
            label = tree.get(label.node.parent)
        yield task.node.identity, (tuple(path), task.node.qualify or counts[task.text] > 1)


def _quoted(text):
    # Double embedded quotes. The final Tk text escape handles backslashes
    # and controls exactly once, as it does for ordinary unqualified names.
    return '"' + text.replace('"', '""') + '"'


def _describe(path, qualify, explicit):
    task = path[0].text
    if explicit:
        # Original weekly trees could assign a suffix matching a literal.
        # Preserve both the displayed and stored names in that case.
        return ' under '.join(f'{p.key[0].title()} {_quoted(p.text)} (named {_quoted(p.name)})'
                              for p in path)
    # Every generated qualification contains quotes. Enclose any literal
    # containing them even when this is the only task in the selected tree.
    name = _quoted(task) if '"' in task else task
    if qualify:
        name += '  (in ' + ' under '.join(_quoted(p.text) for p in path[1:]) + ')'
    return name


def standalone_names(nodes, *, current=(), earlier=()):
    """Format manual and saved choices from their respective typed observations."""
    saved = dict(_choices(nodes))
    live = dict(_choices(current))
    for t in earlier:
        # Pre-weekly reports only knew the task and its direct project.
        saved[t.task_id] = ((_Part(('task', t.task_id), t.name, t.name),
                             _Part(('project', t.project_id), t.project_name, t.project_name)), True)

    def describe(key, explicit=False):
        path, qualify = saved[key]
        now, needed = live.get(key, (path, False))
        if path != now:
            return (f'Saved {_describe(path, True, explicit)}   ·   '
                    f'Now {_describe(now, True, explicit)}')
        return _describe(path, qualify or needed, explicit)

    names = {key: describe(key) for key in saved}
    counts = Counter(names.values())
    for key, text in names.items():
        if counts[text] > 1:
            names[key] = describe(key, explicit=True)
    return names


@dataclass(frozen=True)
class Amount:
    actual_us: int
    quarters: int

    @property
    def adjustment(self):
        return self.quarters * Q - self.actual_us


def total(values):
    actual = quarters = 0
    for v in values:
        if v is not None:
            actual += v.actual_us
            quarters += v.quarters
    return Amount(actual, quarters)


@dataclass(frozen=True)
class Day(Amount):
    task_id: str
    date: str
    status: str
    confirmed: int | None = None
    batch_id: str | None = None
    frozen: int | None = None
    flags: tuple[str, ...] = ()

    @property
    def populated(self):
        return bool(self.actual_us or self.quarters or self.confirmed is not None
                    or self.flags or self.status in ('UNKNOWN', 'MISMATCH', 'UNAVAILABLE'))

    @property
    def review(self):
        return bool(self.flags or self.status in ('UNKNOWN', 'MISMATCH', 'UNAVAILABLE'))

    @property
    def gap(self):
        return None if self.confirmed is None else (self.quarters - self.confirmed) * 25

    @property
    def delta(self):
        return None if self.confirmed is None else actual_hundredths(self.actual_us) - self.confirmed * 25


@dataclass(frozen=True)
class Row:
    label: Label
    days: tuple[Day | None, ...]
    amount: Amount | None
    allocation: tuple[Day, ...]
    branch: bool

    @property
    def key(self):
        return self.label.node.key


@dataclass(frozen=True)
class Week:
    dates: tuple[str, ...]
    included: tuple[bool, ...]
    rows: tuple[Row, ...]
    daily: tuple[Amount | None, ...]
    amount: Amount
    full: Amount
    partial: bool
    provisional: bool

    def filtered(self):
        ids = {r.key[1] for r in self.rows if any(d and d.review for d in r.days)}
        return _page(self.dates, self.included, self.provisional,
                     {r.key: r.label for r in self.rows},
                     {r.key[1]: r.allocation for r in self.rows if r.amount and r.key[1] in ids},
                     self.full)

    def counts(self):
        return Counter(d.status for r in self.rows for d in r.days if d and d.populated)

    @property
    def differences(self):
        return sum(bool(d and d.flags) for r in self.rows for d in r.days)


def _page(dates, included, provisional, names, allocations, full):
    nodes = connecting(tuple(x.node for x in names.values()), allocations)
    parents = {n.parent for n in nodes}
    rows = []
    for node in nodes:
        allocation = allocations.get(node.identity, ()) if node.kind == 'task' else ()
        days = tuple(d if inside else None for d, inside in zip(allocation, included))
        rows.append(Row(names[node.key], days, total(days) if days else None,
                        allocation, node.key in parents))
    daily = tuple(total(r.days[i] for r in rows if r.days) if inside else None
                  for i, inside in enumerate(included))
    return Week(dates, included, tuple(rows), daily, total(daily), full,
                not all(included), provisional)


def project_weeks(nodes, basis, first, last, week_start, today, *, current=None, compared=None):
    """Keep all basis cells in the candidate. Project only directly relevant rows."""
    names = labels(nodes)
    grouped = defaultdict(lambda: defaultdict(list))
    for b in basis:
        key = (b.task_id, b.work_date)
        c = current.get(key, {}) if current else {}
        diff = compared.get(key, {}) if compared else {}
        grouped[b.week_start_date][b.task_id].append(Day(
            b.actual_us, b.suggested_quarters, b.task_id, b.work_date,
            c.get('classification', ''), c.get('confirmed_quarters'), c.get('current_batch_id'),
            diff.get('frozen_suggested_quarters'), tuple(diff.get('flags', ()))))
    start = civil(first)
    start -= timedelta(days=(start.weekday() - week_start) % 7)
    pages = []
    while start.isoformat() <= last:
        dates = complete_week(start.isoformat())
        included = tuple(first <= d <= last for d in dates)
        groups = grouped[dates[0]]
        full = total(d for days in groups.values() for d in days)
        allocations = {k: tuple(ds) for k, ds in groups.items()
                       if any(inside and d.populated for d, inside in zip(ds, included))}
        pages.append(_page(dates, included, dates[-1] >= today, names, allocations, full))
        start += timedelta(days=7)
    return tuple(pages)


def signed(hundredths):
    if hundredths is None:
        return 'Unknown'
    sign = '+' if hundredths > 0 else '−' if hundredths < 0 else ''
    return f'{sign}{abs(hundredths) // 100}.{abs(hundredths) % 100:02d}'
