"""One local storage check. See RUNNING.md for the operator trust boundary."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sys
import threading
import time
import traceback
import types
from typing import NamedTuple

# Pins of the helper blobs in the reviewed bootstrap, independent of local Git
# configuration and sys.path. The complete revision is checked before pytest.
PINS = {
    '_storage_source': 'a555c85c826775ee67cb8083d3c7730b2d9b28cab714e956a62d253bc748c103',
    '_storage_cases': 'bdb81f2ca9f5695af2eac9c44546c0e97f5a09984c2067e5608b867374f2cbe6',
    '_storage_evidence': '024e0dfab92fc35ab389cb65bff10be23f27da7b0dafbde1465e4e3182c6542c',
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


class Decision(NamedTuple):
    """Facts sealed at host release or expiry, before private recording."""
    result: tuple
    phase: str
    first: tuple | None
    stop: str | None
    issue: str | None
    completed: int
    cleanup: bool


class ReportingError(RuntimeError):
    """Publication is settled but the operator cannot rely on a normal status."""


def _late_interrupt(signum, frame):
    # Too late to cancel the one promotion attempt. Never replay this signal.
    pass


class PrivateOutcome:
    """One bound stream. Only promotion of the closed stage commits a result."""
    def __init__(self, target, bound):
        self.target = target
        self.pending = target.with_name('outcome.pending')
        for path in (self.target, self.pending):
            src.budget(path)
            src.fresh(path)
        self.parents = [(p, src.identity(p, True)) for p in reversed(target.parents)]
        for path, key in self.parents:
            if path in bound:
                require(bound[path] == key, 'OUTCOME')
        self.stream = self.pending.open('xb', buffering=0)
        try:
            self.key = src.identity(self.pending)
            self.check_stream(self.stream)
            self.check_names()
        except BaseException:
            self.stream.close()
            raise

    def check_stream(self, stream):
        fd = stream.fileno()
        info = os.fstat(fd)
        require(not os.get_inheritable(fd) and info.st_nlink == 1 and
                (info.st_dev, info.st_ino) == self.key, 'OUTCOME')

    def check_names(self):
        for directory, key in self.parents:
            require(src.identity(directory, True) == key, 'OUTCOME')
        require(src.identity(self.pending) == self.key, 'OUTCOME')
        src.fresh(self.target)

    def stage(self, decision):
        code, reason, delivery = decision.result
        synced = False
        with self.stream as stream:
            self.check_names()
            self.check_stream(stream)
            data = ev.encode(dict(exit=code, reason=reason, first=decision.first,
                                  stop=decision.stop, issue=decision.issue,
                                  completed=decision.completed, cleanup=decision.cleanup,
                                  delivery=str(delivery[0]) if delivery else None,
                                  sha256=delivery[1] if delivery else None))
            require(stream.write(data) == len(data), 'OUTCOME')
            stream.flush()
            os.fsync(stream.fileno())
            synced = True
        require(synced and stream.closed, 'OUTCOME')
        self.check_names()

    def commit(self):
        if os.name == 'nt':
            os.rename(self.pending, self.target)  # Windows refuses replacement.
        else:
            # Portable tests keep the staging alias. No cleanup after commit.
            os.link(self.pending, self.target, follow_symlinks=False)


class Watch:
    """The clock and the single completion slot share one lock. Never take it
    into a host call, event wait, file operation or output callback."""
    def __init__(self, start, clock=time.monotonic, output=display):
        self.start, self.clock, self.output = start, clock, output
        self.phase, self.step = 'admission', 'host'
        self.progress = self.heartbeat = self.since = start
        self.overall = start + ev.BUDGETS['overall']
        self.end = start + ev.BUDGETS['admission']
        self.child_end = self.idle = float('inf')
        self.completed = 0
        self.final = False
        self.lock = threading.RLock()
        self.stop = self.halt = self.limit = self.cleanup_end = None
        self.decision = self.completion = self.candidate = self.first = self.issue = None
        self.children_closed = True
        self.managed = self.required = self.reporting = False
        self.outcome = None

    def left(self):
        with self.lock:
            return min(self.end, self.child_end, self.idle,
                       self.overall - (0 if self.final else 75))

    @property
    def cancel(self):
        with self.lock:
            return self.stop

    @cancel.setter
    def cancel(self, cause):
        with self.lock:
            now = self.clock()
            self._expire(now)
            self._latch(cause, now)

    def _latch(self, cause, at):
        if self.decision is None and not self.halt:
            self.first = self.first or (self.phase, cause)
            self.stop = self.stop or cause
            self.halt = cause
            self.limit = min(self.overall, at + ev.BUDGETS['cleanup'])

    def _expire(self, now):
        deadline = self.left()
        if now >= deadline:
            self._latch('TIMEOUT', deadline)

    def _check(self):
        now = self.clock()
        self._expire(now)
        if self.halt or self.decision is not None:
            raise Stop(self.halt or 'CLEANUP', 4)
        return now

    def check(self):
        with self.lock:
            self._check()

    @property
    def frozen(self):
        with self.lock:
            return self.decision is not None

    def beat(self, force=False):
        with self.lock:
            if self.decision is not None:
                return
            now = self.clock()
            if not force and now-self.heartbeat < 4:
                return
            self.heartbeat = now
            message = (f'{self.phase} {self.step} | {self.completed}/17 | '
                       f'{now-self.start:.1f}s elapsed | {now-self.progress:.1f}s idle | '
                       f'{max(0, self.left()-now):.1f}s left')
        self.output(message)

    def transition(self, phase, step, record):
        with self.lock:
            now = self._check()
            record.times[self.phase] = int(1000*(now-self.since))
            self.phase, self.step, self.since = phase, step, now
            if phase in ('g1', 'g2'):
                self.end = now + ev.BUDGETS['group']
            self.progress = now
        self.beat(True)

    def finalize(self):
        with self.lock:
            if self.final or self.decision is not None:
                return
            now = self.clock()
            self._expire(now)
            if self.limit is not None and now >= self.limit:
                return
            self.final = True
            self.end = min(self.overall, now+ev.BUDGETS['final'])
            # Permit diagnostic work only. The original stop remains binding.
            self.halt = self.limit = None
            self.child_end = self.idle = float('inf')

    def tick(self, step, *, git=False, finished=False):
        with self.lock:
            now = self._check()
            self.step, self.progress = step, now
            self.idle = now + ev.BUDGETS['idle']
            if git:
                self.child_end = now + ev.BUDGETS['git']
            if finished:
                self.completed += 1

    def end_child(self):
        with self.lock:
            if self.decision is not None:
                return
            self._expire(self.clock())
            self.child_end = self.idle = float('inf')

    def cleanup(self, starting):
        with self.lock:
            now = self.clock()
            if starting:
                end = min(now+ev.BUDGETS['cleanup'], self.overall,
                          self.limit if self.limit is not None else self.overall)
                if self.decision is None:
                    self.cleanup_end = end
                return end
            if self.decision is None and self.cleanup_end is not None:
                require(now < self.cleanup_end, 'CLEANUP')
                self.cleanup_end = None

    def reserve(self, path, bound=None):
        with self.lock:
            if not self.managed:
                return
            require(self.decision is None and not self.required, 'OUTCOME')
            self.required = True
        outcome = PrivateOutcome(path, bound or {})
        with self.lock:
            if self.decision is None:
                self.outcome = outcome
                return
        outcome.stream.close()
        raise Stop('CLEANUP')

    def propose(self, record, result):
        with self.lock:
            if self.decision is not None:
                return
            self._expire(self.clock())
            self.first = self.first or record.first
            self.issue = record.issue or self.issue
            self.children_closed = record.cleanup
            self.phase, self.step = 'cleanup', 'host release'
            if result[2] and result[0] == record.code:
                self.candidate = result

    def settle(self, result=None):
        """Only the returning worker or an expired cleanup can freeze timing.
        No provisional result is returned to callers waiting for publication."""
        with self.lock:
            if self.decision is not None:
                return self.completion
            now = self.clock()
            self._expire(now)
            expired = any(d is not None and now >= d for d in (self.limit, self.cleanup_end))
            if result is None and not expired:
                return
            code, reason, delivery = result or (3, 'CLEANUP', None)
            first = self.first[1] if self.first else None
            cleanup = self.children_closed and not expired and reason != 'CLEANUP'
            if not cleanup:
                self.issue = 'CLEANUP'
                result = (3, first or 'CLEANUP', None)
            elif self.halt or (self.stop and (code != 4 or reason != self.stop)):
                self.issue = self.issue or 'WITHHELD'
                result = (3, first, None)
            elif (delivery or code in (0, 1, 4)) and (
                    not delivery or result != self.candidate or (code == 4 and not self.stop)):
                self.issue = 'DELIVERY'
                result = (3, first or 'DELIVERY', None)
            self.decision = Decision(result, self.phase, self.first, self.stop, self.issue,
                                     self.completed, cleanup)

    def publish(self):
        """The bounded caller is the sole reporter. Never retry a recording."""
        with self.lock:
            if self.reporting or self.decision is None:
                return self.completion
            self.reporting = True
            decision, outcome = self.decision, self.outcome
            required = self.required or (self.managed and decision.result[0] in (0, 1, 4))
        if not required:
            return self._complete(decision.result, decision.issue)

        failed = (3, decision.first[1] if decision.first else 'OUTCOME', None)
        restore = None
        try:
            try:
                require(outcome is not None, 'OUTCOME')
                outcome.stage(decision)
                require(threading.current_thread() is threading.main_thread(), 'OUTCOME')
                previous = signal.getsignal(signal.SIGINT)
                require(previous is not None, 'OUTCOME')
                signal.signal(signal.SIGINT, _late_interrupt)
                restore = previous
            except (Exception, KeyboardInterrupt):
                return self._complete(failed, 'OUTCOME')

            # A successful OS call commits the exact staged tuple. Keep SIGINT
            # protected across its return and both possible completion writes.
            try:
                outcome.commit()
            except OSError:
                return self._complete(failed, 'OUTCOME')
            return self._complete(decision.result, decision.issue)
        finally:
            if restore is not None:
                try:
                    signal.signal(signal.SIGINT, restore)
                except (Exception, KeyboardInterrupt) as exc:
                    raise ReportingError('SIGINT restoration failed. Keep all files private.') from exc

    def _complete(self, result, issue):
        with self.lock:
            self.issue, self.completion = issue, result
            return self.completion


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
        try:
            self.watch.reserve(self.logs/'outcome.json', self.paths)
        except Exception as exc:
            raise Stop('OUTCOME') from exc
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
        if self.watch.frozen:
            return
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
                self.watch.tick(case+' '+stage, finished=stage == 'finish')
                if stage == 'finish':
                    self.watch.beat(True)

    def stop_job(self, job):
        w = self.watch
        end = w.cleanup(True)
        if not job.empty():
            job.terminate()
        while not job.empty():
            require(w.clock() < end, 'CLEANUP')
            time.sleep(.02)
        require(w.clock() < end, 'CLEANUP')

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
            self.record_failure(error)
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
                w.cleanup(False)
            except Exception as exc:
                self.record.cleanup = False
                raise Stop('CLEANUP') from exc
            finally:
                if self.record.cleanup:
                    self.note(native=native, quiescent=True)

    def command(self, label, argv, cwd, stdin=None, trace=None):
        w = self.watch
        w.tick('git '+argv[-1] if label == 'git' else label, git=label == 'git')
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
            w.end_child()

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
        if self.watch.cancel:
            raise Stop(self.watch.cancel, 4)
        self.change('report', 'Chicago')
        r.report = ev.chicago(self.run/'b2', self.logs, t.binding)
        self.note(chicago=src.DIGEST)

    def record_failure(self, error=None):
        """Worker only. Order classification against stops before any I/O."""
        w, record = self.watch, self.record
        with w.lock:
            if w.decision is not None:
                return
            w._expire(w.clock())
            if w.stop and not record.first:
                record.fail(w.first[0], Stop(w.stop, 4))
            if error is not None:
                record.fail(w.phase, error)
            w.first = w.first or record.first
            w.issue = record.issue or w.issue

    def failure(self, exc, final=False):
        r, w = self.record, self.watch
        error = exc if isinstance(exc, Stop) else Stop('IO' if isinstance(exc, OSError) else 'UNKNOWN')
        if final:
            error = Stop('DRIFT' if w.phase == 'recheck' else 'ARCHIVE')
        self.record_failure(error)
        if self.ready and r.cleanup and not w.frozen:
            try:
                self.boundaries()
                self.note(error=error.reason, diagnostic=traceback.format_exc())
            except Exception:
                self.record_failure(Stop('IO'))

    def execute(self):
        result = self._execute()
        self.watch.propose(self.record, result)
        return result

    def _execute(self):
        r, w = self.record, self.watch
        delivery = None
        try:
            w.transition('probe', 'storage', r)
            self.prepare()
            self.tests()
            w.check()
        except Exception as exc:
            self.failure(exc)
        if w.frozen:
            return 3, 'CLEANUP', None
        if not self.ready:
            return 3 if r.first[1] == 'OUTCOME' else 2, r.first[1], None
        if not r.cleanup:
            return 3, 'CLEANUP', None
        w.finalize()
        if w.cancel:
            self.record_failure()
        if r.source:
            try:
                self.change('recheck', 'source')
                self.repo.recheck()
                w.check()
                r.rechecked = True
                self.note(rechecked=True)
            except Exception as exc:
                self.failure(exc, True)
        if not r.cleanup or w.frozen:
            return 3, 'CLEANUP', None
        try:
            self.change('archive', 'validation')
            self.note(provisional=r.code, first=r.first, children_closed=r.cleanup, rechecked=r.rechecked,
                      groups=[dict(native=t.native, pytest=t.exit, completed=t.completed,
                                   agreement=t.verified) for t in r.traces])
            delivery = ev.deliver(self.run, r, self.guard)
            self.guard()
            self.note(candidate=str(delivery[0]), sha256=delivery[1], provisional=r.code,
                      elapsed_ms={**r.times, 'archive': int(1000*(w.clock()-w.since))})
            w.check()
        except Exception as exc:
            self.failure(exc, True)
            return 3, r.first[1] if r.first else 'CLEANUP', None
        return r.code, r.first[1] if r.first else 'OK', delivery


def bounded(watch, operation):
    done = threading.Event()
    watch.managed = True

    def worker():
        result = (3, 'CLEANUP', None)
        try:
            result = operation()
        except Stop as exc:
            result = exc.code, exc.reason, None
        except Exception:
            result = (3, 'CLEANUP', None) if watch.outcome else (2, 'HOST', None)
        finally:
            watch.settle(result)
            done.set()

    threading.Thread(target=worker, daemon=True).start()
    while True:
        try:
            if done.wait(.05):
                break
            watch.settle()
            if watch.frozen:
                break
            watch.check()
        except (KeyboardInterrupt, OSError):
            watch.cancel = 'CANCELLED'
        except Stop:
            pass
        try:
            watch.beat()
        except (KeyboardInterrupt, OSError):
            watch.cancel = 'CANCELLED'
    return watch.publish()


def terminal(watch, run, result):
    code, reason, delivery = result
    share = f'review only {delivery[0]} SHA-256 {delivery[1]}' if delivery else f'no ZIP ({reason})'
    detail = f'first {watch.first[0]} {reason}' if watch.first else reason
    if watch.cancel and watch.cancel != reason:
        detail += f' | stop {watch.cancel}'
    if watch.issue and watch.issue != reason:
        detail += f' | issue {watch.issue}'
    cleanup = 'confirmed' if watch.decision.cleanup else 'unconfirmed'
    display(f'{ev.CODES[code]} {detail} | {watch.completed}/17 | cleanup {cleanup} | '
            f'private {run} | {share}')
    return code


def run_controller(controller):
    try:
        return controller.execute()
    finally:
        try:
            controller.host.close()
        except Exception as exc:
            raise Stop('CLEANUP') from exc


def main():
    run = work/('r-'+secrets.token_hex(8))
    watch = Watch(started)
    display(f'admission | proposed private run {run}')

    def operation():
        host = windows.Host(root, work)
        try:
            controller = Controller(host, windows.Job, root, run, revision, watch)
        except Exception:
            try:
                host.close()
            except Exception as exc:
                raise Stop('CLEANUP') from exc
            raise
        return run_controller(controller)

    return terminal(watch, run, bounded(watch, operation))


if __name__ == '__main__':
    sys.exit(main())
