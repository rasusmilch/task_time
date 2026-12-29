"""One local storage check. See RUNNING.md for the operator trust boundary."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import traceback
import types

# Pins of the helper blobs in the reviewed bootstrap, independent of local Git
# configuration and sys.path. The complete revision is checked before pytest.
PINS = {
    '_storage_source': '764ec124fc9c4caafdc73ff336db85fbab2593b3aaa8600251428bff02751dc1',
    '_storage_cases': 'bdb81f2ca9f5695af2eac9c44546c0e97f5a09984c2067e5608b867374f2cbe6',
    '_storage_evidence': '2f21fe4f063c96e221de3bbdab959f264a82f610c5593cd77eb8832e951badcc',
    '_storage_windows': '97597747c6ee8e7be009aa4477739ee2ba7782081b4fabd21aa802bed89aef90',
}


def trusted(data, pin):
    blob = data.replace(b'\r\n', b'\n')
    if (data not in (blob, blob.replace(b'\n', b'\r\n'))
            or hashlib.sha256(blob).hexdigest() != pin):
        raise ValueError('bootstrap')
    return blob


def arguments(args):
    if (len(args) != 4 or args[::2] != ['--expected-revision', '--work-root']
            or not re.fullmatch('[0-9a-f]{40}', args[1]) or not Path(args[3]).is_absolute()
            or '..' in Path(args[3]).parts or any(ord(ch) < 32 for ch in args[3])):
        raise ValueError('arguments')
    return args[1], Path(args[3])


def blocked(reason):
    print(f'BLOCKED {reason} | 0/17 | no private run | no ZIP (admission refused)', flush=True)
    raise SystemExit(2)


if __name__ == '__main__':
    started = time.monotonic()
    try:
        revision, work = arguments(sys.argv[1:])
    except ValueError:
        blocked('ARGUMENTS')
    if os.name != 'nt':
        blocked('WINDOWS_REQUIRED')
    if (not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode
            or sys.flags.optimize or not (3, 13) <= sys.version_info[:2] <= (3, 15)):
        blocked('PYTHON_FLAGS_OR_VERSION')
    root = Path.cwd()
    if (Path(__file__) != root/'scripts/qualify_windows_storage.py'
            or not re.fullmatch('[A-Za-z]:', root.drive)
            or not re.fullmatch('[A-Za-z]:', work.drive)):
        blocked('ROOT')
    try:
        for directory in (*root.parents, root, root/'scripts'):
            if directory.lstat().st_file_attributes & 0x4C1400:
                blocked('REDIRECT')
        for name, pin in PINS.items():
            path = root/'scripts'/f'{name}.py'
            st = path.lstat()
            if st.st_file_attributes & 0x4C1400 or st.st_nlink != 1 or st.st_size > 65536:
                blocked('BOOTSTRAP')
            code = compile(trusted(path.read_bytes(), pin), str(path), 'exec')
            module = sys.modules[name] = types.ModuleType(name)
            module.__file__ = str(path)
            exec(code, module.__dict__)
        import _storage_windows as windows
    except Exception:
        blocked('BOOTSTRAP')

import _storage_source as src
import _storage_evidence as ev
from _storage_cases import options
from _storage_source import Stop, require


def display(message):
    print(message, flush=True)


class Watch:
    """Only the worker touches files and process APIs. The watchdog can latch
    expiry while the worker is in a synchronous host call."""
    def __init__(self, start, clock=time.monotonic, output=display):
        self.start, self.clock, self.output = start, clock, output
        self.phase, self.step = 'admission', 'host'
        self.progress = self.heartbeat = self.since = start
        self.end = start + ev.BUDGETS['admission']
        self.child_end = self.idle = float('inf')
        self.completed = 0
        self.cancel = None
        self.final = False
        self.cleanup_end = None

    def left(self):
        return min(self.end, self.child_end, self.idle,
                   self.start + ev.BUDGETS['overall'] - (0 if self.final else 75))

    def check(self):
        if self.cancel:
            raise Stop(self.cancel, 4)
        if self.clock() >= self.left():
            self.cancel = 'TIMEOUT'
            raise Stop('TIMEOUT', 4)

    def beat(self, force=False):
        now = self.clock()
        if force or now-self.heartbeat >= 4:
            self.heartbeat = now
            self.output(f'{self.phase} {self.step} | {self.completed}/17 | '
                        f'{now-self.start:.1f}s elapsed | {now-self.progress:.1f}s idle | '
                        f'{max(0, self.left()-now):.1f}s left')

    def transition(self, phase, step, record):
        self.check()
        self.measure(record)
        self.phase, self.step, self.since = phase, step, self.clock()
        if phase in ('g1', 'g2'):
            self.end = self.since + ev.BUDGETS['group']
        self.progress = self.since
        self.beat(True)

    def measure(self, record):
        record.times[self.phase] = int(1000*(self.clock()-self.since))

    def finalize(self):
        if self.final:
            return
        self.final = True
        self.end = min(self.start + ev.BUDGETS['overall'], self.clock()+ev.BUDGETS['final'])
        self.cancel = None
        self.child_end = self.idle = float('inf')

    def tick(self, step):
        self.check()
        self.step, self.progress = step, self.clock()
        self.idle = self.progress + ev.BUDGETS['idle']


class Controller:
    def __init__(self, host, job, root, run, revision, watch):
        self.host, self.job, self.root, self.run = host, job, root, run
        self.watch, self.logs = watch, run/'l'
        self.record = ev.Record(run.name[2:], host.build)
        self.repo = src.Repository(root, run/'s', revision, self.git)
        self.env = src.environment(run, host.system)
        self.paths = {}
        self.counter = 0
        self.ready = False

    def prepare(self):
        src.layout(self.run)
        self.host.check()
        for path in (self.run, *(self.run/x for x in 'lhtad')):
            path.mkdir()
            self.host.secure(path)
            self.paths[path] = src.identity(path, True)
        self.guard()
        src.probe(self.run/'p')
        self.ready = True
        self.note(settings=self.env, expected=self.repo.expected, python=sys.executable,
                  site=str(self.host.site), image=str(self.host.image))

    def guard(self):
        self.watch.check()
        self.boundaries()

    def boundaries(self):
        self.host.check()
        for path, key in self.paths.items():
            require(src.identity(path, True) == key, 'REDIRECT')
            self.host.secure(path)

    def note(self, **values):
        # Private only. Never used to construct the shareable inventory.
        self.counter += 1
        require(src.identity(self.logs, True) == self.paths[self.logs], 'REDIRECT')
        src.write(self.logs/f'{self.counter:03}.json',
                  ev.encode(dict(utc=time.time(), elapsed=self.watch.clock()-self.watch.start,
                                 phase=self.watch.phase, **values)))

    def change(self, phase, step):
        self.watch.transition(phase, step, self.record)
        self.guard()
        self.note(step=step)

    def observe(self, trace, path):
        if not path.exists():
            return
        before = len(trace.events)
        try:
            trace.consume(src.read(path, 65536))
        finally:
            for _, _, stage, index, _, _ in trace.events[before:]:
                case = trace.rows[index]['case'] if index >= 0 else 'inventory'
                self.watch.tick(case+' '+stage)
                if stage == 'finish':
                    self.watch.completed += 1
                    self.watch.beat(True)

    def stop_job(self, job):
        w = self.watch
        w.cleanup_end = min(w.clock()+ev.BUDGETS['cleanup'], w.start+ev.BUDGETS['overall'])
        if not job.empty():
            job.terminate()
        while not job.empty():
            require(w.clock() < w.cleanup_end, 'CLEANUP')
            time.sleep(.02)
        require(w.clock() < w.cleanup_end, 'CLEANUP')

    def supervise(self, argv, cwd, streams, paths, trace):
        w = self.watch
        job = self.job()
        native = None
        try:
            w.check()
            job.start(argv, self.env, cwd, streams, w.check)
            while True:
                if native is None:
                    native = job.poll()
                    if trace is not None:
                        trace.native = native
                w.check()
                for path in paths:
                    require(path.stat().st_size <= src.LIMIT, 'FLOOD')
                if trace is not None:
                    self.observe(trace, self.logs/f'g{trace.group}.events')
                if native is not None and job.empty():
                    w.check()
                    return native
                time.sleep(.04)
        except BaseException as exc:
            error = exc if isinstance(exc, Stop) else Stop('STARTUP')
            self.record.fail(w.phase, error)
            try:
                self.stop_job(job)
                if native is None:
                    native = job.poll()
                    if trace is not None:
                        trace.native = native
            except Exception as cleanup:
                self.record.cleanup = False
                raise Stop('CLEANUP') from cleanup
            raise
        finally:
            try:
                job.close()
            except Exception as exc:
                self.record.cleanup = False
                raise Stop('CLEANUP') from exc
            finally:
                w.cleanup_end = None
                if self.record.cleanup:
                    self.note(native=native, quiescent=True)

    def command(self, label, argv, cwd, stdin=None, trace=None):
        w = self.watch
        w.check()
        w.child_end = w.clock()+ev.BUDGETS['git'] if label == 'git' else float('inf')
        w.tick('git '+argv[-1] if label == 'git' else label)
        try:
            self.guard()
            prefix = self.logs / (f'git{self.counter}' if label == 'git' else label)
            out, err = (prefix.with_suffix(ext) for ext in ('.out', '.err'))
            inp = Path(os.devnull)
            if stdin is not None:
                inp = prefix.with_suffix('.in')
                src.write(inp, stdin)
            self.note(argv=argv, cwd=str(cwd), log=prefix.name)
            with out.open('xb') as stdout, err.open('xb') as stderr, inp.open('rb') as data:
                native = self.supervise(argv, cwd, (data, stdout, stderr), (out, err), trace)
            self.guard()
            output = src.read(out), src.read(err)
            w.check()
            return native, *output
        finally:
            w.child_end = w.idle = float('inf')

    def git(self, *args, stdin=None):
        argv = [str(self.host.git), '-c', 'core.hooksPath='+str(self.run/'no-hooks'),
                '-c', 'core.fsmonitor=false', '-c', 'maintenance.auto=false',
                '-c', 'core.autocrlf=true', '-c', 'submodule.recurse=false',
                '-c', 'gc.auto=0', '-c', 'core.untrackedCache=false', *args]
        code, out, err = self.command('git', argv, self.root, stdin)
        require(not code and not err, 'GIT', 2)
        return out

    def python(self, mode, trace=None):
        self.repo.verify()
        root = self.repo.snapshot
        argv = [sys.executable, '-I', '-B', '-S', '-X', 'utf8',
                str(root/'scripts/_storage_cases.py'), mode, sys.executable,
                str(self.host.site), str(self.host.image)]
        return self.command(mode, argv, root, trace=trace)

    def tests(self):
        r = self.record
        self.change('inert', 'containment')
        code, out, err = self.command('inert', [sys.executable, '-I', '-B', '-S', '-c',
            'import subprocess,sys; subprocess.run([sys.executable,"-I","-B","-S","-c",'
            '"pass"],check=True);print(17)'], self.run)
        require(code == 0 and not err and out in (b'17\n', b'17\r\n'), 'INERT', 2)
        self.change('source', 'Git')
        if self.host.build is not None:
            src.config(self.root)
            require(re.fullmatch(rb'git version [0-9.]+\.windows\.\d+', self.git('--version').strip()),
                    'GIT', 2)
        r.source = self.repo.install()
        self.note(source=r.source)
        self.change('runtime', 'imports')
        code, out, err = self.python('runtime')
        if code and out.startswith(b'{"refusal":'):
            reason = json.loads(out)['refusal']
            raise Stop(reason if reason in ev.REASONS else 'IMPORT', 2)
        require(not code and not err, 'RUNTIME', 2)
        r.runtime = ev.versions(json.loads(out))
        r.isolated = True
        self.note(runtime=r.runtime)
        for t in r.traces:
            label = f'g{t.group}'
            self.change(label, 'collection')
            xml = self.logs/f'{label}.xml'
            events = self.logs/f'{label}.events'
            for path in (self.run/f'b{t.group}', xml, events):
                src.fresh(path)
            self.note(pytest=options(self.repo.snapshot, self.run, t.group))
            code, out, err = self.python(label, t)
            t.check(src.read(events, 65536), src.read(xml, 524288), out, err, xml)
            self.watch.check()
        self.watch.check()
        self.watch.finalize()
        self.change('report', 'Chicago')
        r.report = ev.chicago(self.run/'b2', self.logs, t.binding)
        self.note(chicago=src.DIGEST)

    def failure(self, exc, final=False):
        r, w = self.record, self.watch
        error = exc if isinstance(exc, Stop) else Stop('IO' if isinstance(exc, OSError) else 'UNKNOWN')
        if final:
            error = Stop('DRIFT' if w.phase == 'recheck' else 'ARCHIVE')
        elif w.cancel:
            error = Stop(w.cancel, 4)
        r.fail(w.phase, error)
        if self.ready and r.cleanup:
            try:
                self.boundaries()
                self.note(error=error.reason, diagnostic=traceback.format_exc())
            except Exception:
                r.code = 3

    def execute(self):
        r, w = self.record, self.watch
        delivery = None
        try:
            w.transition('probe', 'storage', r)
            self.prepare()
            self.tests()
            w.check()
        except Exception as exc:
            self.failure(exc)
        if not self.ready:
            return 2, r.first[1], None
        if not r.cleanup:
            return 3, 'CLEANUP', None
        w.finalize()
        if r.source:
            try:
                self.change('recheck', 'source')
                self.repo.recheck()
                w.check()
                r.rechecked = True
                self.note(rechecked=True)
            except Exception as exc:
                self.failure(exc, True)
        if not r.cleanup:
            return 3, 'CLEANUP', None
        try:
            self.change('archive', 'validation')
            self.note(result=r.code, first=r.first, cleanup=r.cleanup, rechecked=r.rechecked,
                      groups=[dict(native=t.native, pytest=t.exit, completed=t.completed,
                                   agreement=t.verified) for t in r.traces])
            delivery = ev.deliver(self.run, r, self.guard)
            self.guard()
            self.note(delivery=str(delivery[0]), sha256=delivery[1], result=r.code,
                      elapsed_ms={**r.times, 'archive': int(1000*(w.clock()-w.since))})
            w.check()
        except Exception as exc:
            self.failure(exc, True)
            return 3, 'ARCHIVE', None
        return r.code, r.first[1] if r.first else 'OK', delivery


def bounded(watch, operation):
    done = threading.Event()
    result = []

    def worker():
        try:
            result.append(operation())
        except Exception as exc:
            result.append((exc.code if isinstance(exc, Stop) else 2,
                           exc.reason if isinstance(exc, Stop) else 'HOST', None))
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True).start()
    limit = None
    while True:
        try:
            if done.wait(.05):
                return result[0] if result else (3, 'UNKNOWN', None)
            watch.beat()
            watch.check()
            limit = None
        except KeyboardInterrupt:
            watch.cancel = watch.cancel or 'CANCELLED'
        except Stop:
            pass
        except OSError:
            watch.cancel = 'CANCELLED'
        if watch.cancel:
            limit = limit or watch.clock()+ev.BUDGETS['cleanup']
            # Never inspect a stuck worker's logs, even if the direct process exited.
            if watch.clock() >= min(limit, watch.start+ev.BUDGETS['overall']):
                return 3, 'CLEANUP', None


def main():
    run = work/('r-'+secrets.token_hex(8))
    watch = Watch(started)
    display(f'admission | proposed private run {run}')

    controller = None

    def operation():
        nonlocal controller
        host = windows.Host(root, work)
        try:
            controller = Controller(host, windows.Job, root, run, revision, watch)
            return controller.execute()
        finally:
            try:
                host.close()
            except OSError:
                raise Stop('CLEANUP')

    code, reason, delivery = bounded(watch, operation)
    share = f'review only {delivery[0]} SHA-256 {delivery[1]}' if delivery else f'no ZIP ({reason})'
    first = controller.record.first if controller else None
    detail = f'first {first[0]} {first[1]}' if first else reason
    if controller and controller.record.issue and controller.record.issue != reason:
        detail += f' | evidence {controller.record.issue}'
    display(f'{ev.CODES[code]} {detail} | {watch.completed}/17 | private {run} | {share}')
    return code


if __name__ == '__main__':
    sys.exit(main())
