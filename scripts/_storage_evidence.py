"""Storage-run evidence. Raw pytest bytes never enter the sharing format."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
from xml.etree import ElementTree as ET
import zipfile

from _storage_source import BASE, DIGEST, REPORT, Stop, fresh, identity, read, require, write
from _storage_cases import CASES, nodes

BUDGETS = dict(admission=120, group=180, git=30, idle=90, cleanup=15, final=60, overall=600)
STEPS = ('admission', 'probe', 'inert', 'source', 'runtime', 'g1', 'g2', 'report',
         'recheck', 'cleanup', 'archive')
REASONS = frozenset("""
    PATH_LIMIT UNSAFE_PATH FILE COLLISION PROBE GIT_CONFIG TREE ORIGIN REVISION PARENT
    DELTA DIRTY DRIFT ELEVATION ACCESS VOLUME REDIRECT PYTHON WINDOWS SEPARATION BUSY
    CONTAINMENT EVENTS COLLECTION IMPORT TK SQLITE PYTEST TZDATA VERSION GIT STARTUP
    INERT RUNTIME WARNING XML STDERR CONSOLE EXIT ASSERTION STAGES REPORT FLOOD
    TIMEOUT CANCELLED CLEANUP ARCHIVE IO UNKNOWN PRIVACY
""".split())
CODES = ('PASS', 'FAIL', 'BLOCKED', 'INCOMPLETE', 'TIMEOUT')
STAGES = ('setup', 'call', 'teardown')
OUTCOMES = ('passed', 'failed', 'skipped', 'xfail', 'assertion')
ALLOWED = ('AssertionError', 'OSError', 'PermissionError', 'FileExistsError',
           'FileNotFoundError', 'ValueError', 'RuntimeError', 'TimeoutError',
           'OperationalError', 'IntegrityError', 'UNKNOWN')


def number(value, lo=0, hi=2**31-1):
    return type(value) is int and lo <= value <= hi


def diagnostic(detail):
    require(type(detail) is list and len(detail) == 3, 'EVENTS')
    name, err, win = detail
    return [name if name in ALLOWED else 'UNKNOWN',
            err if number(err, 0, 65535) else None,
            win if number(win, 0, 65535) else None]


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
            + '\n').encode('ascii')


class Trace:
    """Accept a prefix, never infer missing stage or finish events."""
    def __init__(self, group):
        self.group = group
        self.rows = [dict(case=name, status='NOT RUN', setup=None, call=None,
                          teardown=None, junit=None, agreement=None, errors={})
                     for name in CASES[group-1]]
        self.events = []
        self.index, self.next = -1, 'collection'
        self.binding = self.exit = self.native = None
        self.verified = self.assertion = False

    def accept(self, event):
        require(type(event) is list and len(event) == 5, 'EVENTS')
        seq, stage, i, value, detail = event
        require(number(seq) and seq == len(self.events)+1 and number(i, -1, len(self.rows)-1)
                and i == self.index + (stage == 'start'), 'EVENTS')
        if stage == 'refused' and self.next == 'collection':
            raise Stop('COLLECTION')
        if stage == 'warning':
            raise Stop('WARNING')
        require(stage == self.next and stage is not None, 'EVENTS')
        row = self.rows[i]
        if stage in STAGES:
            require(value in OUTCOMES and (value != 'assertion' or stage == 'call'), 'EVENTS')
            if value in ('failed', 'assertion') and detail is not None:
                detail = diagnostic(detail)
                row['errors'][stage] = detail
            elif (self.group == 2 and i == 5 and stage == 'call' and value == 'passed'):
                require(type(detail) is list and len(detail) == 5 and
                        re.fullmatch('test_chicago_week_and_register[0-9]+', detail[0])
                        and all(number(n, 0, 2**128-1) for n in detail[1:]), 'EVENTS')
                self.binding, detail = detail, None
            else:
                require(detail is None, 'EVENTS')
            row[stage] = value
            self.next = ('finish' if stage == 'teardown' else
                         'call' if stage == 'setup' and value == 'passed' else 'teardown')
        elif stage == 'exit':
            require(number(value, 0, 255) and detail is None, 'EVENTS')
            self.exit, self.next = value, None
        else:
            require(value == '' and detail is None, 'EVENTS')
            if stage == 'collection':
                self.next = 'start'
            elif stage == 'start':
                self.index = i
                row['status'], self.next = 'UNFINISHED', 'setup'
            elif stage == 'finish':
                passed = all(row[k] == 'passed' for k in STAGES)
                row['status'] = 'PASS' if passed else 'FAIL'
                self.next = 'start' if i+1 < len(self.rows) and (
                    passed or 'skipped' in row.values() or 'xfail' in row.values()) else 'exit'
        self.events.append([self.group, seq, stage, i, value, detail])

    @property
    def completed(self):
        return sum(r['status'] in ('PASS', 'FAIL') for r in self.rows)

    def consume(self, data, final=False):
        lines = data.split(b'\n')
        require(not final or lines[-1] == b'', 'EVENTS')
        require(len(lines)-1 >= len(self.events) and len(data) <= 65536, 'EVENTS')
        for line in lines[len(self.events):-1]:
            try:
                self.accept(json.loads(line))
            except (TypeError, ValueError, RecursionError) as exc:
                raise Stop('EVENTS') from exc

    def check(self, data, xml, stdout, stderr, path):
        # Replay the settled file to detect any change to live observations.
        self.consume(data, True)
        replay = Trace(self.group)
        replay.consume(data, True)
        require(self.exit is not None and replay.events == self.events
                and replay.binding == self.binding, 'EVENTS')
        results = junit(xml, self.completed)
        for row, (name, status) in zip(self.rows, results):
            require(row['case'] == name, 'XML')
            row['junit'] = status
            row['agreement'] = row['status'] == status
        require(all(r['agreement'] for r in self.rows[:self.completed]), 'XML')
        require(not stderr, 'STDERR')
        require(self.native == self.exit, 'EXIT')
        if self.exit:
            row = self.rows[self.index]
            require(self.exit == 1 and row['setup'] == row['teardown'] == 'passed'
                    and row['call'] == 'assertion' and row['errors'].get('call', [None])[0]
                    == 'AssertionError' and all(r['status'] == 'PASS'
                    for r in self.rows[:self.index]), 'STAGES')
            # Preserve the independent call and JUnit finding even when the
            # terminal summary contradicts it. Only full agreement verifies it.
            self.assertion = True
            failure_console(stdout, self.group, self.index, path)
            self.verified = True
            raise Stop('ASSERTION', 1)
        require(self.completed == len(self.rows) and
                all(r['status'] == 'PASS' for r in self.rows), 'STAGES')
        console(stdout, self.completed, path)
        self.verified = True


def junit(data, count):
    require(0 < len(data) <= 524288 and b'<!' not in data and b'\0' not in data
            and data.count(b'<?') <= int(data.startswith(b'<?xml ')), 'XML')
    try:
        root = ET.fromstring(data.decode('utf-8'))
    except (ValueError, ET.ParseError) as exc:
        raise Stop('XML') from exc
    require(root.tag == 'testsuites' and len(root) == 1 and root[0].tag == 'testsuite', 'XML')
    suite = root[0]
    require(len(suite) == count and suite.get('name') == 'pytest', 'XML')
    results = []
    for case in suite:
        require(case.tag == 'testcase' and set(case.attrib) == {'classname', 'name', 'time'}
                and len(case) <= 1 and (not len(case) or
                (case[0].tag == 'failure' and not len(case[0])
                 and set(case[0].attrib) <= {'message', 'type'})), 'XML')
        results.append((case.get('classname')+'::'+case.get('name'),
                        'FAIL' if len(case) else 'PASS'))
    totals = dict(tests=count, skipped=0, errors=0, failures=sum(s == 'FAIL' for _, s in results))
    for element in (root, suite):
        require(set(element.attrib) <= {'name', 'time', 'hostname', 'timestamp', *totals}
                and all(element.get(k) == str(v) for k, v in totals.items()
                        if element is suite or k in element.attrib), 'XML')
    for element in root.iter():
        require(not (element.tail or '').strip() and
                (element.tag == 'failure' or not (element.text or '').strip())
                and re.fullmatch(r'\d+(\.\d+)?', element.get('time', '0')), 'XML')
    return results


def lines(raw):
    require(len(raw) <= 524288 and raw.endswith(b'\n'), 'CONSOLE')
    try:
        text = raw.decode('utf-8').replace('\r\n', '\n')
    except UnicodeError as exc:
        raise Stop('CONSOLE') from exc
    require('\r' not in text and '\0' not in text, 'CONSOLE')
    return text[:-1].split('\n')


def announcement(line, path):
    return re.fullmatch('-+ generated xml file: ' + re.escape(str(path)) + ' -+', line)


def console(raw, count, path):
    output = lines(raw)
    if len(output) == 3 and announcement(output[1], path):
        output.pop(1)
    require(len(output) == 2 and re.fullmatch(r'\.{%d} +\[100%%\]' % count, output[0])
            and re.fullmatch(fr'{count} passed in \d+\.\d+s( \(\d+:\d+:\d+\))?',
                             output[1]), 'CONSOLE')


def failure_console(raw, group, index, path):
    output = lines(raw)
    approved = nodes(group)
    percent = 100 * (index + 1) // len(approved)
    require(len(output) >= 7 and re.fullmatch(
        r'\.{%d}F(?: +\[ *%d%%\])?' % (index, percent), output[0])
        and re.fullmatch(r'=+ FAILURES =+', output[1]), 'CONSOLE')

    # Parse the fixed tail positionally. A traceback is never an identity source.
    boundary, failed, stop, totals = output[-4:]
    prefix = f'1 failed, {index} passed' if index else '1 failed'
    require(re.fullmatch(r'=+ short test summary info =+', boundary)
            and re.fullmatch('FAILED ' + re.escape(approved[index]) + r'(?: - \S.*)?', failed)
            and re.fullmatch(r'!+ stopping after 1 failures !+', stop)
            and re.fullmatch(prefix + r' in \d+\.\d+s( \(\d+:\d+:\d+\))?', totals), 'CONSOLE')
    body = output[2:-4]
    if announcement(body[-1], path):
        body.pop()
    require(any(line.strip() for line in body), 'CONSOLE')
    for line in body:
        require(not re.match(r'(?:=+ (?:FAILURES|short test summary info) =+|FAILED |'
                             r'!+ stopping after |-+ generated xml file: )', line), 'CONSOLE')


def chicago(base, logs, binding):
    require(binding is not None, 'REPORT')
    name, dev, ino, file_dev, file_ino = binding
    directory = base/name
    original, copy = directory/REPORT, logs/REPORT
    identity(base, True)
    # Do not traverse pytest's "current" convenience links.
    matches = []
    for path in base.iterdir():
        if path.name.endswith('current') and path.is_symlink():
            continue
        identity(path, True)
        matches.extend(p for p in path.iterdir() if p.name.casefold() == REPORT.casefold())
    require(matches == [original] and matches[0].name == REPORT
            and identity(directory, True) == (dev, ino)
            and identity(original) == (file_dev, file_ino), 'REPORT')
    data = read(original, 65536)
    require(hashlib.sha256(data).hexdigest() == DIGEST, 'REPORT')
    write(copy, data)
    require(read(copy) == read(original) == data and identity(original) == (file_dev, file_ino)
            and identity(directory, True) == (dev, ino), 'REPORT')
    return data


def versions(data):
    require(type(data) is dict and set(data) == {'python', 'sqlite', 'pytest', 'tzdata', 'tk', 'tcl'}
            and all(type(v) is list and 2 <= len(v) <= 4 and all(number(n, 0, 65535) for n in v)
                    for v in data.values()) and data['tzdata'] == [2026, 5]
            and data['python'][:2] in ([3, 13], [3, 14], [3, 15])
            and data['pytest'][0] >= 8 and data['sqlite'] >= [3, 37], 'RUNTIME')
    return data


class Record:
    """Closed projection. No generic metadata, labels, log text or exception messages."""
    def __init__(self, token, build):
        self.token, self.build = token, build
        self.source = self.runtime = self.report = self.first = None
        self.traces = [Trace(1), Trace(2)]
        self.isolated = self.rechecked = False
        self.cleanup = True
        self.code = 0
        self.issue = None
        self.times = {}

    def fail(self, step, error):
        if (not self.first and error.reason == 'CONSOLE' and step in ('g1', 'g2')
                and self.traces[int(step[1])-1].assertion):
            self.first = (step, 'ASSERTION')
        if not self.first:
            self.first = (step, error.reason)
            self.code = error.code
        if error.code == 3:
            self.issue = error.reason
            self.code = 3

    def payload(self):
        require(re.fullmatch('[0-9a-f]{16}', self.token)
                and (self.build is None or number(self.build, 22000, 999999))
                and self.cleanup is True and type(self.isolated) is bool
                and type(self.rechecked) is bool and set(self.times) <= set(STEPS)
                and all(number(n, 0, 600000) for n in self.times.values())
                and number(self.code, 0, 4), 'PRIVACY')
        require(self.issue is None or self.issue in REASONS, 'PRIVACY')
        if self.first:
            require(len(self.first) == 2 and self.first[0] in STEPS
                    and self.first[1] in REASONS and self.code != 0, 'PRIVACY')
        else:
            require(self.code == 0, 'PRIVACY')
        if self.source:
            s = self.source
            require(set(s) == {'revision', 'parent', 'tree', 'files', 'runner'}
                    and s['parent'] == BASE and number(s['files'], 1, 128)
                    and all(re.fullmatch('[a-f0-9]{40}', s[k]) for k in ('revision', 'tree'))
                    and re.fullmatch('[a-f0-9]{64}', s['runner']), 'PRIVACY')
        else:
            require(self.source is None, 'PRIVACY')
        if self.runtime is not None:
            versions(self.runtime)
        groups, rows, events = [], [], []
        require(len(self.traces) == 2, 'PRIVACY')
        for group, trace in enumerate(self.traces, 1):
            replay = Trace(group)
            for event in trace.events:
                values = event[1:]
                if group == 2 and values[1:4] == ['call', 5, 'passed']:
                    values[-1] = trace.binding
                replay.accept(values)
            require(encode(replay.events) == encode(trace.events)
                    and len(trace.rows) == len(replay.rows)
                    and trace.exit == replay.exit and type(trace.verified) is bool
                    and (trace.native is None or number(trace.native, -2**31, 2**32-1)), 'PRIVACY')
            events.extend(replay.events)
            for row, expected in zip(trace.rows, replay.rows):
                status = row['junit']
                require(status in (None, 'PASS', 'FAIL'), 'PRIVACY')
                if status:
                    expected.update(junit=status, agreement=status == expected['status'])
                require(encode(row) == encode(expected), 'PRIVACY')
                rows.append(expected)
            if trace.verified:
                require(trace.native == trace.exit and trace.exit in (0, 1)
                        and replay.next is None and replay.completed > 0
                        and sum(r['status'] == 'FAIL' for r in replay.rows) == trace.exit
                        and all(r['agreement'] for r in replay.rows[:replay.completed])
                        and (trace.exit == 1 or replay.completed == len(replay.rows)), 'PRIVACY')
            groups.append(dict(native=trace.native, pytest=trace.exit, verified=trace.verified,
                               completed=replay.completed, expected=len(replay.rows)))
        passed = [t.verified and t.exit == 0 for t in self.traces]
        require(passed[0] or (not self.traces[1].events and self.traces[1].native is None),
                'PRIVACY')
        if self.code in (0, 1):
            require(self.source and self.runtime and self.isolated and self.rechecked, 'PRIVACY')
        if self.code == 0:
            require(all(passed) and self.report is not None, 'PRIVACY')
        if self.code == 1:
            require(self.first[1] == 'ASSERTION' and any(
                t.verified and t.exit == 1 and t.rows[t.index]['call'] == 'assertion'
                for t in self.traces), 'PRIVACY')
        if self.code == 2:
            require(not events and all(g['native'] is None for g in groups), 'PRIVACY')
        if self.code == 4:
            require(self.first[1] in ('TIMEOUT', 'CANCELLED'), 'PRIVACY')
        summary = dict(schema=1, run=self.token, scope='PORTABLE' if self.build is None else 'WINDOWS',
                       build=self.build, architecture='x64', source=self.source, runtime=self.runtime,
                       private_storage=True, isolated=self.isolated, cleanup=self.cleanup,
                       rechecked=self.rechecked, groups=groups, elapsed_ms=self.times,
                       deadlines_s=BUDGETS, first=self.first, evidence_issue=self.issue,
                       outcome=CODES[self.code],
                       chicago=DIGEST if self.report is not None else None,
                       unverified=['process_exclusion', 'raw_file_identity', 'launcher', 'focus',
                                   'dialogs', 'layout', 'clock', 'sleep', 'power_loss'])
        files = {'summary.json': encode(summary), 'cases.json': encode(rows),
                 'events.jsonl': b''.join(map(encode, events))}
        if self.report is not None:
            require(all(passed) and hashlib.sha256(self.report).hexdigest() == DIGEST, 'REPORT')
            files[REPORT] = self.report
        files['SHA256SUMS'] = b''.join(
            f'{hashlib.sha256(data).hexdigest()}  {name}\n'.encode() for name, data in files.items())
        require(all(len(v) <= 65536 for v in files.values()), 'ARCHIVE')
        return files


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', allowZip64=False) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100600 << 16
            z.writestr(info, data)
    return out.getvalue()


def verify(path, record):
    data = read(path, 262144)
    files = record.payload()
    # Comparing the canonical encoding also checks local headers, metadata,
    # comments, padding, duplicate names and trailing bytes before decompression.
    require(data == archive(files), 'ARCHIVE')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(z.namelist() == list(files) and z.testzip() is None and
                all(z.read(k) == v for k, v in files.items()), 'ARCHIVE')
    return hashlib.sha256(data).hexdigest()


def deliver(run, record, guard):
    data = archive(record.payload())
    stage = run/'archive.part'
    target = run/f'Chronicle-Storage-{record.token}.zip'
    guard()
    fresh(target)
    write(stage, data)
    guard()
    before = verify(stage, record)
    guard()
    if os.name == 'nt':
        os.rename(stage, target)  # Windows refuses an existing target
    else:
        os.link(stage, target)
        stage.unlink()
    guard()
    after = verify(target, record)
    require(before == after, 'ARCHIVE')
    return target, after
