"""Fresh source-launch processes use the actual current startup and worker."""
from contextlib import closing
import json
import os
import subprocess
import sys

import pytest

from _startup_child import Launch, REPO, ZONE
from chronicle import launcher_selection as ls, startup
from chronicle.app import ChronicleApp
from chronicle.sqlite_store import SQLiteStore
from chronicle.startup import StartupWindow
from chronicle.worker import DatabaseWorker
from test_ui import root, pump


def test_cancel_is_pure_and_failed_startup_cleans_same_root(root,tmp_path):
    places=ls.Locations(tmp_path/'never-created',tmp_path/'selection.json')
    flow=StartupWindow(root,app_factory=ChronicleApp,worker_factory=DatabaseWorker,locations=places)
    pump(root,lambda:flow.discover_id is None)
    assert flow.app is None and flow.worker is None and not list(tmp_path.iterdir())
    flow.cancel();assert not list(tmp_path.iterdir())


def test_damaged_current_data_refuses_before_application_construction(root,tmp_path):
    directory=tmp_path/'bad';s=SQLiteStore(directory,create=True,timezone='UTC');s.connection.execute('DROP TRIGGER active_only_open');s.close()
    calls=[]
    def forbidden(*a,**k):calls.append(True);raise AssertionError('App must not be constructed')
    flow=StartupWindow(root,app_factory=forbidden,worker_factory=DatabaseWorker,locations=ls.Locations(tmp_path/'unused',None))
    pump(root,lambda:flow.discover_id is None);flow.begin(directory,create=False,timezone=None)
    pump(root,lambda:flow.failure is not None and flow.worker is None)
    assert flow.app is None and not calls and root.winfo_exists() and not root.errors


def profile(tmp_path, mode, platform=sys.platform, *, fallback=False):
    case = Launch(tmp_path/'case', mode, platform, fallback=fallback)
    case.root.mkdir()
    for path in case.bases.values():
        path.mkdir()
    env = {k: str(p) for k, p in case.bases.items()}
    env.update(USERPROFILE=env['HOME'], TMPDIR=str(case.root), TEMP=str(case.root),
               TMP=str(case.root))
    for key in ('DISPLAY', 'XAUTHORITY', 'SYSTEMROOT', 'WINDIR'):
        if key in os.environ:
            env[key] = os.environ[key]
    case.preflight(env, platform)
    return case, env


@pytest.mark.parametrize('platform,support', [
    ('win32', 'local'), ('darwin', 'home/Library/Application Support'),
    ('linux', 'xdg'), ('linux', 'home/.local/share'),
], ids=['windows', 'macos', 'xdg', 'home-fallback'])
def test_launcher_storage_routes(tmp_path, platform, support):
    # Resolver inputs only. Host path semantics and OS identity are unchanged.
    case, env = profile(tmp_path, 'remembered', platform, fallback=support == 'home/.local/share')
    expected = case.root/support/'Chronicle'
    assert case.default == expected/'Data' != case.saved
    assert case.record == expected/'launcher-selection.json'
    assert 'CHRONICLE_CAPTURE' not in env and not any(k.startswith('PYTHON') for k in env)


@pytest.mark.parametrize('fault,boundary', [
    ('missing-local', 'LOCALAPPDATA'), ('missing-home', 'HOME'), ('missing-xdg', 'XDG_DATA_HOME'),
    ('outside', 'HOME'), ('relative', 'LOCALAPPDATA'), ('escape', 'XDG_DATA_HOME'),
    ('disagreement', 'resolved locations'), ('record', 'local_path'), ('self', 'local_path'),
    ('default', 'local_path'), ('admit', 'admission'), ('open', 'store open'),
    ('explicit-read', 'selection read'), ('create-write', 'remember route'),
])
def test_launcher_containment(tmp_path, monkeypatch, fault, boundary):
    mode = {'explicit-read': 'explicit', 'create-write': 'create'}.get(fault, 'remembered')
    case, env = profile(tmp_path, mode)
    sentinel = tmp_path/'forbidden'
    sentinel.mkdir()
    marker = sentinel/'untouched'
    marker.write_bytes(b'owned')
    if fault in ('record', 'default'):
        ls.remember(case.record, sentinel if fault == 'record' else case.default, None)
    elif fault == 'self':
        case.record.parent.mkdir(parents=True)
        case.record.write_text(json.dumps(dict(format_version=1, dataset_directory=str(case.record))))

    # Observe actual delegation below the guard, independently of the attempt log.
    delegated = []
    local_path = ls.local_path

    def trace(value):
        delegated.append(str(value))
        return local_path(value)

    monkeypatch.setattr(ls, 'local_path', trace)
    case.events.clear()
    with pytest.raises(AssertionError, match=boundary):
        if fault.startswith('missing-'):
            del env[boundary]
        elif fault in ('outside', 'relative', 'escape'):
            env[boundary] = {'outside': str(sentinel), 'relative': 'local',
                             'escape': str(case.root/'..'/'forbidden')}[fault]
        elif fault == 'disagreement':
            # Wrong expectation, genuine resolver. Both routes are test-owned.
            case.default = case.root/'wrong'
        else:
            with case.observe():
                if fault == 'admit':
                    startup.admit_folder(sentinel, create=False)
                elif fault == 'open':
                    SQLiteStore(sentinel, create=False)
                elif fault == 'create-write':
                    ls.remember(case.record, case.saved, None)
                else:
                    ls.read_selection(case.record)
        case.preflight(env)

    assert case.events[-1] == dict(stage='violation', boundary=boundary)
    assert not any(e['stage'] in ('opened', 'selected', 'remembered') for e in case.events)
    assert str(sentinel) not in delegated
    if fault in ('record', 'default', 'self'):
        assert delegated == [str(case.record)]
        assert [e['stage'] for e in case.events] == ['read', 'local_path', 'local_path', 'violation']
        assert not any(e['stage'] in ('admit', 'store') for e in case.events)
    elif fault == 'disagreement':
        # Base checks and resolver inputs only. Neither returned path may be used.
        assert delegated == [str(p) for p in (*case.bases.values(), case.base, case.record.parent)]
    else:
        assert not delegated
    assert list(sentinel.iterdir()) == [marker] and marker.read_bytes() == b'owned'
    (tmp_path/'negative.json').write_text(json.dumps(dict(
        fault=fault, attempts=case.events, delegated=delegated, sentinel_intact=True), indent=2))


def seed(directory):
    with closing(SQLiteStore(directory, create=True, timezone=ZONE)) as store:
        return store.dataset_id


def run_child(case, env):
    command = [sys.executable, '-I', '-B', '-u', str(REPO/'tests'/'_startup_child.py'),
               str(case.root), case.mode]
    observation = dict(command=command, cwd=str(REPO), timeout_seconds=20)
    try:
        result = subprocess.run(command, cwd=REPO, env=env, capture_output=True, timeout=20)
        observation.update(exit=result.returncode, stdout=result.stdout, stderr=result.stderr)
    except subprocess.TimeoutExpired as exc:
        observation.update(exit=None, timeout=True, stdout=exc.stdout or b'', stderr=exc.stderr or b'')
        raise
    finally:
        if 'stdout' in observation:
            for stream in ('stdout', 'stderr'):
                observation[stream] = observation[stream].decode('utf-8', errors='replace')
            (case.root/'launcher-observation.json').write_text(json.dumps(observation, indent=2))
    events = [json.loads(line) for line in observation['stdout'].splitlines()]
    stages = [e['stage'] for e in events]
    if result.returncode == 77 and stages[-2:] == ['launch', 'no_display']:
        pytest.skip(events[-1]['reason'])
    assert result.returncode == 0 and 'violation' not in stages, observation
    return events


@pytest.mark.parametrize('mode', ['explicit', 'remembered', 'create'])
def test_actual_source_launcher_process_ready_and_orderly_shutdown(tmp_path, mode):
    case, env = profile(tmp_path, mode)
    saved = seed(case.saved)
    ls.remember(case.record, case.saved, None)
    before = case.read_back()
    assert before.directory == case.saved
    other = None
    if mode == 'remembered':
        other = seed(case.default)
        assert saved != other
        expected = saved
    elif mode == 'explicit':
        expected = seed(case.target)
        assert expected != saved
    else:
        assert not case.target.exists()
        expected = None

    events = run_child(case, env)
    stages = [e['stage'] for e in events if e['stage'] not in ('local_path', 'writer_read')]
    discovery = ['locations', 'read', 'selected'] if mode == 'remembered' else []
    publication = ['remember', 'handoff_verified', 'remembered'] if mode == 'remembered' else []
    assert stages == ['imports', 'preflight', 'verified', 'launch', *discovery,
                      'admit', 'store', 'opened', 'ready', *publication,
                      'report', 'request_close', 'shutdown']
    observed = {e['stage']: e for e in events}
    assert observed['verified'] == next(e for e in case.events if e['stage'] == 'verified')
    assert observed['store']['directory'] == str(case.target)
    assert observed['store']['create'] is (mode == 'create')
    ready, report = observed['ready'], observed['report']
    assert ready['worker_type'] == 'DatabaseWorker' and ready['worker_alive']
    assert report['schema_version'] == 5 and report['semantic_verified']
    assert report['ordinary_startup_permitted'] and report['timezone'] == ZONE
    assert observed['shutdown'] == dict(stage='shutdown', stopped=True, worker_alive=False,
                                        app_alive=False, errors=[])
    identity = report['dataset_id']
    assert ready['dataset_id'] == observed['opened']['dataset_id'] == identity
    if expected is not None:
        assert identity == expected
    else:
        assert identity != saved
    after = case.read_back()
    assert after.directory == case.saved and after.raw == before.raw
    if mode == 'remembered':
        assert observed['selected']['directory'] == str(case.saved)
        assert observed['handoff_verified']['dataset_id'] == saved
    else:
        assert ls.same_domain_metadata(before.observation, after.observation)
    with closing(SQLiteStore(case.target)) as fresh:
        assert fresh.dataset_id == identity and fresh.timezone == ZONE
        verification = dict(mode=mode, remembered=saved, requested=expected, default=other,
                            reopened=fresh.dataset_id, timezone=fresh.timezone,
                            selection=str(after.directory), same_bytes=after.raw == before.raw,
                            same_metadata=ls.same_domain_metadata(before.observation, after.observation),
                            parent_events=case.events)
        (case.root/'verification.json').write_text(json.dumps(verification, indent=2))
