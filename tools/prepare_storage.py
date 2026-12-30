"""Local preparation only. The reviewed runner owns qualification and delivery."""
import hashlib
import os
from pathlib import Path
import re
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
TREE = '257ce721e5e6271bbd70e97ca33a1b17e3913d3c'
ENTRY_HASH = 'c26ad3ab91addf59d8b21be618dbef48f617dc207cbab6eb01b990faf74d5fe8'
ALLOWED = {'CHANGELOG.md', 'RUNNING.md', 'docs/TESTING_STRATEGY.md',
           'qualify.ps1', 'tools/prepare_storage.py', 'tools/test_prepare_storage.py'}


def helper(name, expected):
    path = ROOT/'scripts'/(name+'.py')
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('unexpected setup helper')
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    sys.modules[name] = mod
    exec(compile(data, str(path), 'exec'), mod.__dict__)
    return mod


def create_private(win, directory, account):
    """Create once with a protected, inheritable DACL. Never edit an existing directory."""
    import ctypes as c
    from ctypes import wintypes as w

    class Security(c.Structure):
        _fields_ = [('size', w.DWORD), ('descriptor', c.c_void_p), ('inherit', w.BOOL)]

    descriptor = c.c_void_p()
    convert = win.api(win.A, 'ConvertStringSecurityDescriptorToSecurityDescriptorW',
                      w.BOOL, w.LPCWSTR, w.DWORD, c.c_void_p, c.c_void_p)
    acl = 'D:P' + ''.join(f'(A;OICI;FA;;;{sid})' for sid in (account, 'SY', 'BA'))
    win.checked(convert(acl, 1, c.byref(descriptor), None))
    try:
        security = Security(c.sizeof(Security), descriptor, False)
        mkdir = win.api(win.K, 'CreateDirectoryW', w.BOOL, w.LPCWSTR, c.c_void_p)
        win.checked(mkdir(str(directory), c.byref(security)))
    finally:
        win.free(descriptor)
    win.local(directory)
    win.private(directory, account)


class SetupError(Exception):
    """Only a fixed diagnostic code is suitable for the console."""


def run_job(job_class, log, argv, cwd, env, seconds):
    """Use the runner's owned jobs for setup too. Capture setup output only in private files."""
    end = time.monotonic() + seconds
    with open(os.devnull, 'rb') as inp, log.with_suffix('.out').open('xb') as out, \
            log.with_suffix('.err').open('xb') as err:
        job = job_class()
        try:
            job.start(argv, env, cwd, (inp, out, err), lambda: None)
            while not job.empty():
                if time.monotonic() >= end:
                    raise TimeoutError
                time.sleep(.05)
            if time.monotonic() >= end:
                raise TimeoutError
            if job.poll() != 0:
                raise SetupError('COMMAND')
        except BaseException:
            if not job.empty():
                job.terminate()
            raise
        finally:
            job.close()
    with log.with_suffix('.out').open('rb') as stream:
        result = stream.read(65537)
        if len(result) > 65536:
            raise ValueError('unexpected setup output')
        return result


def checkout(src, run, git_exe, system, root, session, revision):
    """Copy only local history into an independent full repository on the required branch."""
    def git(cwd, *args):
        env = src.environment(session, system)
        if args[0] == 'fetch':
            env['GIT_ALLOW_PROTOCOL'] = 'file'
        config = ['-c', 'core.hooksPath='+str(session/'no-hooks'),
                  '-c', 'core.fsmonitor=false', '-c', 'maintenance.auto=false',
                  '-c', 'core.autocrlf='+('true' if cwd == root else 'false')]
        try:
            return run([str(git_exe), *config, *args], cwd, env, 60)
        except SetupError as exc:
            raise SetupError('GIT_'+args[0].upper()) from exc

    src.config(root)
    src.require(git(root, 'symbolic-ref', '--short', 'HEAD').strip() == src.BRANCH.encode(), 'BRANCH')
    src.require(not git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all'), 'DIRTY')
    git(root, 'merge-base', '--is-ancestor', revision, 'HEAD')
    changes = git(root, 'diff', '--no-renames', '--name-only', '-z', revision, 'HEAD', '--')
    src.require(set(changes.decode().split('\0')) - {''} <= ALLOWED, 'DRIFT')
    src.require(git(root, 'rev-parse', revision+'^{tree}').strip() == TREE.encode(), 'REVISION')

    dest = session/'source'
    dest.mkdir()
    git(dest, 'init', '--quiet', '--template=')
    # Empty templates omit the info directory that source admission inspects.
    (dest/'.git'/'info').mkdir(exist_ok=True)
    git(dest, 'remote', 'add', 'origin', src.ORIGIN)
    git(dest, 'fetch', '--quiet', '--no-tags', '--no-recurse-submodules', root.as_uri(), revision)
    git(dest, 'switch', '--quiet', '--no-track', '-c', src.BRANCH, revision)
    src.config(dest)
    src.require(git(dest, 'rev-parse', 'HEAD').strip() == revision.encode(), 'REVISION')
    entry = src.read(dest/src.ENTRY).replace(b'\r\n', b'\n')
    src.require(hashlib.sha256(entry).hexdigest() == ENTRY_HASH, 'BOOTSTRAP')


def provision(run, python, session):
    # Respect the approved package index, proxy and certificate settings.
    env = dict(os.environ)
    for key in ('VIRTUAL_ENV', 'PIP_USER', 'PIP_TARGET', 'PIP_PREFIX', 'PIP_ROOT', 'PIP_LOG'):
        env.pop(key, None)
    env.update(TEMP=str(session/'t'), TMP=str(session/'t'), TMPDIR=str(session/'t'))
    print('Setup 2/3 | Creating a private virtual environment', flush=True)
    venv = session/'v'
    try:
        run([str(python), '-I', '-B', '-S', '-m', 'venv', str(venv)], session, env, 120)
    except SetupError as exc:
        raise SetupError('VENV') from exc
    print('Setup 3/3 | Installing test wheels from the configured package source', flush=True)
    exe = venv/'Scripts'/'python.exe'
    try:
        run([str(exe), '-I', '-B', '-m', 'pip', '--disable-pip-version-check', '--no-input',
             '--no-cache-dir', '--retries', '1', '--timeout', '15', 'install', '--only-binary=:all:',
             '--target', str(venv/'Lib'/'site-packages'), 'tzdata==2026.5', 'pytest==9.2.0'],
            session, env, 180)
    except SetupError as exc:
        raise SetupError('PACKAGES') from exc


def setup(session, revision):
    src = helper('_storage_source', 'a555c85c826775ee67cb8083d3c7730b2d9b28cab714e956a62d253bc748c103')
    win = helper('_storage_windows', '97597747c6ee8e7be009aa4477739ee2ba7782081b4fabd21aa802bed89aef90')
    win.platform()
    account = win.user()
    win.interpreter()
    git_exe, system = win.git_installation(), win.folder(36)
    win.local(git_exe, True)
    win.local(ROOT)
    win.local(session.parent)
    src.require(session.parent == win.folder(40) and re.fullmatch('CQ-[0-9a-f]{16}', session.name)
                and re.fullmatch('[0-9a-f]{40}', revision), 'PATH')
    src.separation(session, (ROOT, Path(sys.base_prefix), git_exe.parents[1], system,
                             win.folder(26), win.folder(28)))
    src.layout(session/'work'/('r-'+'0'*16))
    create_private(win, session, account)
    for name in ('work', 'h', 'a', 'd', 't'):
        (session/name).mkdir()
        win.private(session/name, account)

    count = 0

    def run(argv, cwd, env, seconds):
        nonlocal count
        count += 1
        return run_job(win.Job, session/f'setup-{count}', argv, cwd, env, seconds)

    print('Setup 1/3 | Checking the checkout and preparing reviewed source locally', flush=True)
    checkout(src, run, git_exe, system, ROOT, session, revision)
    provision(run, Path(sys.executable), session)
    win.local(session/'v'/'Scripts'/'python.exe', True)
    print('Setup complete | Starting storage checks. Only the final runner status can offer a ZIP.',
          flush=True)


def main():
    if (os.name != 'nt' or len(sys.argv) != 3 or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or sys.flags.optimize
            or not (3, 13) <= sys.version_info[:2] <= (3, 15)):
        print('BLOCKED | Windows 11 x64 and CPython 3.13-3.15 required | no ZIP')
        return 2
    print('Checking Windows, Python, Git and private storage', flush=True)
    try:
        setup(Path(sys.argv[1]), sys.argv[2])
    except KeyboardInterrupt:
        print('Setup interrupted | keep all files private | no ZIP')
        return 3
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SetupError) else getattr(exc, 'reason', None)
        if not isinstance(reason, str) or not re.fullmatch('[A-Z_-]{1,32}', reason):
            reason = type(exc).__name__
        print(f'BLOCKED | setup failed ({reason}) | keep all files private | no ZIP')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
