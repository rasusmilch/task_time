"""Win32 boundary. No shell, PID targeting, elevation or uncontained fallback."""
import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import winreg

from _storage_source import Stop, budget, chain, identity, read, require, separation

K = c.WinDLL('kernel32', use_last_error=True)
A = c.WinDLL('advapi32', use_last_error=True)
P, D, S, H = c.c_void_p, w.DWORD, w.LPCWSTR, w.HANDLE
SIZE = c.c_size_t


def api(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, types
    return fn


def checked(ok):
    if not ok:
        raise c.WinError(c.get_last_error())
    return ok


close = api(K, 'CloseHandle', w.BOOL, H)
free = api(K, 'LocalFree', P, P)


def sid(ptr):
    value = P()
    checked(api(A, 'ConvertSidToStringSidW', w.BOOL, P, P)(ptr, c.byref(value)))
    try:
        return c.wstring_at(value)
    finally:
        free(value)


def user():
    token = H()
    checked(api(A, 'OpenProcessToken', w.BOOL, H, D, P)(-1, 8, c.byref(token)))
    try:
        info = api(A, 'GetTokenInformation', w.BOOL, H, D, P, D, P)
        size, elevation, buf = D(), D(), c.create_string_buffer(1024)
        checked(info(token, 20, c.byref(elevation), 4, c.byref(size)))
        require(elevation.value == 0, 'ELEVATION', 2)
        checked(info(token, 1, buf, len(buf), c.byref(size)))
        return sid(P.from_buffer(buf))
    finally:
        close(token)


def private(path, account):
    owner, acl, descriptor = P(), P(), P()
    rc = api(A, 'GetNamedSecurityInfoW', D, S, D, D, P, P, P, P, P)(
        str(path), 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(descriptor))
    require(rc == 0, 'ACCESS', 2)
    try:
        require(owner.value and sid(owner) == account and acl.value, 'ACCESS', 2)
        count = c.c_ushort.from_address(acl.value + 4).value
        require(count > 0, 'ACCESS', 2)
        for i in range(count):
            ace = P()
            checked(api(A, 'GetAce', w.BOOL, P, D, P)(acl, i, c.byref(ace)))
            kind = c.c_ubyte.from_address(ace.value).value
            # Only ordinary deny and allow ACEs. Include inherit-only grants.
            require(kind == 1 or (kind == 0 and sid(ace.value+8) in
                    {account, 'S-1-5-18', 'S-1-5-32-544'}), 'ACCESS', 2)
    finally:
        free(descriptor)


def local(path, file=False):
    budget(path)
    require(re.fullmatch('[a-zA-Z]:', path.drive) and path.is_absolute(), 'VOLUME', 2)
    device, fs = c.create_unicode_buffer(1024), c.create_unicode_buffer(32)
    checked(api(K, 'QueryDosDeviceW', D, S, P, D)(path.drive, device, len(device)))
    require(re.fullmatch(r'\\Device\\HarddiskVolume\d+', device.value)
            and api(K, 'GetDriveTypeW', D, S)(path.anchor) == 3, 'VOLUME', 2)
    checked(api(K, 'GetVolumeInformationW', w.BOOL, S, P, D, P, P, P, P, D)(
        path.anchor, None, 0, None, None, None, fs, len(fs)))
    require(fs.value == 'NTFS' and not any(p.lower().startswith(
        ('onedrive', 'dropbox', 'google drive', 'icloud drive', 'box sync'))
        for p in path.parts), 'VOLUME', 2)
    chain(path.parent if file else path)
    key = identity(path, not file)
    require(str(path.resolve(strict=True)).casefold() == str(path).casefold(), 'REDIRECT', 2)
    return key


def interpreter():
    exe, base = Path(sys.executable), Path(sys._base_executable)
    for path in (exe, base):
        require(path.name.lower() == 'python.exe', 'PYTHON', 2)
        local(path, True)
    image = c.create_unicode_buffer(32768)
    checked(api(K, 'GetModuleFileNameW', D, H, P, D)(None, image, len(image)))
    require(Path(image.value) in (exe, base) and base.parent == Path(sys.base_prefix)
            and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and not sys.flags.optimize and sys.implementation.name == 'cpython'
            and (3, 13) <= sys.version_info[:2] <= (3, 15)
            and c.sizeof(P) == 8, 'PYTHON', 2)
    prefix = exe.parent
    if prefix.name.lower() == 'scripts':
        prefix = prefix.parent
        cfg = read(prefix/'pyvenv.cfg', 65536).decode()
        homes = re.findall(r'(?im)^home\s*=\s*(.+)$', cfg)
        require(len(homes) == 1 and Path(homes[0].strip()) == base.parent,
                'PYTHON', 2)
    else:
        require(exe == base, 'PYTHON', 2)
    require(Path(sys.prefix) in (prefix, base.parent), 'PYTHON', 2)
    site = prefix/'Lib'/'site-packages'
    local(site)
    for path in map(Path, sys.path):
        require(path.is_relative_to(base.parent) or path.is_relative_to(prefix), 'PYTHON', 2)
        if path.exists():
            local(path, path.is_file())
    return site, Path(image.value)


def platform():
    version = sys.getwindowsversion()
    machine, native = w.WORD(), w.WORD()
    checked(api(K, 'IsWow64Process2', w.BOOL, H, P, P)(
        -1, c.byref(machine), c.byref(native)))
    require(version.major == 10 and version.build >= 22000 and version.product_type == 1
            and native.value == 0x8664 and machine.value == 0, 'WINDOWS', 2)
    # Suppress OS critical-error and crash dialogs in this process and children.
    api(K, 'SetErrorMode', D, D)(0x8003)
    return version.build


def folder(index):
    buf = c.create_unicode_buffer(260)
    rc = api(c.WinDLL('shell32'), 'SHGetFolderPathW', w.LONG, H, D, H, D, P)(
        None, index | 0x4000, None, 0, buf)
    require(rc == 0 and buf.value, 'VOLUME', 2)
    return Path(buf.value)


def git_installation():
    """Use the locally registered installation, never PATH or an alternate Git."""
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\GitForWindows')
    except FileNotFoundError:
        base = folder(38)/'Git'
    else:
        with key:
            path, kind = winreg.QueryValueEx(key, 'InstallPath')
        require(kind == winreg.REG_SZ, 'GIT', 2)
        base = Path(path)
    return base/'cmd'/'git.exe'


class Host:
    def __init__(self, root, work):
        self.build, self.account = platform(), user()
        self.site, self.image = interpreter()
        self.system = folder(36)
        self.git = git_installation()
        self.work = work
        separation(work, (root, self.site.parent.parent, Path(sys.base_prefix), self.system,
                          self.git.parents[1], folder(26), folder(28)))
        self.bound = {p: local(p, file) for p, file in (
            (self.system, False), (self.git, True), (root, False), (work, False),
            (Path(sys.executable), True), (self.image, True), (self.site, False))}
        private(work, self.account)
        c.set_last_error(0)
        self.mutex = checked(api(K, 'CreateMutexW', H, P, w.BOOL, S)(
            None, False, r'Global\Chronicle.Storage.4a'))
        if c.get_last_error() == 183:
            close(self.mutex)
            raise Stop('BUSY', 2)

    def check(self):
        for path, key in self.bound.items():
            require(local(path, path in (self.git, self.image, Path(sys.executable))) == key,
                    'REDIRECT')
        private(self.work, self.account)

    def secure(self, path):
        private(path, self.account)

    def close(self):
        checked(close(self.mutex))


class Startup(c.Structure):
    _fields_ = [('cb', D), ('reserved', P), ('desktop', P), ('title', P),
                ('position', D*7), ('flags', D), ('show', w.WORD), ('size', w.WORD),
                ('reserved2', P), ('stdin', H), ('stdout', H), ('stderr', H)]


class Extended(c.Structure):
    _fields_ = [('startup', Startup), ('attributes', P)]


class Process(c.Structure):
    _fields_ = [('process', H), ('thread', H), ('pid', D), ('tid', D)]


class Job:
    """x64 Win32 ABI. Atomic list assignment also covers a venv redirector."""
    def __init__(self):
        self.child = Process()
        self.confirmed = False
        self.handle = checked(api(K, 'CreateJobObjectW', H, P, S)(None, None))
        try:
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION.BasicLimitInformation.LimitFlags
            limits = c.create_string_buffer(144)
            D.from_buffer(limits, 16).value = 0x2000
            checked(api(K, 'SetInformationJobObject', w.BOOL, H, D, P, D)(
                self.handle, 9, limits, len(limits)))
            self.membership(-1, False)
        except BaseException:
            close(self.handle)
            raise

    def membership(self, process, expected):
        member = w.BOOL()
        checked(api(K, 'IsProcessInJob', w.BOOL, H, H, P)(
            process, self.handle, c.byref(member)))
        require(bool(member.value) == expected, 'CONTAINMENT')

    def start(self, argv, env, cwd, streams, before_resume):
        init = api(K, 'InitializeProcThreadAttributeList', w.BOOL, P, D, D, P)
        update = api(K, 'UpdateProcThreadAttribute', w.BOOL, P, D, SIZE, P, SIZE, P, P)
        create = api(K, 'CreateProcessW', w.BOOL, S, P, P, P, w.BOOL, D, P, S, P, P)
        size = SIZE()
        init(None, 2, 0, c.byref(size))
        buf = c.create_string_buffer(size.value)
        checked(init(buf, 2, 0, c.byref(size)))
        handles = (H*3)(*(msvcrt.get_osfhandle(f.fileno()) for f in streams))
        jobs = (H*1)(self.handle)
        try:
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            for key, value in ((0x20002, handles), (0x2000D, jobs)):
                checked(update(buf, 0, key, value, c.sizeof(value), None, None))
            si = Extended()
            si.startup.cb, si.startup.flags = c.sizeof(si), 0x100
            si.startup.stdin, si.startup.stdout, si.startup.stderr = handles
            si.attributes = c.addressof(buf)
            cmd = c.create_unicode_buffer(subprocess.list2cmdline(argv))
            block = c.create_unicode_buffer(''.join(
                f'{k}={env[k]}\0' for k in sorted(env, key=str.upper)))
            # Suspended, Unicode environment, extended startup, no console.
            checked(create(argv[0], cmd, None, None, True, 0x08080404, block, str(cwd),
                           c.byref(si), c.byref(self.child)))
            self.membership(self.child.process, True)
            self.confirmed = True
            before_resume()
            require(api(K, 'ResumeThread', D, H)(self.child.thread) == 1, 'CONTAINMENT')
        finally:
            api(K, 'DeleteProcThreadAttributeList', None, P)(buf)
            for handle in handles:
                os.set_handle_inheritable(handle, False)

    def poll(self):
        if not self.child.process:
            return None
        wait = api(K, 'WaitForSingleObject', D, H, D)(self.child.process, 0)
        if wait == 258:
            return None
        require(wait == 0, 'CONTAINMENT')
        value = D()
        checked(api(K, 'GetExitCodeProcess', w.BOOL, H, P)(self.child.process, c.byref(value)))
        return value.value

    def empty(self):
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION.ActiveProcesses
        info = c.create_string_buffer(48)
        checked(api(K, 'QueryInformationJobObject', w.BOOL, H, D, P, D, P)(
            self.handle, 1, info, len(info), None))
        if D.from_buffer(info, 40).value:
            return False
        # An empty job alone cannot prove that an unconfirmed process exited.
        return not self.child.process or self.poll() is not None

    def terminate(self):
        checked(api(K, 'TerminateJobObject', w.BOOL, H, D)(self.handle, 4))

    def close(self):
        closed = [close(h) for h in (self.child.thread, self.child.process, self.handle) if h]
        require(all(closed) and (not self.child.process or self.confirmed), 'CONTAINMENT')
