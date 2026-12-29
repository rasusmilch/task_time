"""Fixed inventory and isolated pytest child for the Windows storage runner."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __name__ == '__main__':
    # Launched by the controller only, inside the already verified blob snapshot.
    sys.path.insert(0, str(Path(__file__).parent))

from _storage_source import (REPORT, Stop, chain, environment, fresh, identity,
                             layout, require)

if __name__ == '__main__':
    if os.name == 'nt':
        import _storage_windows as win
    # Check the installation's original isolated paths, excluding our temporary
    # import directory. Never expose scripts as a dependency search root.
    sys.path.pop(0)

SELECTORS = (
    ('tests/test_store.py', 'tests/test_worker.py'),
    ('tests/test_reporting.py::test_frozen_bytes_publication_saved_inventory_and_movement',
     'tests/test_reporting.py::test_report_conflict_requires_exact_review_and_never_changes_registered_evidence',
     'tests/test_report_integrity.py::test_genuine_registered_observations',
     'tests/test_weekly.py::test_chicago_week_and_registered_bytes')
)
CASES = (tuple("""tests.test_store::test_single_schema_fresh_profile_and_complete_semantics
tests.test_store::test_owner_exclusion_reopen_and_no_overwrite
tests.test_store::test_invalid_current_database_refuses[marker]
tests.test_store::test_invalid_current_database_refuses[foreign]
tests.test_store::test_invalid_current_database_refuses[ddl]
tests.test_store::test_invalid_current_database_refuses[receipt]
tests.test_store::test_invalid_current_database_refuses[metadata]
tests.test_store::test_service_requires_active_transaction_and_real_dataset
tests.test_worker::test_actual_worker_ready_one_owner_serialized_request_and_shutdown
tests.test_worker::test_worker_refuses_damaged_semantics_before_ready
tests.test_worker::test_worker_original_request_uncertainty_isolation""".splitlines()),
         tuple("""tests.test_reporting::test_frozen_bytes_publication_saved_inventory_and_movement
tests.test_reporting::test_report_conflict_requires_exact_review_and_never_changes_registered_evidence
tests.test_report_integrity::test_genuine_registered_observations[parent-2a5e96e216dab8fe45b706f956afbc2a420d3ab0]
tests.test_report_integrity::test_genuine_registered_observations[reviewed-6c3dd7f9b0bff55419de5247b69a6f9da4c97a23]
tests.test_report_integrity::test_genuine_registered_observations[numbered-aae5dcc824b0183af642d48182cbcd11d9560f76]
tests.test_weekly::test_chicago_week_and_registered_bytes""".splitlines()))


def nodes(group):
    return [name.replace('.', '/', 1).replace('::', '.py::', 1)
            for name in CASES[group-1]]


def options(root, run, group):
    return ['-q', '-ra', '-x', '-p', 'no:cacheprovider', '-o', 'addopts=',
            '-c', str(root/'pyproject.toml'), '--rootdir', str(root),
            '--confcutdir', str(root), '--basetemp', str(run/f'b{group}'),
            '--junitxml', str(run/'l'/f'g{group}.xml'), *SELECTORS[group-1]]


def observer(pytest, group, sink):
    expected = nodes(group)
    emit = sink.write

    class Observer:
        seq = 0
        rejected = False
        current = -1

        def record(self, stage, result='', detail=None):
            self.seq += 1
            line = json.dumps([self.seq, stage, self.current, result, detail]) + '\n'
            raw = line.encode('ascii')
            require(emit(raw) == len(raw), 'EVENTS')

        def pytest_deselected(self, items):
            self.rejected = True

        def pytest_collection_finish(self, session):
            if (self.rejected or session.testsfailed or
                    [i.nodeid for i in session.items] != expected):
                self.record('refused')
                pytest.exit('Unexpected storage collection', returncode=3)
            self.record('collection')

        def pytest_runtest_logstart(self, nodeid, location):
            self.current += 1
            require(expected[self.current] == nodeid, 'COLLECTION')
            self.record('start')

        @pytest.hookimpl(wrapper=True)
        def pytest_runtest_makereport(self, item, call):
            report = yield
            require(item.nodeid == expected[self.current], 'COLLECTION')
            outcome, extra = report.outcome, None
            if hasattr(report, 'wasxfail') or item.get_closest_marker('xfail'):
                outcome = 'xfail'
            elif call.excinfo is not None and report.failed:
                exc = call.excinfo.value
                if isinstance(exc, AssertionError) and call.when == 'call':
                    outcome = 'assertion'
                extra = [type(exc).__name__, getattr(exc, 'errno', None),
                         getattr(exc, 'winerror', None)]
            elif (group == 2 and self.current == len(expected)-1
                  and call.when == 'call' and report.passed):
                directory = item.funcargs['tmp_path']
                extra = [directory.name, *identity(directory, True), *identity(directory/REPORT)]
            self.record(call.when, outcome, extra)
            return report

        def pytest_runtest_logfinish(self, nodeid, location):
            require(expected[self.current] == nodeid, 'COLLECTION')
            self.record('finish')

        def pytest_warning_recorded(self, warning_message):
            self.record('warning')

    return Observer()


def version(value):
    require(re.fullmatch(r'\d+(\.\d+){1,3}', value), 'VERSION', 2)
    return list(map(int, value.split('.')))


def runtime(root, run, exe, site, image):
    layout(run)
    require(Path.cwd() == root == run/'s' and Path(sys.executable) == exe
            and sys.flags.isolated and sys.flags.no_site and not sys.flags.optimize
            and sys.dont_write_bytecode, 'PYTHON', 2)
    system = None
    if os.name == 'nt':
        win.platform()
        require(win.interpreter() == (site, image), 'PYTHON', 2)
        system = win.folder(36)
        account = win.user()
        for directory in (run.parent, run, root, *(run/d for d in 'htald')):
            win.local(directory)
            win.private(directory, account)
    else:
        require(image == exe.resolve(), 'PYTHON', 2)
    for key, value in environment(run, system).items():
        require(os.environ.get(key, '') == value, 'REDIRECT', 2)
    for directory in (site, root, *(run/d for d in 'htald')):
        chain(directory)
    tempfile.tempdir = str(run/'t')  # never probe fallback directories
    require(tempfile.gettempdir() == os.environ['TEMP'], 'REDIRECT', 2)
    src, tests = root/'src', root/'tests'
    sys.path[:0] = [str(src), str(tests)]
    sys.path.append(str(site))
    for directory in (src, tests, root/'scripts'):
        for path in directory.rglob('*.py'):
            compile(path.read_bytes(), str(path), 'exec')
    try:
        import sqlite3
        import tkinter
        import _tkinter
        import zoneinfo
        import pytest
        import tzdata
        import chronicle
        import conftest
        import report_example
    except ImportError as exc:
        reason = {'pytest': 'PYTEST', 'tkinter': 'TK', '_tkinter': 'TK',
                  'tzdata': 'TZDATA', 'sqlite3': 'SQLITE', '_sqlite3': 'SQLITE'}
        raise Stop(reason.get(exc.name, 'IMPORT'), 2) from exc
    for module, path in ((pytest, site/'pytest/__init__.py'), (tzdata, site/'tzdata/__init__.py'),
                         (chronicle, src/'chronicle/__init__.py'), (conftest, tests/'conftest.py'),
                         (report_example, tests/'report_example.py')):
        chain(path.parent)
        identity(path)
        require(Path(module.__file__) == path and path.resolve() == path, 'IMPORT', 2)
    for module in (sqlite3, tkinter, _tkinter):
        require(Path(module.__file__).resolve().is_relative_to(Path(sys.base_prefix)), 'IMPORT', 2)
    require(sqlite3.sqlite_version_info >= (3, 37), 'SQLITE', 2)
    require(version(pytest.__version__)[0] >= 8, 'PYTEST', 2)
    require(tzdata.__version__ == '2026.5', 'TZDATA', 2)
    zoneinfo.reset_tzpath(())
    for key in ('UTC', 'America/Chicago'):
        zoneinfo.ZoneInfo.no_cache(key)
    return pytest, dict(python=list(sys.version_info[:3]), sqlite=version(sqlite3.sqlite_version),
                        pytest=version(pytest.__version__), tzdata=version(tzdata.__version__),
                        tk=version(_tkinter.TK_VERSION), tcl=version(_tkinter.TCL_VERSION))


def child(mode, exe, site, image):
    root = Path(__file__).parent.parent
    run = root.parent
    pytest, versions = runtime(root, run, Path(exe), Path(site), Path(image))
    if mode == 'runtime':
        print(json.dumps(versions))
        return 0
    group = {'g1': 1, 'g2': 2}[mode]
    for path in (run/f'b{group}', run/'l'/f'{mode}.xml'):
        fresh(path)
    with (run/'l'/f'{mode}.events').open('xb', buffering=0) as sink:
        plugin = observer(pytest, group, sink)
        code = int(pytest.main(options(root, run, group), plugins=[plugin]))
        plugin.record('exit', code)
        return code


if __name__ == '__main__':
    try:
        sys.exit(child(*sys.argv[1:]))
    except Stop as exc:
        print(json.dumps({'refusal': exc.reason}))
        raise
