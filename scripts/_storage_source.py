"""Local storage and read-only Git admission for the storage runner."""
from configparser import RawConfigParser
import hashlib
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import stat

BASE = '0d4127f5bee5ff0f6deb2ae2370fcb007682a94c'
BASE_TREE = '459242d0fd39db22fb4f613143429e1b933ea827'
ORIGIN = 'https://github.com/rasusmilch/task_time.git'
BRANCH = 'feature/chronicle-rewrite'
ENTRY = 'scripts/qualify_windows_storage.py'
DELTA = {ENTRY, 'scripts/_storage_windows.py', 'scripts/_storage_source.py',
         'scripts/_storage_cases.py', 'scripts/_storage_evidence.py',
         'tests/test_windows_storage_runner.py', 'RUNNING.md', 'CHANGELOG.md',
         'docs/TESTING_STRATEGY.md'}
REPORT = 'Chronicle-POL-R-2026-10-19.txt'
DIGEST = '67564104d73aad95791f97a4e7bd44936282f66214ce9a2e9352562befc19625'
LIMIT = 8 << 20


class Stop(Exception):
    def __init__(self, reason, code=3):
        super().__init__(reason)
        self.reason, self.code = reason, code


def require(ok, reason, code=3):
    if not ok:
        raise Stop(reason, code)


def budget(path):
    raw = str(path)
    require(len(raw.encode('utf-16-le')) <= 480, 'PATH_LIMIT', 2)
    p = PureWindowsPath(raw)
    for part in p.parts[bool(p.anchor):]:
        require(':' not in part and not ntpath.isreserved(part) and part not in ('.', '..')
                and len(part.encode('utf-16-le')) <= 510, 'PATH_LIMIT', 2)


def separation(work, protected):
    for other in protected:
        require(not work.is_relative_to(other) and not other.is_relative_to(work),
                'SEPARATION', 2)


def layout(run):
    # pytest truncates the test component to 30 before numbering. Include
    # headroom for numbering, "current", lock and journal sidecars.
    for leaf in ('current/chronicle.sqlite3-journal', REPORT,
                 '.chronicle-timesheet-' + 'x'*36 + '.tmp'):
        budget(run / 'b2' / ('x'*40) / leaf)
    for leaf in ('s/' + 'x'*64, 'l/' + REPORT, 't/' + 'x'*64,
                 'Chronicle-Storage-' + '0'*16 + '.zip', 'archive.part'):
        budget(run / leaf)


def clean(st):
    return not (stat.S_ISLNK(st.st_mode) or
                getattr(st, 'st_file_attributes', 0) & 0x4C1400)  # reparse/offline/recall


def identity(path, directory=False):
    st = path.lstat()
    require(clean(st) and st.st_ino and (stat.S_ISDIR(st.st_mode) if directory
            else stat.S_ISREG(st.st_mode) and st.st_nlink == 1), 'UNSAFE_PATH')
    return st.st_dev, st.st_ino


def chain(path):
    for directory in (*reversed(path.parents), path):
        identity(directory, True)


def fresh(path):
    chain(path.parent)
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise Stop('COLLISION')


def read(path, limit=LIMIT):
    chain(path.parent)
    key = identity(path)
    with path.open('rb') as f:
        info = os.fstat(f.fileno())
        require(key == (info.st_dev, info.st_ino) and info.st_size <= limit, 'FILE')
        # A live writer may append after fstat. Only consume this prefix.
        data = f.read(info.st_size)
    require(len(data) == info.st_size and key == identity(path), 'FILE')
    return data


def write(path, data):
    fresh(path)
    with path.open('xb') as f:
        require(f.write(data) == len(data), 'FILE')
        f.flush()
        os.fsync(f.fileno())
    require(read(path) == data, 'FILE')


def probe(path):
    # Windows delete-on-close belongs to this open, never a later name.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_TEMPORARY', 0)
    fd = os.open(path, flags, 0o600)
    try:
        st = os.fstat(fd)
        require(os.write(fd, b'1') == 1, 'PROBE', 2)
        os.fsync(fd)
    finally:
        os.close(fd)
    if os.name != 'nt':
        require(identity(path) == (st.st_dev, st.st_ino), 'PROBE', 2)
        path.unlink()
    fresh(path)


def environment(run, system):
    home = run / 'h'
    env = dict(HOME=str(home), USERPROFILE=str(home), APPDATA=str(run/'a'),
               LOCALAPPDATA=str(run/'d'), HOMEDRIVE=home.drive,
               HOMEPATH=str(home)[len(home.drive):], COLUMNS='120', PY_COLORS='0',
               PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM='1',
               GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0',
               GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='')
    if system:
        env.update(SystemRoot=str(system), WINDIR=str(system), PATH=str(system/'System32'))
    for key in ('TEMP', 'TMP', 'TMPDIR'):
        env[key] = str(run/'t')
    return env


def same_checkout(raw, blob):
    return raw == blob or (b'\0' not in blob and b'\r' not in blob
                           and raw == blob.replace(b'\n', b'\r\n'))


def git_id(kind, data):
    header = f'{kind} {len(data)}\0'.encode()
    return hashlib.sha1(header + data).hexdigest()


def config(root):
    """Admit a plain full clone only. Inspect local config before starting Git."""
    meta = root / '.git'
    chain(meta)
    for directory in ('objects', 'objects/info', 'refs', 'objects/pack'):
        chain(meta / directory)
    fresh(root/'.gitmodules')
    for name in ('commondir', 'config.worktree', 'shallow', 'info/grafts',
                 'objects/info/alternates', 'objects/info/http-alternates', 'index.lock',
                 'MERGE_HEAD', 'rebase-apply', 'rebase-merge', 'CHERRY_PICK_HEAD',
                 'info/attributes', 'info/sparse-checkout', 'BISECT_START', 'REVERT_HEAD'):
        fresh(meta / name)
    require(not list((meta/'objects/pack').glob('*.promisor')), 'GIT_CONFIG', 2)
    raw = read(meta/'config', 65536).decode('utf-8')
    cfg = RawConfigParser(delimiters=('=',), empty_lines_in_values=False)
    require('\\' not in raw and '[DEFAULT]' not in raw, 'GIT_CONFIG', 2)
    cfg.read_string(raw)
    for section in cfg:
        if section == 'DEFAULT':
            continue
        keys = {'core': {'repositoryformatversion', 'filemode', 'bare', 'logallrefupdates',
                         'symlinks', 'ignorecase', 'autocrlf', 'longpaths'},
                'remote "origin"': {'url', 'fetch'}, 'user': {'name', 'email'}}.get(section)
        if re.fullmatch(r'branch "[\w./-]+"', section):
            keys = {'remote', 'merge', 'vscode-merge-base'}
        require(keys is not None and set(cfg[section]) <= keys
                and all('\n' not in v for v in cfg[section].values()), 'GIT_CONFIG', 2)
    require(cfg.get('remote "origin"', 'url', fallback=None) == ORIGIN, 'ORIGIN', 2)


def tree_id(files):
    dirs, items = {}, {}
    for path, oid in files.items():
        name, slash, tail = path.partition('/')
        if slash:
            dirs.setdefault(name, {})[tail] = oid
        else:
            items[name] = b'100644 ' + name.encode() + b'\0' + bytes.fromhex(oid)
    for name, group in dirs.items():
        items[name+'/'] = b'40000 ' + name.encode() + b'\0' + bytes.fromhex(tree_id(group))
    return git_id('tree', b''.join(items[key] for key in sorted(items)))


class Repository:
    def __init__(self, root, snapshot, expected, git):
        self.root, self.snapshot = root, snapshot
        self.expected, self.git = expected, git
        self.blobs = {}

    def manifest(self, revision, tree):
        records = self.git('ls-tree', '-rzl', revision).split(b'\0')
        require(records.pop() == b'' and 0 < len(records) <= 128, 'TREE', 2)
        files, seen = {}, {}
        for record in records:
            meta, name = record.decode('ascii').split('\t')
            mode, kind, oid, size = meta.split()
            require(mode == '100644' and kind == 'blob' and re.fullmatch('[a-f0-9]{40}', oid)
                    and 0 <= int(size) <= LIMIT and re.fullmatch(r'[\w.-]+(/[\w.-]+)*', name)
                    and not {'.', '..', '.git'}.intersection(name.lower().split('/')), 'TREE', 2)
            budget(self.snapshot / name)
            for p in (Path(name), *Path(name).parents):
                require(seen.setdefault(str(p).lower(), p.as_posix()) == p.as_posix(), 'TREE', 2)
            require(name not in files, 'TREE', 2)
            files[name] = oid, int(size)
        require(tree_id({n: v[0] for n, v in files.items()}) == tree, 'TREE', 2)
        return files

    def inspect(self):
        require(self.expected != BASE, 'REVISION', 2)
        config(self.root)
        git = self.git
        require(Path(git('rev-parse', '--show-toplevel').decode().strip()) == self.root
                and git('symbolic-ref', 'HEAD').strip() == ('refs/heads/'+BRANCH).encode()
                and git('remote', 'get-url', 'origin').strip() == ORIGIN.encode(), 'ORIGIN', 2)
        require(git('rev-parse', 'HEAD').strip() == self.expected.encode(), 'REVISION', 2)
        for rev in (BASE, self.expected):
            commit = git('cat-file', 'commit', rev)
            require(git_id('commit', commit) == rev, 'REVISION', 2)
            headers = commit.partition(b'\n\n')[0].decode().splitlines()
            tree = headers[0].removeprefix('tree ')
            if rev == BASE:
                require(tree == BASE_TREE, 'PARENT', 2)
                old = self.manifest(rev, tree)
            else:
                require([h for h in headers if h.startswith('parent ')] == ['parent '+BASE],
                        'PARENT', 2)
        files = self.manifest(self.expected, tree)
        require({n for n in old.keys() | files.keys() if old.get(n) != files.get(n)}
                == DELTA and old.keys() <= files.keys(), 'DELTA', 2)
        require(not git('status', '--porcelain=v1', '-z', '--untracked-files=all')
                and set(git('ls-files', '-v', '-z').split(b'\0')) ==
                {b''} | {('H '+n).encode() for n in files}, 'DIRTY', 2)
        return tree, files

    def checkout(self, files):
        for name, (oid, size) in files.items():
            blob = self.blobs[name]
            require(len(blob) == size and git_id('blob', blob) == oid
                    and same_checkout(read(self.root/name), blob), 'DRIFT')

    def install(self):
        tree, files = self.inspect()
        batch = ''.join(oid+'\n' for oid, _ in files.values()).encode()
        data = self.git('cat-file', '--batch', stdin=batch)
        pos = 0
        for name, (oid, size) in files.items():
            header = f'{oid} blob {size}\n'.encode()
            require(data.startswith(header, pos), 'TREE')
            pos += len(header)
            self.blobs[name] = data[pos:pos+size]
            pos += size
            require(data[pos:pos+1] == b'\n', 'TREE')
            pos += 1
        require(pos == len(data), 'TREE')
        self.checkout(files)
        self.snapshot.mkdir()
        made = {self.snapshot}
        for name, data in self.blobs.items():
            path = self.snapshot/name
            for directory in reversed(path.parents):
                if not directory.is_relative_to(self.snapshot) or directory in made:
                    continue
                chain(directory.parent)
                directory.mkdir()
                made.add(directory)
            write(path, data)
        self.verify()
        return dict(revision=self.expected, parent=BASE, tree=tree, files=len(files),
                    runner=hashlib.sha256(self.blobs[ENTRY]).hexdigest())

    def verify(self):
        stack, remaining = [self.snapshot], set(self.blobs)
        while stack:
            directory = stack.pop()
            chain(directory)
            for path in directory.iterdir():
                name = path.relative_to(self.snapshot).as_posix()
                if stat.S_ISDIR(path.lstat().st_mode):
                    require(any(n.startswith(name+'/') for n in self.blobs), 'DRIFT')
                    stack.append(path)
                else:
                    require(name in remaining and read(path) == self.blobs[name], 'DRIFT')
                    remaining.remove(name)
        require(not remaining, 'DRIFT')

    def recheck(self):
        self.verify()
        self.checkout(self.inspect()[1])
