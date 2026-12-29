"""Private containment and observations for test_startup's source process."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import runpy
import sys
import threading
import tkinter as tk
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    # The child runs with -I, without the parent's import path or user site.
    sys.path.insert(0, str(REPO / 'src'))

import chronicle
from chronicle import launcher_selection as ls, startup
from chronicle.app import ChronicleApp, backend_ready
from chronicle.sqlite_store import DATABASE, SQLiteStore
from chronicle.worker import DatabaseWorker

ZONE = 'America/Chicago'
# remember() re-reads its adjacent, UUID-named stage before placement.
STAGE = re.compile(r'\.launcher-selection-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.tmp')


class Launch:
    """Expected paths come only from the parent's private root and mode."""

    def __init__(self, root, mode, platform=sys.platform, *, fallback=False):
        if not root.is_absolute() or mode not in ('remembered', 'explicit', 'create'):
            raise ValueError('Invalid launch arguments')
        self.root = root
        self.mode = mode
        self.bases = dict(LOCALAPPDATA=root/'local', HOME=root/'home', XDG_DATA_HOME=root/'xdg')
        self.base = root/'xdg'
        support = self.base
        if platform == 'win32':
            self.base = support = root/'local'
        elif platform == 'darwin':
            self.base = root/'home'
            support = self.base/'Library'/'Application Support'
        elif fallback:
            del self.bases['XDG_DATA_HOME']
            self.base = root/'home'
            support = self.base/'.local'/'share'
        self.default = support/'Chronicle'/'Data'
        self.record = self.default.parent/'launcher-selection.json'
        self.saved = root/'saved'
        self.target = self.saved if mode == 'remembered' else root/'requested'
        self.events = []
        self.allowed = ()
        self.selection = self.flow = None
        self.writing = False

    def event(self, stage, **data):
        entry = dict(stage=stage, **data)
        self.events.append(entry)
        if __name__ == '__main__':
            print(json.dumps(entry), flush=True)

    def require(self, condition, boundary):
        if not condition:
            # Startup catches errors at several boundaries. Never lose a refusal.
            self.event('violation', boundary=boundary)
            raise AssertionError(boundary)

    def check_bases(self, env):
        for key in ('LOCALAPPDATA', 'HOME', 'XDG_DATA_HOME'):
            expected = self.bases.get(key)
            self.require(env.get(key) == (str(expected) if expected else None), key)
        for key in ('TMPDIR', 'TEMP', 'TMP'):
            self.require(env.get(key) == str(self.root), key)
        self.require(env.get('USERPROFILE') == str(self.root/'home'), 'USERPROFILE')
        for path in self.bases.values():
            self.require(ls.local_path(path).is_dir(), 'missing base')

    def resolve(self, resolver, **kwargs):
        # Reject even a resolver that tries to inspect the wrong base.
        with patch.object(self, 'allowed', (self.base, self.record.parent)):
            result = resolver(**kwargs)
        self.require(result.folder == self.default and result.record == self.record,
                     'resolved locations')
        return result

    def preflight(self, env, platform=sys.platform):
        self.event('preflight')
        self.check_bases(env)
        with patch.object(ls, 'local_path', self.guard_path(ls.local_path)):
            self.resolve(ls.locations, environ=env, platform=platform)
        for directory in (self.default, self.saved, self.target):
            ls.local_path(directory)
            self.require(not self.record.is_relative_to(directory), 'record in dataset')
        ls.local_path(self.record)
        self.event('verified', folder=str(self.default), record=str(self.record))

    def guard_path(self, local_path, *, record=None):
        # read_selection validates the record first, then its untrusted pointer.
        expected = iter((record, self.saved)) if record is not None else None

        def checked(value):
            self.event('local_path', path=str(value))
            allowed = (next(expected, None),) if expected is not None else self.allowed
            self.require(any(p is not None and str(value) == str(p) for p in allowed), 'local_path')
            return local_path(value)
        return checked

    def read_back(self):
        with patch.object(ls, 'local_path', self.guard_path(ls.local_path, record=self.record)):
            return ls.read_selection(self.record)

    @contextmanager
    def observe(self):
        """Delegate to the real functions only after checking each attempted route."""
        locations, read, remember = ls.locations, ls.read_selection, ls.remember
        local_path, admit, open_store = ls.local_path, startup.admit_folder, SQLiteStore.__init__
        saved = self.mode == 'remembered'
        create = self.mode == 'create'

        def resolve():
            self.event('locations')
            self.require(saved, 'application discovery')
            return self.resolve(locations)

        def read_selection(path):
            self.event('writer_read' if self.writing else 'read', path=str(path))
            stage = self.writing and path.parent == self.record.parent and STAGE.fullmatch(path.name)
            self.require(saved and (path == self.record or stage), 'selection read')
            with patch.object(ls, 'local_path', self.guard_path(local_path, record=path)):
                selection = read(path)
            self.require(selection is not None and selection.directory == self.saved, 'record target')
            if not self.writing:
                self.selection = selection
                self.event('selected', directory=str(selection.directory))
            return selection

        def admit_folder(value, **kwargs):
            self.event('admit', directory=str(value), **kwargs)
            self.require(value == self.target and kwargs['create'] is create, 'admission')
            self.require(not saved or self.selection is not None, 'missing selection')
            with patch.object(self, 'allowed', (self.target, self.target/DATABASE)):
                directory = admit(value, **kwargs)
            self.require(directory == self.target, 'admitted folder')
            return directory

        def store(instance, directory, **kwargs):
            self.event('store', directory=str(directory), **kwargs)
            self.require(directory == self.target and kwargs['create'] is create, 'store open')
            self.require(not saved or self.selection is not None, 'open without selection')
            self.require(type(threading.current_thread()) is DatabaseWorker, 'worker ownership')
            for path in (directory, directory/DATABASE, directory/'.chronicle.lock'):
                local_path(path)
            open_store(instance, directory, **kwargs)
            self.event('opened', dataset_id=instance.dataset_id, timezone=instance.timezone)

        def write(path, directory, expected):
            self.event('remember', path=str(path), directory=str(directory))
            self.require(saved and path == self.record and directory == self.saved
                         and expected is self.selection and expected is not None, 'remember route')
            flow = self.flow
            self.require(flow and not flow.alive and not flow.frame.winfo_exists()
                         and flow.app.ready and flow.app.worker is flow.worker
                         and flow.app.root is flow.root, 'remember before handoff')
            self.event('handoff_verified', dataset_id=flow.app.dataset_id)
            with patch.object(self, 'writing', True), patch.object(self, 'allowed', (path, directory)):
                remember(path, directory, expected)
            self.event('remembered')

        with (patch.object(ls, 'local_path', self.guard_path(local_path)),
              patch.object(ls, 'locations', resolve),
              patch.object(ls, 'read_selection', read_selection),
              patch.object(ls, 'remember', write),
              patch.object(startup, 'admit_folder', admit_folder),
              patch.object(SQLiteStore, '__init__', store)):
            yield

    def run(self):
        origin = Path(chronicle.__file__).resolve()
        self.event('imports', origin=str(origin), executable=sys.executable)
        self.require(origin == REPO/'src'/'chronicle'/'__init__.py', 'import origin')
        self.preflight(os.environ)
        errors = []
        handoff = startup.StartupWindow.handoff
        report_error = tk.Tk.report_callback_exception

        def callback_error(root, kind, error, tb):
            errors.append(repr(error))
            self.event('callback_error', error=repr(error))
            report_error(root, kind, error, tb)

        def ready(flow, message):
            self.flow = flow
            worker = flow.worker
            self.event('ready', dataset_id=message.value['dataset_id'],
                       worker_type=type(worker).__name__, worker_alive=worker.is_alive(),
                       schema_version=message.value['schema_version'],
                       semantic_verified=message.value['semantic_verified'],
                       ordinary_startup_permitted=message.value['ordinary_startup_permitted'])
            self.require(backend_ready(message.value) and type(worker) is DatabaseWorker
                         and worker.is_alive(), 'worker readiness')
            handoff(flow, message)
            app = flow.app
            self.require(type(app) is ChronicleApp and app.ready and app.worker is worker
                         and app.root is flow.root, 'application handoff')
            flow.root.after(20, observe_report)

        def observe_report():
            app = self.flow.app
            if app.state.get('report') is None:
                app.root.after(20, observe_report)
                return
            self.require(app.ready and backend_ready(app.state) and app.worker.is_alive()
                         and app.dataset_id == app.state['dataset_id'], 'initial report')
            self.event('report', dataset_id=app.dataset_id, timezone=app.timezone,
                       schema_version=app.state['schema_version'],
                       semantic_verified=app.state['semantic_verified'],
                       ordinary_startup_permitted=app.state['ordinary_startup_permitted'])
            self.event('request_close')
            app.request_close()

        sys.argv = [str(REPO/'run_chronicle.py')]
        if self.mode != 'remembered':
            sys.argv.extend(['--data-dir', str(self.target)])
        if self.mode == 'create':
            sys.argv.extend(['--create', '--timezone', ZONE])
        self.event('launch', argv=sys.argv)
        with (self.observe(), patch.object(startup.StartupWindow, 'handoff', ready),
              patch.object(tk.Tk, 'report_callback_exception', callback_error)):
            runpy.run_path(sys.argv[0], run_name='__main__')
        app = self.flow.app
        app.worker.join(2)
        self.event('shutdown', errors=errors, stopped=app._worker_stopped,
                   worker_alive=app.worker.is_alive(), app_alive=app.alive)
        self.require(not errors and app._worker_stopped and not app.worker.is_alive()
                     and not app.alive, 'shutdown')
        self.require(all(e['stage'] != 'violation' for e in self.events), 'caught refusal')


if __name__ == '__main__':
    launch = Launch(Path(sys.argv[1]), sys.argv[2])
    try:
        launch.run()
    except tk.TclError as exc:
        if (sys.platform in ('win32', 'darwin') or os.environ.get('DISPLAY')
                or str(exc) != 'no display name and no $DISPLAY environment variable'
                or launch.events[-1]['stage'] != 'launch'):
            raise
        launch.event('no_display', reason=str(exc))
        sys.exit(77)
