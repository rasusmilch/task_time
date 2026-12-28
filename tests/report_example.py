"""Independent Chicago acceptance week. All writes use real schema-5 requests."""
from datetime import datetime
from chronicle.timekeeping import load_zone, to_us
from conftest import uid

MINUTES = {
    'Schematic': (68, 67, 0, 45, 60, 0, 0),
    'PCB layout': (3, 0, 0, 3, 0, 0, 0),
    'Debug': (0, 45, 0, 0, 0, 0, 0),
    'Wiring': (0, 90, 0, 135, 30, 0, 0),
    'Bench test': (135, 150, 0, 104, 31, 0, 0),
}
QUARTERS = {
    'Schematic': (5, 4, 0, 3, 4, 0, 0),
    'PCB layout': (1, 0, 0, 0, 0, 0, 0),
    'Debug': (0, 3, 0, 0, 0, 0, 0),
    'Wiring': (0, 6, 0, 9, 2, 0, 0),
    'Bench test': (9, 10, 0, 7, 2, 0, 0),
}


def stamp(day, clock):
    return to_us(datetime.fromisoformat(f'2026-10-{day}T{clock}').replace(tzinfo=load_zone('America/Chicago')))


CUTOFF = stamp(25, '17:30')


def example(h):
    h.now = stamp(12, '07:00')
    h.send('set_week_start', expected_week_start=6, week_start=0)
    controls = h.project(name='Controls')
    drive = h.project(controls, 'Motor drive')
    design = h.task(drive, name='Design review')
    schematic = h.task(drive, design, 'Schematic')
    pcb = h.task(drive, design, 'PCB layout')
    debug = h.task(controls, name='Debug')
    assembly = h.project(h.project(name='Test fixture'), 'Assembly')
    wiring = h.task(assembly, name='Wiring')
    bench = h.task(assembly, name='Bench test')
    h.task(h.project(name='Idle'), name='Never used')
    h.dated(h.task(h.project(name='Past'), name='Last week only'), day='2026-10-15')

    def at(day, clock, op, **args):
        h.now = stamp(day, clock) - 1_000_000
        h.send(op, **args)

    def timer(day, task, start, stop, *, correct=False):
        key = uid()
        at(day, start, 'start_timer', entry_id=key, task_id=task, expected_task_version=1)
        if correct:
            at(day, '09:12', 'correct_active_start', entry_id=key, expected_version=1,
               date_text='2026-10-22', time_text='09:00', occurrence=None,
               comment='Started the timer five minutes late.')
        at(day, stop, 'stop_timer', entry_id=key, expected_version=2 if correct else 1)

    def dated(day, task, clock, duration, comment):
        key = uid()
        at(day, clock, 'add_date_only_work', task_id=task, entry_id=key, work_date=f'2026-10-{day}',
           duration_text=duration, comment=comment)
        return key

    def manual(day, start, end, when, note):
        args = dict(task_id=wiring, entry_id=uid(), start_date=f'2026-10-{day}', end_date=f'2026-10-{day}',
                    start_time=start, end_time=end, start_occurrence=None, end_occurrence=None, comment=note)
        at(day, when, 'add_timed_work', **args)
        return args

    timer(19, schematic, '08:00', '09:08')
    timer(19, bench, '09:30', '10:45')
    timer(19, bench, '13:00', '14:00')
    dated(19, pcb, '16:40', '0:03', 'Checked connector clearance.')
    timer(20, schematic, '08:00', '09:07')
    timer(20, debug, '09:15', '10:00')
    args = manual(20, '10:15', '12:00', '12:10', 'Wired the fixture harness.')
    timer(20, bench, '13:00', '15:30')
    args.update(end_time='11:45', expected_revision=1, comment='Bench log shows wiring ended at 11:45.')
    at(20, '16:05', 'edit_closed_timed_work', **args)
    timer(22, schematic, '08:00', '08:45')
    timer(22, wiring, '09:05', '11:15', correct=True)
    timer(22, bench, '13:00', '14:44')
    dated(22, pcb, '15:30', '0:03', 'Reviewed the revised footprint.')
    timer(23, schematic, '08:00', '09:00')
    manual(23, '09:10', '09:40', '09:45', 'Replaced two crimps.')
    timer(23, bench, '10:00', '10:31')
    duplicate = dated(23, wiring, '15:25', '0:30', 'Replaced two crimps.')
    at(23, '15:31', 'delete_work_entry', task_id=wiring, entry_id=duplicate, expected_revision=1,
       comment='Duplicate of the 09:10 wiring entry.')
    keys = dict(zip(MINUTES, (schematic, pcb, debug, wiring, bench)))
    cells = []
    for name, key in keys.items():
        for i, amount in enumerate(MINUTES[name]):
            if (not amount and not (name == 'Debug' and i in (0, 4))) or (
                    name in ('Schematic', 'PCB layout') and i == 3):
                continue
            q = {('Bench test', 1): 9, ('Debug', 4): 2}.get((name, i), QUARTERS[name][i])
            cells.append(dict(task_id=key, work_date=f'2026-10-{19+i}', prior_batch_id=None,
                              prior_quarters=None, confirmed_quarters=q))
    at(25, '17:20', 'confirm_polr_absolute', batch_id=uid(), mode='manual', source_export_id=None,
       source_metadata=None, reviewed_rows=[], selected_keys=[], acknowledgements=[],
       manual_cells=sorted(cells, key=lambda c: (c['task_id'], c['work_date'])))
    h.now = CUTOFF
    return keys
