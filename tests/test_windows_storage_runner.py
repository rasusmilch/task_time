"""Development controls only. PORTABLE runs make no Windows qualification claim."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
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
    for name in ('src', 'tests', 'scripts'):
        shutil.copytree(ROOT/name, root/name, ignore=shutil.ignore_patterns(
            '__pycache__', '*.pyc', 'test_windows_storage_runner.py', '*storage*.py'
            if name == 'scripts' else 'no-match'))
    for name in ('pyproject.toml', '.gitignore'):
        shutil.copyfile(ROOT/name, root/name)
    if defect:
        path = root/'tests/test_store.py'
        if defect == 'extra':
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
def test_portable_selection(tmp_path, monkeypatch, defect, expected):
    if defect == 'stderr':
        # Bypass pytest's fd capture by writing through its session teardown below.
        defect = f'import atexit, sys; atexit.register(lambda:print("{CANARY}",file=sys.stderr))'
    root, revision = fixture_repo(tmp_path, monkeypatch, defect)
    c = make(tmp_path, root, revision)
    monkeypatch.setenv('PYTEST_ADDOPTS', '--collect-only')
    monkeypatch.setenv('PYTHONPATH', str(root/'.venv'))
    monkeypatch.setenv('CHRONICLE_CAPTURE', '1')
    code, reason, delivery = runner.bounded(c.watch, c.execute)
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
        with pytest.raises(source.Stop):
            evidence.deliver(c.run, c.record, c.guard)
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
        import threading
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


native = pytest.mark.skipif(sys.platform != 'win32', reason='requires native Windows 11 x64')


@native
def test_native_host_and_interpreter(tmp_path):
    import _storage_windows as win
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
    import _storage_windows as win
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
def test_live_group_timeout_delivery(tmp_path, monkeypatch):
    root, revision = fixture_repo(tmp_path, monkeypatch)

    class Stall(PortableJob):
        def start(self, argv, env, cwd, streams, before_resume):
            if 'g1' in argv:
                argv = [sys.executable, '-I', '-S', '-c', 'import time;time.sleep(4)']
            super().start(argv, env, cwd, streams, before_resume)

    c = make(tmp_path, root, revision, job=Stall)
    monkeypatch.setitem(evidence.BUDGETS, 'group', .45)
    code, reason, delivery = runner.bounded(c.watch, c.execute)
    assert (code, reason) == (4, 'TIMEOUT')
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
