"""Setup controls. No Windows invocation, personal data or package downloads."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import prepare_storage as setup


def load(path):
    spec = importlib.util.spec_from_file_location('control', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


src = load(setup.ROOT/'scripts/_storage_source.py')


def test_no_argument_handoff_and_pins():
    text = (setup.ROOT/'qualify.ps1').read_text(encoding='ascii')
    assert "$revision = '970a25e4437a317c000f8518b240558651c43cfc'" in text
    assert setup.TREE == '257ce721e5e6271bbd70e97ca33a1b17e3913d3c'
    assert '$args.Count -ne 0' in text
    assert text.count('qualify_windows_storage.py') == 1
    assert text.index('prepare_storage.py') < text.index('exit $LASTEXITCODE') < text.index('Push-Location')
    assert "--expected-revision $revision --work-root $work" in text
    assert '$result = $LASTEXITCODE' in text and text.rstrip().endswith('exit $result')
    for name in ('_storage_source', '_storage_windows', 'qualify_windows_storage'):
        data = (setup.ROOT/'scripts'/(name+'.py')).read_bytes().replace(b'\r\n', b'\n')
        assert hashlib.sha256(data).hexdigest() in Path(setup.__file__).read_text()


@pytest.fixture
def history(tmp_path, monkeypatch):
    # Exercise real local object transfer without trusting a remote or revising the user's refs.
    session = tmp_path/'private'
    session.mkdir()
    for name in ('t', 'h', 'a', 'd'):
        (session/name).mkdir()
    git = shutil.which('git')
    root = tmp_path/'developer space'
    root.mkdir()

    def command(cwd, *args):
        return subprocess.check_output([git, '-c', 'user.name=Test', '-c', 'user.email=t@example.invalid',
                                        *args], env=src.environment(session, None), cwd=cwd).strip()

    def commit():
        command(root, 'add', '.')
        command(root, 'commit', '-qm', 'fixture')
        return command(root, 'rev-parse', 'HEAD').decode()

    command(root, 'init', '-q', '-b', src.BRANCH)
    command(root, 'remote', 'add', 'origin', src.ORIGIN)
    (root/'scripts').mkdir()
    shutil.copyfile(setup.ROOT/src.ENTRY, root/src.ENTRY)
    (root/'product').write_bytes(b'reviewed')
    pin = commit()
    monkeypatch.setattr(setup, 'TREE', command(root, 'rev-parse', 'HEAD^{tree}').decode())
    (root/'qualify.ps1').write_bytes(b'new command')
    tip = commit()

    def run(argv, cwd, env, seconds):
        assert 0 < seconds <= 60 and env['GIT_TERMINAL_PROMPT'] == '0'
        if 'fetch' in argv:
            assert env['GIT_ALLOW_PROTOCOL'] == 'file' and argv[-2:] == [root.as_uri(), pin]
        else:
            assert env['GIT_ALLOW_PROTOCOL'] == ''
        return subprocess.check_output(argv, cwd=cwd, env=env, timeout=seconds)

    def prepare():
        setup.checkout(src, run, git, None, root, session, pin)

    return prepare, command, commit, root, session/'source', pin.encode(), tip.encode()


def test_newer_checkout_produces_separate_full_reviewed_source(history):
    prepare, command, _, root, dest, pin, tip = history
    prepare()
    assert command(root, 'rev-parse', 'HEAD') == tip
    assert command(dest, 'rev-parse', 'HEAD') == pin
    assert command(dest, 'branch', '--show-current') == src.BRANCH.encode()
    assert command(dest, 'remote', 'get-url', 'origin') == src.ORIGIN.encode()
    assert command(dest, 'rev-parse', '--is-shallow-repository') == b'false'
    assert not command(root, 'status', '--porcelain')
    assert not command(dest, 'status', '--porcelain')
    assert not (dest/'qualify.ps1').exists()
    with pytest.raises(FileExistsError):
        prepare()


@pytest.mark.parametrize('mode', ['dirty', 'product', 'branch', 'origin', 'tree', 'runner'])
def test_rejects_wrong_source(history, monkeypatch, mode):
    prepare, command, commit, root, dest, _, _ = history
    if mode in ('dirty', 'product'):
        (root/'product').write_bytes(b'changed')
        if mode == 'product':
            commit()
    elif mode == 'branch':
        command(root, 'switch', '-qc', 'wrong')
    elif mode == 'origin':
        command(root, 'remote', 'set-url', 'origin', 'file:///wrong')
    elif mode == 'tree':
        monkeypatch.setattr(setup, 'TREE', '0'*40)
    else:
        monkeypatch.setattr(setup, 'ENTRY_HASH', '0'*64)
    with pytest.raises(src.Stop, match=dict(dirty='DIRTY', product='DRIFT', branch='BRANCH',
                                            origin='ORIGIN', tree='REVISION', runner='BOOTSTRAP')[mode]):
        prepare()
    assert dest.exists() is (mode == 'runner')


@pytest.mark.parametrize('failure', [0, 1, 2])
def test_private_install_and_failure_stop(tmp_path, monkeypatch, failure):
    calls = []
    redirects = {'PIP_PREFIX', 'PIP_TARGET', 'PIP_USER', 'VIRTUAL_ENV', 'PIP_ROOT', 'PIP_LOG'}
    for k in redirects:
        monkeypatch.setenv(k, 'unrelated')
    monkeypatch.setenv('PIP_INDEX_URL', 'https://example.invalid/approved')

    def run(argv, cwd, env, seconds):
        calls.append(argv)
        assert cwd == tmp_path and 0 < seconds <= 180
        assert redirects.isdisjoint(env)
        assert env['PIP_INDEX_URL'] == 'https://example.invalid/approved'
        assert env['TEMP'] == str(tmp_path/'t')
        if len(calls) == failure:
            raise setup.SetupError('COMMAND')

    if failure:
        with pytest.raises(setup.SetupError, match='VENV' if failure == 1 else 'PACKAGES'):
            setup.provision(run, Path(sys.executable), tmp_path)
    else:
        setup.provision(run, Path(sys.executable), tmp_path)
    assert len(calls) == (failure or 2)
    assert calls[0][-2:] == ['venv', str(tmp_path/'v')]
    if len(calls) == 2:
        install = calls[1]
        assert install[0] == str(tmp_path/'v'/'Scripts'/'python.exe')
        assert '--no-input' in install and '--only-binary=:all:' in install
        assert install[-4:] == ['--target', str(tmp_path/'v'/'Lib'/'site-packages'),
                                'tzdata==2026.5', 'pytest==9.2.0']


@pytest.mark.parametrize('mode', ['complete', 'timeout', 'failure'])
def test_bounded_setup_jobs(tmp_path, mode):
    actions = []

    class Job:
        def start(self, argv, env, cwd, streams, check):
            actions.append('start')
            streams[1].write(b'output')

        def poll(self):
            return int(mode == 'failure')

        def empty(self):
            return mode != 'timeout'

        def terminate(self):
            actions.append('terminate')

        def close(self):
            actions.append('close')

    def run():
        return setup.run_job(Job, tmp_path/'job', ['fixture'], tmp_path, {}, 0 if mode == 'timeout' else 5)

    if mode == 'complete':
        assert run() == b'output'
    else:
        with pytest.raises(TimeoutError if mode == 'timeout' else setup.SetupError):
            run()
    assert actions == (['start', 'terminate', 'close'] if mode == 'timeout' else ['start', 'close'])
