"""The one report renderer. Only Preview and first registration use this code."""
from collections import Counter
from itertools import groupby
import unicodedata

from .history_display import duration_text
from .polr_allocation import Q, civil, quarter_text
from .timekeeping import from_us, load_zone
from .weekly import labels, total

DAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
          'September', 'October', 'November', 'December')
RULE = '=' * 91


def escaped(text):
    def escape(ch):
        if ch in '\\|':
            return '\\' + ch
        if unicodedata.category(ch)[0] == 'C' or ch in '\u2028\u2029':
            return f'\\u{ord(ch):04x}' if ord(ch) < 65536 else f'\\U{ord(ch):08x}'
        return ch
    return ''.join(map(escape, text))


def width(text):
    return sum(0 if unicodedata.category(c) in ('Mn', 'Me') else
               2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1 for c in text)


def pad(text, size):
    return text + ' ' * max(0, size - width(text))


def chunks(text, limit):
    """Keep marks with their base and all data, even unbroken long input."""
    start = used = 0
    for i, ch in enumerate(text):
        n = width(ch)
        if used + n > limit:
            yield text[start:i]
            start, used = i, 0
        used += n
    yield text[start:]


def note(lines, label, value):
    if value:
        for i, part in enumerate(chunks(escaped(value), 77)):
            lines.append('  ' + (label if not i else '↳').ljust(11) + part)


def exact(us):
    minutes, rem = divmod(us, 60_000_000)
    seconds, fraction = divmod(rem, 1_000_000)
    value = f'{minutes // 60}:{minutes % 60:02d}'
    if rem:
        value += f':{seconds:02d}' + (f'.{fraction:06d}'.rstrip('0') if fraction else '')
    return value


def adjustment(us):
    return f'+{us // 60_000_000} min' if us % 60_000_000 == 0 else '+' + exact(us)


def clock(us, zone, *, day=None):
    t = from_us(us).astimezone(zone)
    result = t.strftime('%H:%M')
    if t.second or t.microsecond:
        result += f':{t.second:02d}' + (f'.{t.microsecond:06d}'.rstrip('0') if t.microsecond else '')
    if t.replace(fold=0).utcoffset() != t.replace(fold=1).utcoffset():
        result += ' ' + t.strftime('%z')
    if t.date().isoformat() != day:
        result = f'{t.date()} ' + result
    return result


def day_title(day):
    t = civil(day)
    return DAYS[t.weekday()][:3] + f' {t.day:02d}'


def summary(lines, page, multiple):
    prefix = 'Partial week · in-range totals' if page.partial else 'Week'
    lines.extend(['', f'{prefix}    {page.dates[0]} – {page.dates[-1]}' +
                  ('    Provisional' if page.provisional else '')])
    if page.partial:
        lines.append('Full-week rounding context only    ' + adjustment(page.full.adjustment))
    elif multiple:
        lines.append('Upward rounding    ' + adjustment(page.full.adjustment))

    def cells(days, fmt):
        return [fmt(d) if d and (d.actual_us or d.quarters) else '' if inc else '—'
                for d, inc in zip(days, page.included)]

    def hours(d):
        return quarter_text(d.quarters)

    values = [(cells(r.days, hours), hours(r.amount), duration_text(r.amount.actual_us))
              if r.days else None for r in page.rows]
    sub = 'In range' if page.partial else 'Total'
    totals = [(cells(page.daily, hours), hours(page.amount), ''),
              (cells(page.daily, lambda d: duration_text(d.actual_us)), '', duration_text(page.amount.actual_us))]
    header = ([day_title(d) for d in page.dates], 'POL-R', 'Actual')
    columns = [ds + [s, a] for ds, s, a in [header, *filter(None, values), *totals]]
    sizes = [max(6, max(map(width, col))) for col in zip(*columns)]
    name_width = min(36, max([20] + [width(escaped(r.label.text)) + 2*r.label.depth for r in page.rows]))

    def line(name, data):
        ds, s, a = data
        return pad(name, name_width) + '|' + '|'.join(
            (' ' * (n - width(v)) + v + (' ' if i < 8 else ''))
            for i, (n, v) in enumerate(zip(sizes, ds + [s, a]))).rstrip()

    heading = line('Projects and tasks', header)
    rule = '-' * width(heading)
    lines.extend([heading, rule])
    if not page.rows:
        lines.append('No work in this period.')
    for row, data in zip(page.rows, values):
        depth = row.label.depth
        indent = '  ' * depth if depth < 9 else f'  [level {depth + 1}] '
        parts = list(chunks(escaped(row.label.text), max(4, name_width - len(indent) - 2)))
        name = indent + parts[0]
        lines.append(line(name, data) if data else name)
        lines.extend(indent + '↳ ' + part for part in parts[1:])
    lines.extend([rule, line(sub + ' POL-R (h)', totals[0]), line(sub + ' worked', totals[1])])


def source(entry):
    return {'add_timed_work': 'Manual', 'add_date_only_work': 'Date only'}.get(entry['origin'], 'Timer')


def _log(lines, entries, portions, changes, zone, name, headings, cutoff):
    lines.extend(['', f'ACTUAL WORK    Local time in {zone.key}', RULE,
                  'Work dates reflect corrections. Entered times show when manual work was recorded.'])
    changed = {c.entry['entry_id'] for c in changes}
    for day, rows in groupby(portions, lambda p: p['work_date']):
        rows = list(rows)
        d = civil(day)
        lines.extend(['', f'{DAYS[d.weekday()]}, {MONTHS[d.month-1]} {d.day}, {d.year}    '
                      + exact(sum(r['duration_us'] for r in rows)) + ' worked'])
        data = []
        for p in rows:
            entry = entries[p['entry_id']]
            def endpoint(value):
                return '—' if value is None else clock(value, zone, day=day)
            start, end = endpoint(p['segment_start_utc_us']), endpoint(p['segment_stop_utc_us'])
            info = []
            if p['continues_before']:
                info.append('Continued from previous day.')
            if p['continues_after']:
                info.append('Continues next day.')
            if p['is_running']:
                info.append('Running as of ' + clock(cutoff, zone) + ' (provisional).')
            if p['entry_id'] in changed or (p['revision'] or 0) > 1:
                info.append('Corrected. See change history.' if p['entry_id'] in changed else 'Corrected.')
            if source(entry) != 'Timer':
                info.append('Entered ' + clock(entry['recorded'], zone) + '.')
            data.append(([start, end, exact(p['duration_us']), name(entry['task_id']), source(entry)],
                         info, p['comment'] if p['revision'] == 1 else '', p['task_id']))
        headers = ['Start', 'End', 'Time', 'Task', 'Source']
        widths = [max(5, max(map(width, col))) for col in zip(headers, *(r for r, _, _, _ in data))]
        widths[3] = min(25, max(14, widths[3]))
        def line(values):
            return '  ' + '   '.join(pad(v, n) for n, v in zip(widths, values)).rstrip()
        lines.append(line(headers))
        for fields, info, comment, key in data:
            headings(key)
            pieces = list(chunks(fields[3], widths[3]))
            fields[3] = pieces[0]
            lines.append(line(fields))
            lines.extend('  ' + ' ' * sum(n + 3 for n in widths[:3]) + '↳ ' + text for text in pieces[1:])
            if info:
                lines.extend('  ' + msg for msg in info)
            note(lines, 'Note', comment)
    count = len({p['entry_id'] for p in portions})
    lines.extend(['', 'Actual work total    ' + exact(sum(p['duration_us'] for p in portions))
                  + f"    ({count} {'entry' if count == 1 else 'entries'})"])


def _changes(lines, changes, zone, name, headings, cutoff):
    lines.extend(['', 'CHANGE HISTORY    Already reflected in the totals above', RULE])
    if not changes:
        lines.append('No changes.')
    for change in changes:
        entry, before, after = change.entry, change.before, change.after
        title = {'correction': 'Timer start corrected', 'deletion': source(entry) + ' entry deleted',
                 'edit': source(entry) + ' entry corrected'}[change.event]
        lines.extend(['', f"{clock(after['audit_utc_us'], zone)}    {title}"])
        headings(entry['task_id'])
        for i, part in enumerate(chunks(name(entry['task_id']), 77)):
            lines.append(('  Task       ' if not i else '  ↳          ') + part)
        lines.append('  Recorded   ' + clock(entry['recorded'], zone))

        def describe(row):
            if row['kind'] == 'date_only':
                return row['work_date'] + '    ' + exact(row['duration_us'])
            a, b = row['start_utc_us'], row['stop_utc_us']
            if change.event == 'correction':
                return clock(a, zone)
            return f'{clock(a, zone)} – {clock(b, zone)}    ({exact(b-a)})'

        if change.event == 'deletion':
            lines.append('  Removed    ' + describe(before))
        else:
            lines.extend(['  Original   ' + describe(before), '  Revised    ' + describe(after)])
            if change.event == 'correction':
                stop = after['stop_utc_us']
                lines.append('  Stopped    ' + clock(stop, zone) if stop is not None else
                             '  Running as of ' + clock(cutoff, zone))
        if before.get('revision') == 1:
            note(lines, 'Note', before['comment'])
        note(lines, 'Reason', after['comment'])


def render(candidate, entries, portions, changes):
    c = candidate
    pages = c.weeks()
    amount = total(p.amount for p in pages)
    complete = [p for p in pages if not p.partial]
    zone = load_zone(c.timezone)
    stamp = from_us(c.cutoff_utc_us).astimezone(zone)
    scope = 'All tasks' if c.scope_kind == 'all' else f'Selected tasks ({len(c.tasks)})'
    lines = [f'CHRONICLE    {c.start_date} – {c.end_date}    inclusive',
             f'As of {clock(c.cutoff_utc_us, zone)} {stamp:%Z %z}    {zone.key}    {scope}', '',
             f'Worked  {duration_text(amount.actual_us)}       Suggested POL-R  '
             f'{quarter_text(amount.quarters)} h ({exact(amount.quarters * Q)})']
    if complete:
        lines.append('Rounding (complete weeks)    ' + adjustment(sum(p.full.adjustment for p in complete)))
    if len(complete) != len(pages):
        lines.append('Totals include only dates in range. — means outside the requested dates.')
    lines.extend(['', 'POL-R ENTRY    Suggested decimal hours'])
    for page in pages:
        summary(lines, page, len(pages) > 1)
    lines.extend(['', 'Blank means no work. 0.00 means work with no quarter hour assigned.'])
    names = labels(c.report_context.nodes)
    counts = Counter(x.text for x in names.values() if x.node.kind == 'task')

    def name(task):
        return escaped(names['task', task].text)

    def headings(task):
        label = names['task', task]
        if counts[label.text] == 1 and not label.node.qualify:
            return
        ancestors = []
        while label.node.parent:
            label = names[label.node.parent]
            ancestors.append(label.text)
        for i, text in enumerate(reversed(ancestors)):
            indent = '  ' * (i+1) if i < 10 else f'  [level {i+1}] '
            for j, part in enumerate(chunks(escaped(text), 65)):
                lines.append(indent + ('↳ ' if j else '') + part)

    _log(lines, entries, portions, changes, zone, name, headings, c.cutoff_utc_us)
    _changes(lines, changes, zone, name, headings, c.cutoff_utc_us)
    return '\n'.join(lines) + '\n'
