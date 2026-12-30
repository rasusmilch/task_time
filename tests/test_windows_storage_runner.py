"""Development controls only. PORTABLE runs make no Windows qualification claim."""
from contextlib import contextmanager, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
try:
    import qualify_windows_storage as runner
    import _storage_source as source
    import _storage_cases as cases
    import _storage_evidence as evidence
finally:
    sys.path.pop(0)


def test_command_and_pins(tmp_path):
    root = tmp_path / 'Å space'
    rev = 'e' * 40
    args = ['--expected-revision', rev, '--work-root', str(root)]
    assert runner.arguments(args) == (rev, root)
    for bad in ['HEAD', 'a'*39, 'A'*40, rev + '\n', '1'*41, '../../']:
        with pytest.raises(ValueError):
            runner.arguments([args[0], bad, *args[2:]])
    for extra in ['--help', '--simulate', '--plugin']:
        with pytest.raises(ValueError):
            runner.arguments(args + [extra])
    for name, pin in runner.PINS.items():
        data = (ROOT / 'scripts' / (name + '.py')).read_bytes().replace(b'\r\n', b'\n')
        assert runner.trusted(data, pin) == runner.trusted(data.replace(b'\n', b'\r\n'), pin)
        with pytest.raises(ValueError):
            runner.trusted(data + b' ', pin)


def test_paths_and_probe(tmp_path, monkeypatch):
    source.budget('C:\\' + 'a'*235 + '😀')
    for bad in ('C:\\' + 'a'*236 + '😀', 'C:\\NUL.txt', 'a:b:c', 'a. ', 'x/../a'):
        with pytest.raises(source.Stop):
            source.budget(bad)
    probe = tmp_path / 'p'
    probe.write_bytes(b'sentinel')
    with pytest.raises(FileExistsError):
        source.probe(probe)
    assert probe.read_bytes() == b'sentinel'
    probe.unlink()
    source.probe(probe)
    assert not probe.exists()
    with monkeypatch.context() as patch:
        patch.setattr(os, 'close', lambda fd: (real_close(fd), 1/0))
        with pytest.raises(ZeroDivisionError):
            source.probe(probe)
    if os.name != 'nt':
        assert probe.read_bytes() == b'1'


real_close = os.close


CANARY = 'DO_NOT_SHARE_77'


class PortableHost:
    closes = 0

    def close(self):
        self.closes += 1

    build = system = None
    image = Path(sys.executable).resolve()
    site = Path(pytest.__file__).parents[1]
    git = Path(shutil.which('git'))

    def secure(self, path):
        source.chain(path)

    def check(self):
        pass


posix_job = pytest.mark.skipif(os.name != 'posix', reason='POSIX development process adapter')


class PortableJob:
    """POSIX test adapter only. No controller process belongs to this session."""
    process = None

    def start(self, argv, env, cwd, streams, before_resume):
        before_resume()
        if '_storage_cases.py' in ' '.join(argv):
            # This Cloud venv gets packaging and pygments from the distro.
            # Explicit test dependencies without running site or .pth hooks.
            import packaging
            import pygments
            dirs = sorted({str(Path(p.__file__).parents[1]) for p in (packaging, pygments)}
                          - {str(PortableHost.site)})
            argv = argv[:6] + ['-c', f'import runpy,sys;sys.path.extend({dirs!r});'
                               'sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name="__main__")',
                               *argv[6:]]
        self.process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=streams[0],
                                        stdout=streams[1], stderr=streams[2], start_new_session=True)

    def poll(self):
        return self.process.poll() if self.process else None

    def empty(self):
        if self.process is None:
            return True
        self.poll()
        try:
            os.killpg(self.process.pid, 0)
        except ProcessLookupError:
            return True
        return False

    def terminate(self):
        os.killpg(self.process.pid, signal.SIGKILL)

    def close(self):
        pass


def git(root, *args):
    return subprocess.check_output([str(PortableHost.git), *args], cwd=root,
                                   env=source.environment(root, None)).decode().strip()


def fixture_repo(tmp_path, monkeypatch, defect=''):
    root = tmp_path/'source Ω'
    root.mkdir()
    git(root, 'init', '-q', '-b', source.BRANCH)
    git(root, 'remote', 'add', 'origin', source.ORIGIN)
    for name in ('src', 'tests', 'scripts', 'docs'):
        shutil.copytree(ROOT/name, root/name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in ('.gitignore', '.gitkeep', 'AGENTS.md', 'README.md', 'pyproject.toml',
                 'requirements.txt', 'run_chronicle.py'):
        shutil.copyfile(ROOT/name, root/name)
    # Only six files differ. All three invariant helpers live in both trees.
    for name in source.DELTA:
        (root/name).write_bytes(b'# synthetic parent\n')
    if defect:
        path = root/'tests/test_store.py'
        if defect in ('foreign', 'reviewed', 'weekly'):
            file, signature, condition = {
                'foreign': ('test_store', 'test_invalid_current_database_refuses(client,damage)',
                            "damage != 'foreign'"),
                'reviewed': ('test_report_integrity', 'test_genuine_registered_observations'
                             '(tmp_path, monkeypatch, era, commit)', "era != 'reviewed'"),
                'weekly': ('test_weekly', 'test_chicago_week_and_registered_bytes(client, tmp_path)',
                           'False'),
            }[defect]
            path = root/'tests'/f'{file}.py'
            start = f'def {signature}:\n'
            text = path.read_text().replace(start, start+f'    assert {condition}, "{CANARY}"\n')
        elif defect == 'extra':
            text = path.read_text() + '\ndef test_extra():\n    assert False\n'
        else:
            text = path.read_text().replace('    s=client.store;c=',
                                            '    '+defect+'\n    s=client.store;c=', 1)
        path.write_text(text)

    def commit():
        git(root, 'add', '.')
        git(root, '-c', 'user.name=control', '-c', 'user.email=a@example.invalid',
            'commit', '-qm', 'disposable')
        return git(root, 'rev-parse', 'HEAD')

    base = commit()
    monkeypatch.setattr(source, 'BASE', base)
    monkeypatch.setattr(evidence, 'BASE', base)
    monkeypatch.setattr(source, 'BASE_TREE', git(root, 'rev-parse', 'HEAD^{tree}'))
    for name in source.DELTA:
        (root/name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT/name, root/name)
    revision = commit()
    files = git(root, 'ls-files').splitlines()
    assert len(files) == 92
    for tip in (base, revision):
        assert git(root, 'ls-tree', '-r', '--name-only', tip).splitlines() == files
        for helper in ('_storage_evidence', '_storage_cases', '_storage_windows'):
            name = f'scripts/{helper}.py'
            assert git(root, 'rev-parse', f'{tip}:{name}') == git(root, 'hash-object', name)
            assert (root/name).read_bytes() == (ROOT/name).read_bytes()
    assert set(git(root, 'diff', '--name-only', base, revision).splitlines()) == source.DELTA
    (root/'.venv').mkdir()
    (root/'.venv/sitecustomize.py').write_text('raise SystemExit(99)')
    return root, revision


def make(tmp_path, root=ROOT, revision='0'*40, job=PortableJob, watch=None):
    work = tmp_path/('π '+CANARY)
    work.mkdir(exist_ok=True)
    run = work/('r-'+os.urandom(8).hex())
    watch = watch or runner.Watch(time.monotonic())
    return runner.Controller(PortableHost(), job, root, run, revision, watch)


def independent(path, digest):
    raw = path.read_bytes()
    assert CANARY.encode() not in raw and str(path.parent).encode() not in raw
    assert hashlib.sha256(raw).hexdigest() == digest
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None and not z.comment
        names = z.namelist()
        assert names[:3] == ['summary.json', 'cases.json', 'events.jsonl']
        assert names[3:] in (['SHA256SUMS'], [source.REPORT, 'SHA256SUMS'])
        for entry in z.infolist():
            assert entry.date_time == (1980, 1, 1, 0, 0, 0)
            assert not entry.extra and not entry.comment and entry.compress_type == 0
            assert entry.external_attr == 0o100600 << 16
        assert z.read('SHA256SUMS').decode().splitlines() == [
            hashlib.sha256(z.read(n)).hexdigest()+'  '+n for n in names[:-1]]
        summary = json.loads(z.read('summary.json'))
        assert summary['scope'] == 'PORTABLE'
        rows = json.loads(z.read('cases.json'))
        assert [r['case'] for r in rows] == [*cases.CASES[0], *cases.CASES[1]]
        return summary, rows


@pytest.mark.parametrize('defect,expected', [
    ('', 0), (f'assert False, "{CANARY}"', 1), ('extra', 3),
    ('import warnings; warnings.warn("notice")', 3),
    ('stderr', 3),
])
@posix_job
def test_portable_selection(tmp_path, monkeypatch, capsys, defect, expected):
    if defect == 'stderr':
        # Bypass pytest's fd capture by writing through its session teardown below.
        defect = f'import atexit, sys; atexit.register(lambda:print("{CANARY}",file=sys.stderr))'
    root, revision = fixture_repo(tmp_path, monkeypatch, defect)
    c = make(tmp_path, root, revision)
    monkeypatch.setenv('PYTEST_ADDOPTS', '--collect-only')
    monkeypatch.setenv('PYTHONPATH', str(root/'.venv'))
    monkeypatch.setenv('CHRONICLE_CAPTURE', '1')
    (code, reason, delivery), private = public_result(c, capsys)
    assert private['cleanup']
    assert os.environ['PYTEST_ADDOPTS'] == '--collect-only'
    assert not {'PYTEST_ADDOPTS', 'PYTHONPATH', 'CHRONICLE_CAPTURE'}.intersection(c.env)
    assert code == expected and delivery, (code, reason, c.record.first)
    summary, rows = independent(*delivery)
    assert summary['rechecked'] and summary['cleanup']
    if not defect:
        assert all(r['agreement'] and r['status'] == 'PASS' for r in rows)
        assert [g['completed'] for g in summary['groups']] == [11, 6]
        assert hashlib.sha256((c.logs/source.REPORT).read_bytes()).hexdigest() == source.DIGEST
        shutil.copyfile(delivery[0], tmp_path/'PORTABLE-success.zip')
        assert evidence.verify(delivery[0], c.record) == delivery[1]
        with pytest.raises(source.Stop, match='COLLISION'):
            evidence.deliver(c.run, c.record, c.boundaries)
        with monkeypatch.context() as patch:
            patch.setattr(evidence, 'read', lambda *args: b'truncated')
            with pytest.raises(source.Stop):
                evidence.verify(delivery[0], c.record)
        t = c.record.traces[1]
        base = c.run/'b2'
        target = base/t.binding[0]/source.REPORT
        extra = base/'extra'
        extra.mkdir()
        (extra/source.REPORT).write_bytes(target.read_bytes())
        with pytest.raises(source.Stop):
            evidence.chicago(base, tmp_path, t.binding)
        (extra/source.REPORT).unlink()
        with monkeypatch.context() as patch:
            patch.setattr(evidence, 'write', lambda p, data: p.write_bytes(b'changed'))
            with pytest.raises(source.Stop):
                evidence.chicago(base, tmp_path, t.binding)
        target.write_bytes(b'damaged')
        with pytest.raises(source.Stop):
            evidence.chicago(base, tmp_path, t.binding)
        target.unlink()
        with pytest.raises(source.Stop):
            evidence.chicago(base, tmp_path, t.binding)
    else:
        assert not (c.run/'b2').exists() and all(r['status'] == 'NOT RUN' for r in rows[11:])
        if expected == 1:
            assert rows[0]['call'] == 'assertion' and rows[0]['agreement']
            assert all(r['status'] == 'NOT RUN' for r in rows[1:])
            shutil.copyfile(delivery[0], tmp_path/'PORTABLE-failure.zip')
        elif defect == 'extra':
            assert reason == 'COLLECTION' and not (c.run/'b1').exists()
        elif 'warnings' in defect:
            assert reason == 'WARNING'
        else:
            assert reason == 'STDERR' and summary['groups'][0]['native'] == 0


@posix_job
def test_source_and_recheck(tmp_path, monkeypatch):
    root, rev = fixture_repo(tmp_path, monkeypatch)
    c = make(tmp_path, root, rev)
    c.prepare()
    with monkeypatch.context() as patch:
        patch.setattr(source, 'BASE_TREE', 'a'*40)
        with pytest.raises(source.Stop, match='PARENT'):
            c.repo.inspect()
    with monkeypatch.context() as patch:
        other = git(root, '-c', 'user.name=control', '-c', 'user.email=a@example.invalid',
                    'commit-tree', 'HEAD^{tree}', '-m', 'different parent')
        patch.setattr(source, 'BASE', other)
        patch.setattr(source, 'BASE_TREE', git(root, 'rev-parse', 'HEAD^{tree}'))
        with pytest.raises(source.Stop, match='PARENT'):
            c.repo.inspect()
    git(root, 'remote', 'set-url', 'origin', 'https://example.invalid/other')
    with pytest.raises(source.Stop, match='ORIGIN'):
        c.repo.inspect()
    git(root, 'remote', 'set-url', 'origin', source.ORIGIN)
    git(root, 'config', 'core.autocrlf', 'true')
    target = root/source.ENTRY
    blob = target.read_bytes()
    target.write_bytes(blob.replace(b'\n', b'\r\n'))
    # Model a clean CRLF checkout including the index stat cache.
    git(root, 'add', source.ENTRY)
    c.repo.install()
    assert (c.repo.snapshot/source.ENTRY).read_bytes() == blob
    assert not (c.repo.snapshot/'.venv').exists()
    assert c.env['GIT_ALLOW_PROTOCOL'] == '' and c.env['GIT_NO_LAZY_FETCH'] == '1'
    c.repo.recheck()
    target.write_bytes(blob+b' ')
    with pytest.raises(source.Stop, match='DIRTY'):
        c.repo.recheck()
    target.unlink()
    with pytest.raises(source.Stop, match='DIRTY'):
        c.repo.recheck()
    target.write_bytes(blob)
    (c.repo.snapshot/source.ENTRY).write_bytes(b'drift')
    with pytest.raises(source.Stop, match='DRIFT'):
        c.repo.recheck()
    git(root, 'config', 'core.fsmonitor', 'no-command')
    with pytest.raises(source.Stop, match='GIT_CONFIG'):
        c.repo.inspect()


def test_private_boundaries(tmp_path):
    c = make(tmp_path)
    c.run.mkdir()
    marker = c.run/'prior'
    marker.write_bytes(b'old')
    with pytest.raises(FileExistsError):
        c.prepare()
    assert marker.read_bytes() == b'old'
    linked = tmp_path/'redirect'
    linked.symlink_to(c.run, target_is_directory=True)
    with pytest.raises(source.Stop):
        source.chain(linked)
    with pytest.raises(source.Stop):
        source.fresh(marker)
    with pytest.raises(source.Stop):
        source.layout(tmp_path/('x'*160))
    c = make(tmp_path)
    c.prepare()
    logs = c.logs
    logs.rename(c.run/'prior')
    logs.mkdir()
    with pytest.raises(source.Stop, match='REDIRECT'):
        c.guard()


@pytest.mark.parametrize('collision', ['b1', 'l/g1.events', 'l/g1.xml'])
def test_fresh_test_paths(tmp_path, collision):
    c = make(tmp_path)
    c.prepare()
    previous = c.run/collision
    if collision == 'b1':
        previous.mkdir()
    else:
        previous.write_bytes(b'old')
    with pytest.raises(source.Stop):
        source.fresh(previous)
    assert previous.is_dir() or previous.read_bytes() == b'old'


def test_preowned_channel(tmp_path, monkeypatch):
    path = tmp_path/'events'
    with path.open('xb', buffering=0) as stream:
        plugin = cases.observer(pytest, 1, stream)
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'open', lambda *a, **k: pytest.fail('observer reopened file'))
            patch.setattr(os, 'open', lambda *a, **k: pytest.fail('observer reopened fd'))
            plugin.record('collection')
    assert json.loads(path.read_bytes()) == [1, 'collection', -1, '', None]


@pytest.mark.parametrize('change', ['wrong', 'duplicate', 'reorder', 'deselected', 'missing'])
def test_literal_inventory(change):
    from types import SimpleNamespace
    names = cases.nodes(1)
    plugin = cases.observer(pytest, 1, io.BytesIO())
    if change == 'wrong':
        names[0] = names[0].upper()
    if change == 'duplicate':
        names[3] = names[2]
    if change == 'reorder':
        names.reverse()
    if change == 'deselected':
        plugin.pytest_deselected([object()])
    if change == 'missing':
        names.pop()
    session = SimpleNamespace(items=[SimpleNamespace(nodeid=n) for n in names], testsfailed=0)
    with pytest.raises(pytest.exit.Exception):
        plugin.pytest_collection_finish(session)


def good_stream():
    events = [['collection', -1, '', None]]
    for i in range(11):
        events += [['start', i, '', None], *[[s, i, 'passed', None] for s in evidence.STAGES],
                   ['finish', i, '', None]]
    events.append(['exit', 10, 0, None])
    return b''.join(evidence.encode([n, *e]) for n, e in enumerate(events, 1))


def good_xml():
    body = ''.join(f'<testcase classname="{cls}" name="{name}" time="0.1"/>'
                   for cls, name in (n.split('::') for n in cases.CASES[0]))
    return (f'<testsuites tests="11"><testsuite name="pytest" hostname="{CANARY}" tests="11"'
            f' skipped="0" errors="0" failures="0">{body}</testsuite></testsuites>').encode()


def test_strict_events_xml_and_console():
    raw, xml = good_stream(), good_xml()
    out = b'...........   [100%]\n11 passed in 1.10s\n'

    def check(data=raw, doc=xml, stdout=out, err=b'', native=0):
        t = evidence.Trace(1)
        t.native = native
        t.check(data, doc, stdout, err, Path('x.xml'))
        return t

    assert check().verified
    assert check(stdout=out.replace(b'11 passed', b'-- generated xml file: x.xml --\n11 passed')).verified
    for bad in (raw[:-1], raw.split(b'[57,')[0], raw+b'[]\n', raw+b'CANARY\n',
                raw.replace(b'"setup"', b'"call"', 1), raw.replace(b'[3,', b'[2,', 1),
                raw.replace(b'passed', b'skipped', 1), raw.replace(b'passed', b'xfail', 1)):
        with pytest.raises(source.Stop):
            check(data=bad)
    for bad in (xml[:-4], b'<!DOCTYPE bad>'+xml, xml+b'\n'*524289,
                xml.replace(b'11', b'10', 1), xml.replace(b'foreign', b'marker'),
                xml.replace(b'test_store', b'test_Store', 1),
                xml.replace(b'/>', b'><skipped/></testcase>', 1),
                xml.replace(b'/>', b'><system-out/></testcase>', 1),
                xml.replace(b'errors="0"', b'errors="1"')):
        with pytest.raises(source.Stop):
            check(doc=bad)
    for bad in (out+b'diagnostic\n', out.replace(b'11', b'12'),
                out.replace(b'100', b'90'), out.replace(b'.', b'X', 1)):
        with pytest.raises(source.Stop):
            check(stdout=bad)
    with pytest.raises(source.Stop):
        check(native=123)
    with pytest.raises(source.Stop):
        check(err=CANARY.encode())


def test_partial_archive_and_sanitization(tmp_path):
    record = evidence.Record('c'*16, None)
    record.fail('g1', source.Stop('TIMEOUT', 4))
    t = record.traces[0]
    t.consume(b'\n'.join(good_stream().splitlines()[:7])+b'\n')
    t.accept([8, 'setup', 1, 'failed', [CANARY, -10, 5]])
    path, digest = evidence.deliver(tmp_path, record, lambda: None)
    summary, rows = independent(path, digest)
    assert rows[0]['status'] == 'PASS' and rows[1]['status'] == 'UNFINISHED'
    assert rows[1]['errors']['setup'] == ['UNKNOWN', None, 5]
    assert rows[2]['status'] == 'NOT RUN' and summary['outcome'] == 'TIMEOUT'
    for field in ('case', 'unapproved'):
        t.rows[0][field] = CANARY
        with pytest.raises(source.Stop):
            record.payload()
        t.rows[0].pop(field)
        t.rows[0]['case'] = cases.CASES[0][0]
    for bad in ('../file', CANARY, 'b'*17):
        record.token = bad
        with pytest.raises(source.Stop):
            record.payload()


def test_zip_attacks(tmp_path, monkeypatch):
    record = evidence.Record('c'*16, None)
    record.fail('runtime', source.Stop('IMPORT', 2))
    path, digest = evidence.deliver(tmp_path, record, lambda: None)
    raw = path.read_bytes()
    redirected = tmp_path/'elsewhere'
    redirected.symlink_to(path)
    with pytest.raises(source.Stop):
        evidence.verify(redirected, record)
    with pytest.raises(source.Stop):
        evidence.deliver(tmp_path, record, lambda: None)
    assert path.read_bytes() == raw
    for extra in ['../'+CANARY, 'extra', 'summary.json']:
        stream = io.BytesIO(raw)
        with zipfile.ZipFile(stream, 'a') as z:
            if extra == 'summary.json':
                with pytest.warns(UserWarning, match='Duplicate'):
                    z.writestr(extra, b'{}')
            else:
                z.writestr(extra, b'')
        path.write_bytes(stream.getvalue())
        with pytest.raises(source.Stop):
            evidence.verify(path, record)
    for bad in [raw[:-1], raw+b'junk', b'X'*262145, raw.replace(b'BLOCKED', b'REFUSED'),
                evidence.archive({**record.payload(), 'SHA256SUMS': b'wrong'})]:
        path.write_bytes(bad)
        with pytest.raises(source.Stop):
            evidence.verify(path, record)
    path.unlink()
    monkeypatch.setattr(evidence, 'write', lambda *a: (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        evidence.deliver(tmp_path, record, lambda: None)
    assert not path.exists()


@posix_job
def test_live_children_and_startup(tmp_path):
    c = make(tmp_path)
    c.prepare()

    def run(label, program):
        return c.command(label, [sys.executable, '-I', '-S', '-B', '-c', program], c.run)

    assert run('stdin', 'import sys;print(sys.stdin.read()=="")') == (0, b'True\n', b'')
    assert run('partial', 'import os;os.write(1,b"abc");os._exit(9)') == (9, b'abc', b'')
    assert run('descendant', 'import subprocess,sys;subprocess.run('
               '[sys.executable,"-I","-S","-c","print(18)"],check=True)') == (0, b'18\n', b'')
    with pytest.raises(OSError):
        c.command('bad', [str(tmp_path/'missing')], c.run)
    assert (c.logs/'bad.out').exists() and (c.logs/'bad.err').exists()
    with pytest.raises(source.Stop, match='FLOOD'):
        run('flood', 'import sys;sys.stdout.buffer.write(bytes(9<<20))')


@pytest.mark.parametrize('kind', ['quiet', 'noisy', 'stalled', 'cancel'])
@posix_job
def test_stops_only_owned_group(tmp_path, kind, monkeypatch):
    monkeypatch.setitem(evidence.BUDGETS, 'idle', .32)
    c = make(tmp_path)
    c.prepare()
    program = 'import os,time\nwhile True: time.sleep(.01)'
    trace = c.record.traces[0]
    if kind == 'noisy':
        program = 'import os,time\nwhile True: os.write(1,b".");time.sleep(.005)'
    if kind == 'stalled':
        prefix = b'\n'.join(good_stream().splitlines()[:2])+b'\n'
        program = f'open("l/g1.events","xb").write({prefix!r})\n'+program
    if kind == 'cancel':
        threading.Timer(.1, lambda: setattr(c.watch, 'cancel', 'CANCELLED')).start()
    unrelated = subprocess.Popen([sys.executable, '-I', '-S', '-c', 'input()'],
                                 stdin=subprocess.PIPE)
    try:
        start = time.monotonic()
        with pytest.raises(source.Stop, match='CANCELLED' if kind == 'cancel' else 'TIMEOUT'):
            c.command('g1', [sys.executable, '-I', '-S', '-c', program], c.run, trace=trace)
        assert time.monotonic()-start < 3 and unrelated.poll() is None
        assert c.record.cleanup and trace.native is not None
        if kind == 'stalled':
            assert trace.rows[0]['status'] == 'UNFINISHED'
        assert not (c.logs/'g2.out').exists()
    finally:
        unrelated.communicate(b'\n', timeout=3)


def test_heartbeat_and_absolute_deadline():
    now = [0.]
    messages = []
    w = runner.Watch(0, lambda: now[0], messages.append)
    for n in range(13):
        now[0] = n
        w.beat()
    assert len(messages) == 3 and '12.0s idle' in messages[-1]
    now[0] = 119
    w.tick('progress')
    now[0] = 120
    with pytest.raises(source.Stop, match='TIMEOUT'):
        w.tick('late success')
    w.finalize()
    assert w.left() == 180


@posix_job
def test_uncertain_cleanup(tmp_path):
    class Broken(PortableJob):
        def terminate(self):
            super().terminate()
            self.process.wait(timeout=3)
            raise OSError('cleanup uncertain')

    c = make(tmp_path, job=Broken)
    c.prepare()
    c.watch.end = time.monotonic()+.3
    with pytest.raises(source.Stop, match='CLEANUP'):
        c.command('hang', [sys.executable, '-I', '-S', '-c', 'import time; time.sleep(3)'], c.run)
    assert not c.record.cleanup and c.record.first[1] == 'TIMEOUT'
    with pytest.raises(source.Stop):
        c.record.payload()


def test_no_escape_and_deadline_precedence(tmp_path):
    for blocked in (tmp_path, tmp_path/'cq'/'current', tmp_path/'cq'):
        with pytest.raises(source.Stop, match='SEPARATION'):
            source.separation(tmp_path/'cq', [blocked])
    now = [0]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    record = evidence.Record('1'*16, None)
    w.transition('g1', 'inventory', record)
    assert w.left() == 180
    w.tick('collection')
    assert w.left() == 90
    w.child_end = 30
    assert w.left() == 30
    now[0] = 31
    with pytest.raises(source.Stop):
        w.tick('late')
    w.finalize()
    assert w.left() == 91
    now[0] = 90
    w.finalize()
    assert w.left() == 91


WINDOWS = ROOT/'scripts/_storage_windows.py'


def windows_spec():
    spec = importlib.util.spec_from_file_location('_storage_windows', WINDOWS)
    assert spec and spec.loader and Path(spec.origin).resolve(strict=True) == WINDOWS
    return spec


@contextmanager
def bound_source():
    assert Path(source.__file__).resolve(strict=True) == ROOT/'scripts/_storage_source.py'
    absent = object()
    previous = sys.modules.get('_storage_source', absent)
    sys.modules['_storage_source'] = source
    try:
        yield
    finally:
        if previous is absent:
            sys.modules.pop('_storage_source', None)
        else:
            sys.modules['_storage_source'] = previous


def windows_helper():
    assert sys.platform == 'win32'
    spec = windows_spec()
    module = importlib.util.module_from_spec(spec)
    with bound_source():
        spec.loader.exec_module(module)
    assert Path(module.__file__).resolve(strict=True) == WINDOWS
    assert Path(module.__spec__.origin).resolve(strict=True) == WINDOWS
    return module


def test_windows_discovery(tmp_path, monkeypatch):
    before = sys.path[:]
    assert str(ROOT/'scripts') not in before
    assert Path(windows_spec().origin) == WINDOWS
    conflict = tmp_path/'_storage_windows.py'
    conflict.write_text('raise AssertionError("ambient module executed")')
    with monkeypatch.context() as patch:
        patch.syspath_prepend(str(tmp_path))
        for name in ('_storage_source', '_storage_windows'):
            patch.setitem(sys.modules, name, object())
        saved = {n: sys.modules[n] for n in ('_storage_source', '_storage_windows')}
        assert Path(windows_spec().origin) == WINDOWS
        with bound_source():
            assert sys.modules['_storage_source'] is source
        with pytest.raises(RuntimeError):
            with bound_source():
                raise RuntimeError('loader failure')
        assert all(sys.modules[n] is value for n, value in saved.items())
        wrong = importlib.util.spec_from_file_location('_storage_windows', conflict)
        patch.setattr(importlib.util, 'spec_from_file_location', lambda *args: wrong)
        with pytest.raises(AssertionError):
            windows_spec()
    assert sys.path == before


native = pytest.mark.skipif(sys.platform != 'win32', reason='requires native Windows 11 x64')


@native
def test_native_host_and_interpreter(tmp_path):
    win = windows_helper()
    assert win.platform() >= 22000
    assert win.user().startswith('S-1-')
    assert win.local(win.git_installation(), True)
    assert win.local(tmp_path) == source.identity(tmp_path, True)
    cmd = [sys.executable, '-I', '-B', '-S', '-c',
           f'import sys;sys.path.insert(0,{str(ROOT/"scripts")!r});'
           'import _storage_windows as w;sys.path.pop(0);print(w.interpreter()[0])']
    assert Path(subprocess.check_output(cmd, text=True).strip()) == PortableHost.site


@native
def test_native_owned_descendant_and_cleanup(tmp_path):
    win = windows_helper()
    job = win.Job()
    child = 'import time;time.sleep(12)'
    code = ('import subprocess,sys;subprocess.Popen([sys.executable,"-I","-S","-c",'
            f'{child!r}]);print(sys.executable,flush=True)')
    try:
        with open(os.devnull, 'rb') as stdin, (tmp_path/'out').open('xb') as out:
            with (tmp_path/'err').open('xb') as err:
                job.start([sys.executable, '-I', '-S', '-c', code],
                          source.environment(tmp_path, win.folder(36)), tmp_path, (stdin, out, err), lambda: None)
                end = time.monotonic()+5
                while job.poll() is None and time.monotonic() < end:
                    time.sleep(.02)
                assert job.poll() == 0 and not job.empty()
                job.terminate()
                while not job.empty() and time.monotonic() < end:
                    time.sleep(.02)
                assert job.empty()
        assert Path((tmp_path/'out').read_text().strip()) == Path(sys.executable)
    finally:
        job.close()


@native
def test_native_no_replace(tmp_path):
    record = evidence.Record('a'*16, None)
    record.fail('admission', source.Stop('IMPORT', 2))
    destination = tmp_path/('Chronicle-Storage-'+'a'*16+'.zip')

    def collision():
        if (tmp_path/'archive.part').exists() and not destination.exists():
            destination.write_bytes(b'sentinel')

    with pytest.raises(FileExistsError):
        evidence.deliver(tmp_path, record, collision)
    assert destination.read_bytes() == b'sentinel'


@posix_job
def test_failed_final_readback_after_real_pass(tmp_path, monkeypatch):
    root, revision = fixture_repo(tmp_path, monkeypatch)
    c = make(tmp_path, root, revision)
    verify = evidence.verify

    def broken(path, record):
        if path.suffix == '.zip':
            raise OSError('readback failed')
        return verify(path, record)

    monkeypatch.setattr(evidence, 'verify', broken)
    assert c.execute() == (3, 'ARCHIVE', None)
    assert c.record.rechecked and c.record.report
    assert all(t.verified and t.exit == 0 for t in c.record.traces)
    assert c.record.first == ('archive', 'ARCHIVE')


@pytest.mark.parametrize('obstacle', ['b1', 'l/g1.events'])
@posix_job
def test_collision_at_actual_launch(tmp_path, monkeypatch, obstacle):
    root, revision = fixture_repo(tmp_path, monkeypatch)
    c = make(tmp_path, root, revision)
    original = c.change
    path = c.run/obstacle

    def intervene(phase, step):
        original(phase, step)
        if phase == 'g1':
            if obstacle == 'b1':
                path.mkdir()
            else:
                path.write_bytes(b'previous run')

    monkeypatch.setattr(c, 'change', intervene)
    code, reason, delivery = c.execute()
    assert (code, reason) == (3, 'COLLISION')
    assert path.is_dir() or path.read_bytes() == b'previous run'
    assert not (c.logs/'g1.out').exists()
    _, rows = independent(*delivery)
    assert all(row['status'] == 'NOT RUN' for row in rows)


@posix_job
def test_source_drift_after_early_failure(tmp_path, monkeypatch):
    root, revision = fixture_repo(tmp_path, monkeypatch, 'assert False')
    c = make(tmp_path, root, revision)
    original = c.repo.recheck

    def drift():
        (c.repo.snapshot/'pyproject.toml').write_bytes(b'changed')
        original()

    monkeypatch.setattr(c.repo, 'recheck', drift)
    code, reason, delivery = c.execute()
    assert (code, reason) == (3, 'ASSERTION')
    summary, rows = independent(*delivery)
    assert not summary['rechecked'] and summary['evidence_issue'] == 'DRIFT'
    assert rows[0]['status'] == 'FAIL' and rows[0]['agreement']
    assert summary['first'] == ['g1', 'ASSERTION']
    assert not (c.logs/'g2.out').exists()


@posix_job
def test_live_group_timeout_delivery(tmp_path, monkeypatch, capsys):
    root, revision = fixture_repo(tmp_path, monkeypatch)

    class Stall(PortableJob):
        def start(self, argv, env, cwd, streams, before_resume):
            if 'g1' in argv:
                argv = [sys.executable, '-I', '-S', '-c', 'import time;time.sleep(4)']
            super().start(argv, env, cwd, streams, before_resume)

    c = make(tmp_path, root, revision, job=Stall)
    monkeypatch.setitem(evidence.BUDGETS, 'group', .45)
    (code, reason, delivery), private = public_result(c, capsys)
    assert (code, reason) == (4, 'TIMEOUT')
    assert private['stop'] == reason and private['cleanup']
    shutil.copyfile(delivery[0], tmp_path/'PORTABLE-timeout.zip')
    summary, rows = independent(*delivery)
    assert summary['cleanup'] and summary['rechecked'] and summary['outcome'] == 'TIMEOUT'
    assert summary['groups'][0]['native'] == -signal.SIGKILL
    assert all(row['status'] == 'NOT RUN' for row in rows)
    assert not (c.logs/'g2.out').exists()


@posix_job
def test_unconfirmed_job_never_delivers(tmp_path):
    class Unconfirmed(PortableJob):
        def close(self):
            raise source.Stop('CONTAINMENT')

    c = make(tmp_path, job=Unconfirmed)
    assert c.execute() == (3, 'CLEANUP', None)
    assert not c.record.cleanup and not list(c.run.glob('*.zip'))


def public_result(c, capsys):
    result = runner.bounded(c.watch, lambda: runner.run_controller(c))
    capsys.readouterr()
    code, reason, delivery = result
    assert runner.terminal(c.watch, c.run, result) == code
    message, = capsys.readouterr().out.splitlines()
    private = json.loads((c.logs/'outcome.json').read_bytes())
    assert c.watch.settle() == c.watch.publish() == c.watch.completion == result
    assert private['cleanup'] == c.watch.decision.cleanup
    assert ('cleanup confirmed' if private['cleanup'] else 'cleanup unconfirmed') in message
    assert (private['exit'], private['reason']) == (code, reason)
    assert message.startswith(evidence.CODES[code]+' ') and reason in message
    assert f"{private['completed']}/17" in message and c.host.closes == 1
    if delivery:
        path, digest = delivery
        assert private['delivery'] == str(path) and private['sha256'] == digest
        assert str(path) in message and digest in message
    else:
        assert private['delivery'] is private['sha256'] is None
        assert 'no ZIP' in message and '.zip' not in message
    return result, private


def assertion_check(c, group, data):
    t = evidence.Trace(group)
    t.native = c.record.traces[group-1].native
    path = c.logs/f'g{group}.xml'
    with pytest.raises(source.Stop) as stopped:
        t.check(path.with_suffix('.events').read_bytes(), path.read_bytes(), data,
                path.with_suffix('.err').read_bytes(), path)
    return stopped.value.code, stopped.value.reason, t.verified


@posix_job
@pytest.mark.parametrize('defect,group,index', [
    ('foreign', 1, 3), ('reviewed', 2, 3), ('weekly', 2, 5),
])
def test_real_assertion_positions(tmp_path, monkeypatch, capsys, defect, group, index):
    root, rev = fixture_repo(tmp_path, monkeypatch, defect)
    c = make(tmp_path, root, rev)
    (code, reason, delivery), private = public_result(c, capsys)
    assert (code, reason) == (1, 'ASSERTION')
    summary, rows = independent(*delivery)
    assert summary['groups'][group-1]['verified']
    assert summary['evidence_issue'] is None and summary['chicago'] is None
    position = index + (11 if group == 2 else 0)
    assert private['completed'] == position+1
    assert all(r['status'] == 'PASS' for r in rows[:position])
    assert rows[position]['call'] == 'assertion' and rows[position]['agreement']
    assert all(r['status'] == 'NOT RUN' for r in rows[position+1:])
    path = c.logs/f'g{group}.xml'
    raw = path.with_suffix('.out').read_bytes()
    lines = raw.splitlines()
    node = cases.nodes(group)[index].encode()
    assert lines[-3].startswith(b'FAILED '+node)
    good = (1, 'ASSERTION', True)
    bad = (3, 'CONSOLE', False)

    def replay(parts, ending=b'\n'):
        return assertion_check(c, group, ending.join(parts)+ending)

    lines[-3] = b'FAILED '+node
    assert replay(lines) == good
    lines[-3] += b' - '+CANARY.encode()
    assert replay(lines, b'\r\n') == good
    percent = 100*(index+1)//len(cases.CASES[group-1])
    lines[0] = b'.'*index+b'F  [ %d%%]' % percent
    assert replay(lines) == good
    notice = b'--- generated xml file: '+str(path).encode()+b' ---'
    assert replay(lines[:-4]+[notice]+lines[-4:]) == good
    for identity in (node[:-1], node+b'X', node.upper(), node+b' extra',
                     cases.nodes(group)[index-1].encode(), node+b' - '):
        assert replay(lines[:-3]+[b'FAILED '+identity]+lines[-2:]) == bad
    for i in (1, -4, -3, -2):
        assert replay(lines[:i]+lines[i+1:]) == bad
        assert replay(lines[:i]+[lines[i]]+lines[i:]) == bad
    for altered in (
        [b'F']+lines[1:], lines[:-1]+[b'1 failed in 0.03s'],
        lines[:-4]+[notice, notice]+lines[-4:], lines[:2]+[notice]+lines[2:],
        lines[:-4]+[notice.replace(b'.xml', b'2.xml')]+lines[-4:],
        lines[:-2]+[notice]+lines[-2:], lines+[b'noise'],
        lines[:-4]+[b'E stopping after 1 failures', b'E FAILURES']+lines[-1:],
        lines[:-4]+[lines[-2], lines[-3], lines[-4], lines[-1]],
    ):
        assert replay(altered) == bad


@posix_job
@pytest.mark.parametrize('mutation', ['different', 'absent', 'percent', 'unexplained'])
def test_contradictory_assertion(tmp_path, monkeypatch, capsys, mutation):
    root, rev = fixture_repo(tmp_path, monkeypatch, f'assert False, "{CANARY}"')
    c = make(tmp_path, root, rev)
    real = c.python

    def change_summary(mode, trace=None):
        native, raw, err = real(mode, trace)
        if mode != 'g1':
            return native, raw, err
        assert native == 1 and err == b''
        lines = raw.splitlines(keepends=True)
        first, second = cases.nodes(1)[:2]
        if mutation == 'different':
            lines[-3] = lines[-3].replace(first.encode(), second.encode())
        elif mutation == 'absent':
            lines.pop(-3)
        elif mutation == 'percent':
            lines[0] = b'F    [ 99%]\n'
        else:
            lines.insert(-1, b'unexplained '+CANARY.encode()+b'\n')
        altered = b''.join(lines)
        assert raw != altered
        return native, altered, err

    monkeypatch.setattr(c, 'python', change_summary)
    (code, reason, delivery), private = public_result(c, capsys)
    assert (code, reason) == (3, 'ASSERTION')
    summary, rows = independent(*delivery)
    assert summary['first'] == private['first'] == ['g1', 'ASSERTION']
    assert summary['evidence_issue'] == private['issue'] == 'CONSOLE'
    assert summary['outcome'] == 'INCOMPLETE'
    assert summary['groups'][0] == dict(verified=False, native=1, pytest=1, completed=1, expected=11)
    assert rows[0]['call'] == 'assertion' and rows[0]['agreement']
    assert all(row['status'] == 'NOT RUN' for row in rows[1:])
    assert not (c.logs/'g2.out').exists()
    assert assertion_check(c, 1, (c.logs/'g1.out').read_bytes()) == (1, 'ASSERTION', True)
    if mutation == 'different':
        shutil.copyfile(delivery[0], tmp_path/'PORTABLE-contradiction.zip')


@posix_job
def test_close_after_verified_pass(tmp_path, monkeypatch, capsys):
    root, rev = fixture_repo(tmp_path, monkeypatch)
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    c = make(tmp_path, root, rev, watch=w)
    expired = threading.Event()
    candidate = []
    check = w.check

    def observe():
        try:
            check()
        finally:
            if w.cancel == 'TIMEOUT':
                expired.set()

    def hold_close():
        z, = c.run.glob('*.zip')
        digest = evidence.verify(z, c.record)
        candidate.append((z, digest))
        assert c.record.code == 0 and w.completed == 17
        now[0] = w.left()
        assert expired.wait(3)
        c.host.closes += 1

    monkeypatch.setattr(w, 'check', observe)
    monkeypatch.setattr(c.host, 'close', hold_close)
    result, private = public_result(c, capsys)
    assert result == (3, 'TIMEOUT', None)
    assert private['stop'] == 'TIMEOUT' and private['cleanup'] and private['completed'] == 17
    z, digest = candidate[0]
    assert list(c.run.glob('*.zip')) == [z] and hashlib.sha256(z.read_bytes()).hexdigest() == digest
    (tmp_path/'withheld.json').write_bytes(evidence.encode(
        dict(scope='PORTABLE', outcome=private, unchanged=True, private_candidate_digest=digest)))


@pytest.mark.parametrize('delta', [-.001, 0, .001])
@pytest.mark.parametrize('overall', [False, True])
def test_settlement_clock_boundary(delta, overall):
    # Exercise worker completion with no intervening poll. Unit sentinels only.
    now = [0.]
    w = runner.Watch(0, lambda: now[0])
    w.finalize()
    if overall:
        w.end = w.overall+1
    deadline = w.left()
    candidate = (0, 'OK', ('unit', 'unit'))
    w.propose(evidence.Record('a'*16, None), candidate)
    now[0] = deadline+delta
    expected = candidate if delta < 0 else (3, 'TIMEOUT', None)
    assert w.settle(candidate) is w.completion is None
    assert w.publish() == expected
    now[0] = deadline+100
    w.cancel = 'CANCELLED'
    assert w.settle() == w.settle((3, 'CLEANUP', None)) == expected
    assert w.cancel == ('TIMEOUT' if delta >= 0 else None)


@pytest.mark.parametrize('cause', ['TIMEOUT', 'CANCELLED'])
def test_pending_stop_survives_finalization(cause):
    now = [0.]
    w = runner.Watch(0, lambda: now[0])
    if cause == 'CANCELLED':
        w.cancel = cause
    else:
        now[0] = w.left()
    w.finalize()
    assert w.cancel == cause
    w.check()  # Bounded diagnostic time, not permission to return success.
    assert w.settle((0, 'OK', ('unit', 'unit'))) is None
    assert w.publish() == (3, cause, None)


@pytest.mark.parametrize('mode', ['cancel', 'error', 'cancel-error', 'stuck'])
def test_host_boundary(tmp_path, capsys, monkeypatch, mode):
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    c = make(tmp_path, watch=w)
    released, resume = threading.Event(), threading.Event()

    def close():
        c.host.closes += 1
        if mode != 'error':
            w.cancel = 'CANCELLED'
        if mode == 'stuck':
            now[0] += evidence.BUDGETS['cleanup']
            assert resume.wait(3)
        released.set()
        if 'error' in mode:
            raise OSError(CANARY)

    def provisional():
        c.prepare()
        w.finalize()
        return 0, 'OK', ('unit', 'unit')

    monkeypatch.setattr(c, '_execute', provisional)
    monkeypatch.setattr(c.host, 'close', close)
    try:
        result, private = public_result(c, capsys)
        reason = 'CLEANUP' if mode == 'error' else 'CANCELLED'
        assert result == (3, reason, None)
        assert private['cleanup'] == (mode == 'cancel')
        if mode != 'cancel':
            assert private['issue'] == 'CLEANUP'
        if mode == 'stuck':
            assert not released.is_set()
    finally:
        resume.set()
    assert released.wait(2)
    assert w.settle((0, 'OK', ('unit', 'unit'))) == result
    assert json.loads((c.logs/'outcome.json').read_bytes()) == private


@posix_job
def test_close_error_retains_prior_assertion(tmp_path, monkeypatch, capsys):
    root, rev = fixture_repo(tmp_path, monkeypatch, 'assert False')
    c = make(tmp_path, root, rev)

    def close():
        c.host.closes += 1
        raise OSError(CANARY)

    monkeypatch.setattr(c.host, 'close', close)
    result, private = public_result(c, capsys)
    assert result == (3, 'ASSERTION', None)
    assert private['first'] == ['g1', 'ASSERTION'] and private['issue'] == 'CLEANUP'


def test_outcome_handle_refusal(tmp_path):
    assert_reservation_refused(tmp_path, 'outcome.json')
    other = tmp_path/'logs'
    other.mkdir()
    assert_reservation_refused(other, 'outcome.pending')


def assert_reservation_refused(tmp_path, name):
    sentinel = tmp_path/name
    sentinel.write_bytes(b'prior')
    w = runner.Watch(time.monotonic())
    w.managed = True
    with pytest.raises(source.Stop, match='COLLISION'):
        w.reserve(tmp_path/'outcome.json')
    assert w.required and w.outcome is None
    with pytest.raises(source.Stop, match='OUTCOME'):
        w.reserve(tmp_path/'other')
    assert list(tmp_path.iterdir()) == [sentinel] and sentinel.read_bytes() == b'prior'
    w.settle((3, 'OUTCOME', None))
    assert w.publish() == (3, 'OUTCOME', None)


@posix_job
@pytest.mark.parametrize('name', ['outcome.json', 'outcome.pending'])
def test_dangling_collision(tmp_path, name):
    (tmp_path/name).symlink_to('missing')
    w = runner.Watch(time.monotonic())
    w.managed = True
    with pytest.raises(source.Stop, match='COLLISION'):
        w.reserve(tmp_path/'outcome.json')
    assert (tmp_path/name).is_symlink() and not (tmp_path/'missing').exists()


def test_reservation_denied_before_tests(tmp_path, monkeypatch, capsys):
    c = make(tmp_path)
    original = Path.open
    attempts = []

    def denied(path, *args, **kwargs):
        if path.name == 'outcome.pending':
            attempts.append(args[0])
            raise PermissionError(CANARY)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', denied)
    result = runner.bounded(c.watch, lambda: runner.run_controller(c))
    assert result == c.watch.publish() == c.watch.completion == (3, 'OUTCOME', None)
    assert attempts == ['xb'] and c.host.closes == 1 and not list(c.logs.iterdir())
    assert runner.terminal(c.watch, c.run, result) == 3
    assert 'no ZIP (OUTCOME)' in capsys.readouterr().out


def test_managed_success_needs_reservation(tmp_path):
    w = runner.Watch(time.monotonic())
    result = (0, 'OK', ('unit', 'unit'))
    w.propose(evidence.Record('a'*16, None), result)
    assert runner.bounded(w, lambda: result) == (3, 'OUTCOME', None)
    c = make(tmp_path)
    assert runner.bounded(c.watch, lambda: (2, 'HOST', None)) == (2, 'HOST', None)
    assert not c.run.exists()


@pytest.mark.parametrize('cause', ['CANCELLED', 'TIMEOUT', 'ASSERTION'])
def test_first_at_classification_boundary(tmp_path, cause):
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    c = make(tmp_path, watch=w)
    w.transition('g1', 'test', c.record)
    if cause == 'CANCELLED':
        w.cancel = cause
        w.finalize()
        w.transition('recheck', 'later', c.record)
    else:
        now[0] = w.left() - (.001 if cause == 'ASSERTION' else 0)
    c.record_failure(source.Stop('ASSERTION', 1))
    assert c.record.first == w.first == ('g1', cause)
    w.cancel = 'CANCELLED'
    c.record_failure(source.Stop('IO'))
    w.propose(c.record, (3, cause, None))
    assert w.first == c.record.first == ('g1', cause)
    assert w.cancel == ('TIMEOUT' if cause == 'TIMEOUT' else 'CANCELLED')


def test_supervision_failure_before_termination(tmp_path):
    c = make(tmp_path)
    seen = []

    class BrokenJob:
        def start(self, *args):
            raise source.Stop('STARTUP')

        def empty(self):
            return False

        def terminate(self):
            seen.append((c.record.first, c.watch.first))
            raise OSError(CANARY)

        def close(self):
            pass

    c.job = BrokenJob
    with pytest.raises(source.Stop, match='CLEANUP'):
        c.supervise([], c.run, (), (), None)
    assert seen == [(('admission', 'STARTUP'),)*2]
    assert not c.record.cleanup


@posix_job
@pytest.mark.parametrize('mode', ['revision', 'missing', 'extra'])
def test_exact_repair_lineage(tmp_path, monkeypatch, mode):
    root, rev = fixture_repo(tmp_path, monkeypatch)
    assert source.DELTA == {
        'scripts/qualify_windows_storage.py', 'scripts/_storage_source.py',
        'tests/test_windows_storage_runner.py',
        'CHANGELOG.md', 'RUNNING.md', 'docs/TESTING_STRATEGY.md'}
    if mode == 'revision':
        rev = '0'*40
    else:
        name = 'CHANGELOG.md' if mode == 'missing' else 'README.md'
        (root/name).write_text('# synthetic parent\n' if mode == 'missing' else 'extra\n')
        git(root, 'add', name)
        tree = git(root, 'write-tree')
        rev = git(root, '-c', 'user.name=control', '-c', 'user.email=a@example.invalid',
                  'commit-tree', tree, '-p', source.BASE, '-m', mode)
        # Disposable fixture only. Keep the ordinary branch tip in its source checkout intact.
        git(root, 'update-ref', 'HEAD', rev)
    c = make(tmp_path, root, rev)
    c.prepare()
    with pytest.raises(source.Stop, match='REVISION' if mode == 'revision' else 'DELTA'):
        c.repo.inspect()


@posix_job
def test_delivery_failure_retains_assertion(tmp_path, monkeypatch, capsys):
    root, rev = fixture_repo(tmp_path, monkeypatch, 'assert False')
    c = make(tmp_path, root, rev)

    def unavailable(*args):
        raise OSError(CANARY)

    monkeypatch.setattr(evidence, 'deliver', unavailable)
    result, private = public_result(c, capsys)
    assert result == (3, 'ASSERTION', None)
    assert private['first'] == ['g1', 'ASSERTION'] and private['issue'] == 'ARCHIVE'
    assert private['completed'] == 1 and not (c.logs/'g2.out').exists()


def successful_proposal(target):
    w = runner.Watch(time.monotonic())
    w.managed = True
    w.reserve(target)
    candidate = (0, 'OK', ('unit', 'unit'))
    w.propose(evidence.Record('a'*16, None), candidate)
    w.settle(candidate)
    assert w.frozen and w.completion is None
    return w


def test_outcome_sync_failure_withholds_success(tmp_path, monkeypatch):
    target = tmp_path/'outcome.json'
    w = successful_proposal(target)
    calls = []

    def fail_sync(fd):
        calls.append('sync')
        raise OSError(CANARY)

    def unavailable(*args, **kwargs):
        calls.append('unexpected')
        raise OSError(CANARY)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'fsync', fail_sync)
        for name in ('unlink', 'remove', 'truncate', 'ftruncate'):
            patch.setattr(os, name, unavailable, raising=False)
        patch.setattr(Path, 'open', unavailable)
        assert w.publish() == w.publish() == w.settle() == (3, 'OUTCOME', None)
    assert calls == ['sync'] and w.outcome.stream.closed
    assert not target.exists() and json.loads(w.outcome.pending.read_bytes())['exit'] == 0


@posix_job
@pytest.mark.parametrize('fault', ['final', 'pending', 'parent', 'link', 'redirect',
                                   'encode', 'short', 'promotion', 'closed'])
def test_failed_stage_never_commits(tmp_path, monkeypatch, fault):
    directory = tmp_path/'l'
    directory.mkdir()
    target = directory/'outcome.json'
    w = successful_proposal(target)
    stage, stream = w.outcome.pending, w.outcome.stream
    sentinel = None
    calls = []

    def refuse(*args, **kwargs):
        calls.append(fault)
        raise OSError(CANARY)

    def short(data):
        calls.append(fault)
        return os.write(stream.fileno(), data[:5])

    if fault == 'closed':
        stream.close()
    elif fault == 'encode':
        monkeypatch.setattr(evidence, 'encode', refuse)
    elif fault == 'short':
        monkeypatch.setattr(stream, 'write', short)
    elif fault == 'promotion':
        monkeypatch.setattr(os, 'link', refuse)
    elif fault == 'final':
        sentinel = target
    elif fault == 'pending':
        stage.rename(tmp_path/'old')
        sentinel = stage
    elif fault == 'parent':
        directory.rename(tmp_path/'old')
        directory.mkdir()
        os.link(tmp_path/'old'/stage.name, stage)
        (tmp_path/'old'/stage.name).unlink()  # Same single-link file, different parent.
    elif fault == 'link':
        os.link(stage, tmp_path/'other')
    elif fault == 'redirect':
        stage.rename(tmp_path/'old')
        sentinel = tmp_path/'foreign'
        stage.symlink_to(sentinel)
    if sentinel:
        sentinel.write_bytes(b'foreign')
    assert w.publish() == w.completion == w.settle() == w.publish() == (3, 'OUTCOME', None)
    assert stream.closed and w.issue == 'OUTCOME'
    assert calls == ([fault] if fault in ('encode', 'short', 'promotion') else [])
    assert target.exists() == (fault == 'final')
    if sentinel:
        assert sentinel.read_bytes() == b'foreign'
    if fault == 'short':
        assert stage.stat().st_size == 5
    if fault == 'promotion':
        assert json.loads(stage.read_bytes())['exit'] == 0
    assert set(directory.iterdir()) == ({stage, target} if fault == 'final' else {stage})


@pytest.mark.parametrize('expired', [True, False])
def test_recording_fault_preserves_first_and_cleanup(tmp_path, capsys, expired):
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    c = make(tmp_path, watch=w)
    w.managed = True
    w.reserve(tmp_path/'outcome.json')
    w.transition('g1', 'test', c.record)
    c.record_failure(source.Stop('ASSERTION', 1))
    w.tick('finished', finished=True)
    if expired:
        w.cancel = 'CANCELLED'
        now[0] = evidence.BUDGETS['cleanup']
        w.settle()
    else:
        result = (1, 'ASSERTION', ('unit', 'unit'))
        w.propose(c.record, result)
        w.settle(result)
    w.outcome.stream.close()
    assert w.publish() == w.completion == (3, 'ASSERTION', None)
    assert w.issue == 'OUTCOME' and w.first == ('g1', 'ASSERTION')
    assert w.decision.cleanup == (not expired) and not w.outcome.target.exists()
    assert runner.terminal(w, c.run, w.completion) == 3
    message, = capsys.readouterr().out.splitlines()
    assert 'first g1 ASSERTION' in message and 'issue OUTCOME' in message
    assert ('stop CANCELLED' in message) == ('cleanup unconfirmed' in message) == expired
    assert 'no ZIP' in message and 'unit' not in message


def observe_recording(tmp_path, monkeypatch, mode):
    """Real selection with a controlled reporting or recheck boundary."""
    held = mode in ('recheck', 'cancel')
    root, rev = fixture_repo(tmp_path, monkeypatch, 'assert False' if held else '')
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    c = make(tmp_path, root, rev, watch=w)
    target, pending = c.logs/'outcome.json', c.logs/'outcome.pending'
    resume, returned = threading.Event(), threading.Event()
    obs = dict(scope='PORTABLE', injected=mode)
    first = ('g1', 'ASSERTION')
    stop = 'CANCELLED' if mode == 'cancel' else 'TIMEOUT'
    settle = w.settle

    def settled(result=None):
        answer = settle(result)
        if result is not None:
            returned.set()
        return answer

    monkeypatch.setattr(w, 'settle', settled)
    if held:
        boundaries = c.boundaries

        def before_diagnostic():
            if c.record.first and w.phase == 'g1':
                obs['before_diagnostic'] = w.first
            boundaries()

        def recheck():
            assert w.first == c.record.first == first and c.record.traces[0].verified
            obs.update(established_first=w.first, verified_g1=True)
            if mode == 'cancel':
                assert now[0] < w.left()
                w.cancel = stop
                now[0] += evidence.BUDGETS['cleanup']
            else:
                now[0] = w.left()+evidence.BUDGETS['cleanup']
            obs['resumed'] = resume.wait(10)

        monkeypatch.setattr(c, 'boundaries', before_diagnostic)
        monkeypatch.setattr(c.repo, 'recheck', recheck)
    else:
        reserved_stream_control(c, monkeypatch, mode, obs)

    def read_final():
        return target.read_bytes() if target.exists() else None

    try:
        result = runner.bounded(w, lambda: runner.run_controller(c))
        raw = read_final()
        obs['host_released_at_return'] = c.host.closes == 1
        assert c.host.closes == int(not held)
        assert w.completion == w.publish() == w.settle() == result
        output = io.StringIO()
        with redirect_stdout(output):
            code = runner.terminal(w, c.run, result)
        message, = output.getvalue().splitlines()
        assert code == result[0] and message.startswith(evidence.CODES[code]+' ')
        assert w.decision.cleanup == (not held)
        if held:
            assert 'resumed' not in obs and obs['before_diagnostic'] == first
            assert result == (3, 'ASSERTION', None)
            assert w.first == first and w.cancel == stop and w.issue == 'CLEANUP'
            assert w.completed == 1 and not (c.logs/'g2.out').exists()
            assert message == (f'INCOMPLETE first g1 ASSERTION | stop {stop} | issue CLEANUP | '
                               f'1/17 | cleanup unconfirmed | private {c.run} | no ZIP (ASSERTION)')
        else:
            assert w.completed == 17 and w.first is w.cancel is None
            assert [t.completed for t in c.record.traces] == [11, 6]
            assert all(t.verified for t in c.record.traces)
            assert hashlib.sha256(c.record.report).hexdigest() == source.DIGEST
            assert obs['stream'] == ['write', 'sync', 'close']
            assert obs['promotions'] == int(mode == 'success')
            assert '17/17 | cleanup confirmed' in message
            candidate, = c.run.glob('*.zip')
            digest = evidence.verify(candidate, c.record)
            assert digest == obs['candidate_digest']
            obs['candidate_unchanged'] = True
            if mode == 'close':
                assert obs['injected_after_write_and_sync'] and raw is None
                assert json.loads(pending.read_bytes())['exit'] == 0
                assert result == (3, 'OUTCOME', None) and w.issue == 'OUTCOME'
                assert message == (f'INCOMPLETE OUTCOME | 17/17 | cleanup confirmed | '
                                   f'private {c.run} | no ZIP (OUTCOME)')
            else:
                assert obs['barrier'] and pending.samefile(target)
                assert result == (0, 'OK', (candidate, digest))
                assert str(candidate) in message and digest in message
                message = message.replace(str(candidate), '<delivery>')
        if not result[2]:
            assert 'no ZIP' in message and '.zip' not in message and 'SHA-256' not in message
        private = json.loads(raw) if raw else None
        if mode != 'close':
            assert private == dict(exit=code, reason=result[1], completed=w.completed,
                                   first=list(first) if held else None, stop=stop if held else None,
                                   cleanup=not held, issue='CLEANUP' if held else None,
                                   delivery=None if held else str(candidate),
                                   sha256=None if held else digest)
            private['names_delivery'] = bool(private.pop('delivery'))
            private['has_digest'] = bool(private.pop('sha256'))
        obs.update(private=private, terminal=message.replace(str(c.run), '<private>'),
                   public=[code, result[1], bool(result[2])])
    finally:
        resume.set()
        assert returned.wait(5)
    assert c.host.closes == 1 and read_final() == raw
    assert w.publish() == w.settle() == w.completion == result
    if held:
        assert obs['resumed'] and c.record.first == w.first == first and w.completed == 1
        assert not (c.logs/'g2.out').exists() and not list(c.run.glob('*.zip'))
    else:
        assert hashlib.sha256(candidate.read_bytes()).hexdigest() == digest
        assert obs['promotions'] == int(mode == 'success')
    obs.update(host_closes=c.host.closes, outcome_stable_after_release=True,
               internal_settlement=[*w.completion[:2], bool(w.completion[2])])
    return code, obs


def reserved_stream_control(c, monkeypatch, mode, obs):
    w = c.watch
    reserve, sync, link = w.reserve, os.fsync, os.link
    obs.update(stream=[], promotions=0)

    def wrap(target, bound=None):
        reserve(target, bound)
        real = w.outcome.stream
        fd = real.fileno()
        assert not os.get_inheritable(fd)

        def provisional():
            assert w.frozen and w.completion is None and not target.exists()
            assert c.host.closes == 1 and w.completed == 17

        class Stage:
            def __enter__(self):
                provisional()
                assert os.fstat(fd).st_size == 0
                obs['candidate_digest'] = w.decision.result[2][1]
                return real

            def __exit__(self, error, *_):
                provisional()
                real.close()
                provisional()
                assert error is None and real.closed and obs['stream'] == ['write', 'sync']
                obs['stream'].append('close')
                if mode == 'close':
                    obs['injected_after_write_and_sync'] = True
                    raise OSError(CANARY)

        def synchronize(file):
            if file != fd:
                return sync(file)
            provisional()
            assert os.fstat(file).st_size > 0
            obs['stream'].append('write')
            sync(file)
            provisional()
            obs['stream'].append('sync')

        def promote(stage, final, *, follow_symlinks=True):
            if stage != w.outcome.pending:
                return link(stage, final, follow_symlinks=follow_symlinks)
            assert stage == w.outcome.pending and final == target and not follow_symlinks
            provisional()
            assert obs['stream'][-1] == 'close' and real.closed
            obs['promotions'] += 1
            decision = w.decision

            def late_worker():
                w.cancel = 'CANCELLED'
                w.finalize()
                w.propose(evidence.Record('d'*16, None), (3, 'CLEANUP', None))
                with pytest.raises(source.Stop):
                    reserve(target)
                with pytest.raises(source.Stop):
                    w.tick('late', finished=True)
                assert w.settle((3, 'CLEANUP', None)) is w.publish() is None
                obs['barrier'] = True

            other = threading.Thread(target=late_worker)
            other.start()
            other.join(3)
            assert not other.is_alive() and obs['barrier']
            assert w.decision is decision and w.cancel is w.issue is None
            provisional()
            link(stage, final, follow_symlinks=False)

        w.outcome.stream = Stage()
        monkeypatch.setattr(os, 'fsync', synchronize)
        monkeypatch.setattr(os, 'link', promote)

    monkeypatch.setattr(w, 'reserve', wrap)


@posix_job
@pytest.mark.parametrize('mode', ['close', 'recheck', 'cancel', 'success'])
def test_recording_boundary(tmp_path, monkeypatch, mode):
    observe_recording(tmp_path, monkeypatch, mode)


def interrupt_controller(tmp_path, patch, mode, send):
    """Run full selection, a verified assertion, or a supervised cancellation."""
    root, rev = fixture_repo(tmp_path, patch, 'assert False' if mode == 'assertion' else '')
    c = make(tmp_path, root, rev)
    w = c.watch
    w.output = lambda text: None
    if mode == 'active':
        live = threading.Event()
        check = w.check

        class Stall(PortableJob):
            def start(self, argv, *args):
                group = 'g1' in argv
                if group:
                    argv = [sys.executable, '-I', '-B', '-S', '-c', 'import time;time.sleep(15)']
                super().start(argv, *args)
                if group:
                    c.stalled = self.process
                    live.set()

        def cancel_active():
            if threading.current_thread() is threading.main_thread() and live.is_set():
                live.clear()
                assert not w.frozen and w.phase == 'g1' and c.stalled.poll() is None
                send('active')
            check()

        c.job = Stall
        patch.setattr(w, 'check', cancel_active)
    return c


def incomplete_decision(target):
    now = [0.]
    w = runner.Watch(0, lambda: now[0], lambda text: None)
    w.managed = True
    w.reserve(target)
    record = evidence.Record('a'*16, None)
    w.transition('g1', 'test', record)
    w.tick('finished', finished=True)
    record.fail('g1', source.Stop('ASSERTION', 1))
    w.propose(record, (1, 'ASSERTION', None))
    w.cancel = 'CANCELLED'
    now[0] = evidence.BUDGETS['cleanup']
    w.settle()
    assert w.decision.result == (3, 'ASSERTION', None) and not w.decision.cleanup
    return w


def signal_scenario(tmp_path, mode, patch):
    """Only called in a fresh test interpreter. Verify actual delivery via the wakeup pipe."""
    sig = signal.SIGINT
    install, current = signal.signal, signal.getsignal
    assert current(sig) is signal.default_int_handler
    received, changes, sent, links = [], [], [], []

    def custom(signum, frame):
        received.append(signum)

    if mode in ('before', 'custom_collision', 'assertion', 'restore'):
        install(sig, custom)
    elif mode in ('ignored', 'default'):
        install(sig, signal.SIG_IGN if mode == 'ignored' else signal.SIG_DFL)
    prior = current(sig)

    def send(point):
        sent.append(point)
        signal.raise_signal(sig)

    target = tmp_path/'outcome.json'
    c = None
    if mode in ('pass', 'stage', 'assertion', 'active'):
        c = interrupt_controller(tmp_path, patch, mode, send)
        w, target = c.watch, c.logs/'outcome.json'
    elif mode in ('incomplete', 'unrestorable'):
        w = incomplete_decision(target)
    else:
        w = successful_proposal(target)

    def track(number, handler):
        assert number == sig and threading.current_thread() is threading.main_thread()
        assert w.frozen and w.outcome.stream.closed
        if not changes:
            assert w.completion is None and not target.exists()
            changes.append('install')
            if mode == 'setup':
                raise ValueError('refused')
        else:
            assert handler is prior and w.completion is not None
            changes.append('restore')
            if mode == 'restore':
                raise OSError('restoration refused')
        return install(number, handler)

    def profile(frame, event, function):
        code = frame.f_code
        if code is runner.PrivateOutcome.stage.__code__:
            assert current(sig) is prior and not changes and not target.exists()
            if mode == 'stage' and event == 'c_return' and function is os.fsync:
                send('stage')
        if code is runner.PrivateOutcome.commit.__code__ and function is os.link:
            assert current(sig) is runner._late_interrupt and w.completion is None
            links.append(event)
            if event == 'c_call':
                if mode in ('collision', 'custom_collision'):
                    target.write_bytes(b'foreign')
                if mode in ('before', 'repeated', 'collision', 'custom_collision'):
                    send('before')
            elif event == 'c_return' and mode not in ('quiet', 'before'):
                assert target.samefile(w.outcome.pending)
                send('after')
        if event == 'call' and code is runner.Watch._complete.__code__ and links:
            assert current(sig) is runner._late_interrupt and w.completion is None
            if mode in ('repeated', 'collision', 'custom_collision'):
                send('completion')

    patch.setattr(signal, 'signal', track)
    if mode == 'unrestorable':
        patch.setattr(signal, 'getsignal', lambda number: None)
    rd, wr = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    original = signal.set_wakeup_fd(wr)
    assert original == -1 and sys.getprofile() is None
    output = io.StringIO()
    try:
        with redirect_stdout(output):
            sys.setprofile(profile)
            try:
                result = runner.bounded(w, lambda: runner.run_controller(c)) if c else w.publish()
            except runner.ReportingError as exc:
                assert mode == 'restore' and isinstance(exc.__cause__, OSError)
                result = w.completion
            else:
                assert mode != 'restore' and current(sig) is prior
                assert runner.terminal(w, c.run if c else target.parent, result) == result[0]
            assert result == w.completion == w.publish() == w.settle()
        assert not received
        assert changes == ([] if mode in ('stage', 'unrestorable') else
                           ['install'] if mode == 'setup' else ['install', 'restore'])
        if mode == 'restore':
            assert not output.getvalue()
        elif prior is custom:
            signal.raise_signal(sig)
            assert received == [sig]
        elif prior is signal.default_int_handler:
            with pytest.raises(KeyboardInterrupt):
                signal.raise_signal(sig)
    finally:
        sys.setprofile(None)
        signal.set_wakeup_fd(original)
        os.close(wr)
        delivered = os.read(rd, 4096).count(bytes([sig]))
        os.close(rd)
        install(sig, signal.default_int_handler)

    fresh = int(mode != 'restore' and prior in (custom, signal.default_int_handler))
    assert delivered == len(sent)+fresh
    collision = mode in ('collision', 'custom_collision')
    refused = mode in ('stage', 'setup', 'unrestorable')
    assert links == ([] if refused else ['c_call', 'c_exception' if collision else 'c_return'])
    expected = {'stage': ['stage'], 'active': ['active', 'after'], 'before': ['before'],
                'repeated': ['before', 'after', 'completion'], 'quiet': [], 'setup': [],
                'unrestorable': []}
    assert sent == (['before', 'completion'] if collision else expected.get(mode, ['after']))
    if collision or refused:
        assert w.issue == 'OUTCOME' and result == (3, w.first[1] if w.first else 'OUTCOME', None)
        if collision:
            assert target.read_bytes() == b'foreign'
        else:
            assert not target.exists()
    else:
        assert result == w.decision.result and w.issue == w.decision.issue
        code, reason, delivery = result
        assert json.loads(target.read_bytes()) == dict(
            exit=code, reason=reason, first=list(w.first) if w.first else None, stop=w.stop,
            issue=w.issue, completed=w.completed, cleanup=w.decision.cleanup,
            delivery=str(delivery[0]) if delivery else None, sha256=delivery[1] if delivery else None)
    if mode != 'restore':
        line, = output.getvalue().splitlines()
        assert line.startswith(evidence.CODES[result[0]]+' ')
        if not result[2]:
            assert 'no ZIP' in line and 'SHA-256' not in line and '.zip' not in line
    if mode in ('incomplete', 'unrestorable'):
        assert result == (3, 'ASSERTION', None)
        assert w.first == ('g1', 'ASSERTION') and w.stop == 'CANCELLED'
        assert w.completed == 1 and w.decision.issue == 'CLEANUP' and not w.decision.cleanup
        assert 'cleanup unconfirmed' in line and 'stop CANCELLED' in line
    elif c:
        digest = verify_signal_run(c, mode, result, line)
    elif not (collision or refused):
        assert result == (0, 'OK', ('unit', 'unit'))
    return dict(candidate_sha256=digest if c else None, unchanged=True if c else None,
                mode=mode, signals=sent, wakeups=delivered, fresh=fresh, changes=changes,
                promotion=links, restored=mode != 'restore', result=[*result[:2], bool(result[2])],
                first=w.first, stop=w.stop, issue=w.issue, completed=w.completed,
                cleanup=w.decision.cleanup, terminal=mode != 'restore')


def verify_signal_run(c, mode, result, line):
    w = c.watch
    assert c.host.closes == 1 and w.decision.cleanup and c.record.rechecked
    path, digest = w.decision.result[2]
    summary, rows = independent(path, digest)
    assert evidence.verify(path, c.record) == digest and list(c.run.glob('*.zip')) == [path]
    if mode == 'active':
        assert result == (4, 'CANCELLED', (path, digest)) and w.stop == 'CANCELLED'
        assert w.first == ('g1', 'CANCELLED') and w.completed == 0
        assert c.stalled.poll() == -signal.SIGKILL and summary['outcome'] == 'TIMEOUT'
    elif mode == 'assertion':
        assert result == (1, 'ASSERTION', (path, digest)) and w.stop is None
        assert w.first == ('g1', 'ASSERTION') and w.completed == 1
        assert summary['groups'][0]['verified'] and rows[0]['agreement']
    else:
        assert w.first is w.stop is None and w.completed == 17
        assert [g['completed'] for g in summary['groups']] == [11, 6]
        assert all(g['verified'] for g in summary['groups']) and summary['chicago'] == source.DIGEST
        if mode == 'pass':
            assert result == (0, 'OK', (path, digest))
            assert line == (f'PASS OK | 17/17 | cleanup confirmed | private {c.run} | '
                            f'review only {path} SHA-256 {digest}')
        else:
            assert json.loads(w.outcome.pending.read_bytes())['exit'] == 0
            assert digest not in line
    return digest


@posix_job
@pytest.mark.parametrize('mode', ['quiet', 'stage', 'before', 'pass', 'repeated', 'active',
                                  'assertion', 'incomplete', 'collision', 'custom_collision',
                                  'setup', 'unrestorable', 'restore', 'ignored', 'default'])
def test_publication_sigint(tmp_path, mode):
    # Never inject a signal into pytest. Each child owns its signal state and
    # starts a separate session. Even the intentionally stalled job is finite.
    program = """
import json, runpy, signal, sys
from pathlib import Path
import pytest
original = signal.signal
def unexpected(*args):
    raise AssertionError('signal installation at import')
signal.signal = unexpected
try:
    harness = runpy.run_path(sys.argv[1])
finally:
    signal.signal = original
with pytest.MonkeyPatch.context() as patch:
    facts = harness['signal_scenario'](Path(sys.argv[2]), sys.argv[3], patch)
print(json.dumps(facts, sort_keys=True))
"""
    proc = subprocess.run([sys.executable, '-I', '-B', '-c', program, str(Path(__file__).resolve()),
                           str(tmp_path), mode], cwd=ROOT, stdin=subprocess.DEVNULL,
                          capture_output=True, start_new_session=True, timeout=180)
    assert proc.returncode == 0 and not proc.stderr, proc.stderr.decode()
    assert json.loads(proc.stdout)['mode'] == mode
    (tmp_path/'signal.json').write_bytes(proc.stdout)


def test_guard_requires_reporting_main_thread(tmp_path, monkeypatch):
    attempts = []

    def unexpected(*args):
        attempts.append(args)
        raise AssertionError('no signal changes allowed')

    monkeypatch.setattr(signal, 'signal', unexpected)
    blocked = runner.Watch(time.monotonic())
    assert runner.bounded(blocked, lambda: (2, 'HOST', None)) == (2, 'HOST', None)
    unmanaged = runner.Watch(time.monotonic())
    unmanaged.settle((3, 'IO', None))
    assert unmanaged.publish() == (3, 'IO', None)
    target = tmp_path/'outcome.json'
    w = successful_proposal(target)
    worker = threading.Thread(target=w.publish)
    worker.start()
    worker.join(3)
    assert not worker.is_alive() and w.completion == w.publish() == (3, 'OUTCOME', None)
    assert not attempts and not target.exists()
