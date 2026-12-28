"""Native virtualized weekly surface. All coordinates are local to one canvas."""
import tkinter as tk
from tkinter import font, ttk

from .history_display import duration_text
from .polr_allocation import quarter_text
from .report_text import day_title, escaped
from .weekly import signed

INK, TEAL, BLUE = '#152d42', '#00695c', '#315aa3'
RULE, MUTED = '#d6e1e7', '#4e6375'
STATUS = {'MATCH': 'Matched', 'MISMATCH': 'Mismatch', 'UNKNOWN': 'Unconfirmed',
          'UNAVAILABLE': 'Unavailable', 'NOT_APPLICABLE': 'Comparison difference'}


class WeeklyGrid(ttk.Frame):
    def __init__(self, parent, *, paired, changed):
        super().__init__(parent)
        self.paired, self.changed = paired, changed
        self._reset()
        self.review = tk.BooleanVar(self, False)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self.heading = ttk.Frame(self)
        self.heading.grid(row=0, column=0, sticky='ew', pady=(3, 2))
        self.heading.columnconfigure(1, weight=1)
        self.previous = ttk.Button(self.heading, width=8, text='Previous', command=lambda: self.move(-1))
        self.next = ttk.Button(self.heading, width=5, text='Next', command=lambda: self.move(1))
        self.title = ttk.Label(self.heading, foreground=INK, font='TkHeadingFont')
        self.suggested = ttk.Label(self.heading, foreground=TEAL, font='TkHeadingFont')
        self.actual = ttk.Label(self.heading, foreground=BLUE, font='TkHeadingFont')
        for i, w in enumerate((self.previous, self.title, self.next, self.suggested, self.actual)):
            w.grid(row=0, column=i, padx=5, sticky='w')
        bar = self.toolbar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky='ew', pady=(1, 4))
        self.expand = ttk.Button(bar, text='Expand all', command=lambda: self.expand_all(True))
        self.collapse = ttk.Button(bar, text='Collapse all', command=lambda: self.expand_all(False))
        self.expand.pack(side='left')
        self.collapse.pack(side='left', padx=3)
        self.legend = ttk.Label(bar, foreground=MUTED)
        if paired:
            self.toggle = ttk.Checkbutton(bar, text='Needs review', variable=self.review, command=self.filter)
            self.toggle.pack(side='right', padx=4)
        self.legend.pack(side='left', padx=4)
        body = ttk.Frame(self)
        body.grid(row=2, column=0, sticky='nsew')
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.canvas = c = tk.Canvas(body, width=1, height=1, background='white', takefocus=True,
                                    highlightthickness=2, highlightcolor=BLUE, highlightbackground=RULE)
        c.grid(row=0, column=0, sticky='nsew')
        self.vertical = ttk.Scrollbar(body, orient='vertical', command=self.scroll)
        self.vertical.grid(row=0, column=1, sticky='ns')
        self.horizontal = ttk.Scrollbar(body, orient='horizontal', command=self.pan_cells)
        self.horizontal.grid(row=1, column=0, sticky='ew')
        self.names = ttk.Scrollbar(body, orient='horizontal', command=self.pan_names)
        self.names.grid(row=2, column=0, sticky='ew')
        self.names.grid_remove()
        self.detail = ttk.Label(self, foreground=INK, anchor='w', width=1)
        self.detail.grid(row=3, column=0, sticky='ew', padx=4, pady=3)
        self.bold = font.Font(self, family='Arial', size=10, weight='bold')
        self.normal = font.Font(self, family='Arial', size=10)
        self.small = font.Font(self, family='Arial', size=9, weight='bold')
        self.heading.grid_remove()
        self.toolbar.grid_remove()
        self.bind('<Configure>', self._wrap)
        c.bind('<Configure>', self.draw)
        c.bind('<Button-1>', self.click)
        c.bind('<Key>', self.key)
        for event in ('<FocusIn>', '<FocusOut>'):
            c.bind(event, self.draw)
        for event, step in (('<Button-4>', -1), ('<Button-5>', 1)):
            c.bind(event, lambda e, n=step: self.scroll('scroll', n, 'units'))
        c.bind('<MouseWheel>', lambda e: self.scroll('scroll', -1 if e.delta > 0 else 1, 'units'))

    def _reset(self):
        self.laid_out = False
        self.pages = self.rows = ()
        self.selection = self.page = self.cursor = None
        self.collapsed = set()
        self.by_id, self.positions, self.names_by_key, self._metrics = {}, {}, {}, {}
        self.offset = self.pan = self.name_pan = self.index = self.day = 0
        self.name_extent = self.min_lane = self.bottom = self.viewport = 0
        self.header, self.row_height, self.capacity = 42, 30, 1
        self.left = self.col = 1

    def _wrap(self, event=None):
        # Reserve control widths first so fonts and multi-week titles can wrap.
        width = self.winfo_width()
        if width < 200:
            return
        actions = [self.expand, self.collapse]
        if self.paired:
            actions.append(self.toggle)
        fixed = [self.suggested, self.actual]
        if len(self.pages) > 1:
            fixed.extend((self.previous, self.next))
        self.legend.configure(wraplength=max(100, width-30-sum(b.winfo_reqwidth() for b in actions)))
        self.title.configure(wraplength=max(110, width-52-sum(b.winfo_reqwidth() for b in fixed)))
        self.detail.configure(wraplength=width-10)

    @property
    def selected(self):
        if not self.selection or not self.selection[1]:
            return None
        task, date = self.selection
        if task not in self.by_id or date not in self.page.dates:
            return None
        return self.by_id[task].days[self.page.dates.index(date)]

    def visible_day(self):
        day = self.selected
        if not self.laid_out or not day or not day.populated:
            return None
        row = self.positions['task', day.task_id] - self.offset
        x = self.page.dates.index(day.date)*self.col - self.pan
        if 0 <= row*self.row_height < self.bottom-self.header and -self.col < x < self.viewport:
            return day
        return None

    def position(self):
        if not self.pages:
            return None
        return dict(start=self.page.dates[0], collapsed=self.collapsed.copy(), selection=self.selection,
                    day=self.day, offset=self.offset, pan=self.pan, name_pan=self.name_pan,
                    top=self.rows[self.offset].key if self.rows and self.offset < len(self.rows) else None)

    def install(self, pages, position=None, *, switching=False):
        self._reset()
        try:
            self._install(pages, position, switching)
        except Exception:
            self.clear()
            raise

    def _install(self, pages, position, switching):
        if not pages:
            raise ValueError('Missing weekly pages')
        self.pages = pages
        if not position:
            self.review.set(False)
        else:
            self.selection = position['selection']
            date = (self.selection and self.selection[1]) or position['start']
            self.index = next((i for i, p in enumerate(pages) if date in p.dates), 0)
            self.collapsed = position['collapsed'].copy()
            self.pan, self.name_pan, self.offset = position['pan'], position['name_pan'], position['offset']
            self.day = position['day']
            if switching and self.selection and self.review.get():
                page = pages[self.index]
                if any(r.amount and r.key[1] == self.selection[0] for r in page.rows) and not any(
                        r.amount and r.key[1] == self.selection[0] for r in page.filtered().rows):
                    self.review.set(False)
        self.heading.grid()
        self.toolbar.grid()
        self.filter(top=position and position['top'])

    def clear(self):
        self._reset()
        self.review.set(False)
        self.names.grid_remove()
        for bar in (self.names, self.vertical, self.horizontal):
            bar.set(0, 1)
        self.heading.grid_remove()
        self.toolbar.grid_remove()
        self.detail.configure(text='')
        self.draw()

    def move(self, delta):
        if 0 <= self.index + delta < len(self.pages):
            self.index += delta
            self.selection = self.cursor = None
            self.offset = self.pan = self.day = 0
            self.filter()

    def filter(self, *, top=None):
        if not self.pages:
            return
        full = self.pages[self.index]
        filtered = self.review.get()
        page = self.page = full.filtered() if filtered else full
        many = len(self.pages) > 1
        for b, enabled in ((self.previous, self.index > 0), (self.next, self.index+1 < len(self.pages))):
            b.grid() if many else b.grid_remove()
            b.configure(state='normal' if enabled else 'disabled')
        dates = f'{page.dates[0]} – {page.dates[-1]}'
        part = 'Partial' if full.partial else 'Week'
        count = f'  {self.index+1}/{len(self.pages)}' if many else ''
        self.title.configure(text=f'{part}{count}    {dates}')
        self.suggested.configure(text=f'Suggested POL-R   {quarter_text(full.amount.quarters)} h')
        self.actual.configure(text='Actual   ' + duration_text(full.amount.actual_us))
        stats = full.counts()
        legend = 'Blank = no work      0.00 = worked, no quarter allocated'
        self.hint = 'Select a task to highlight the week.   ↑ ↓ tasks    ← → day    Enter select    Space expand / collapse'
        self.empty = 'No work in this period.'
        if self.paired:
            legend = (f"S  Suggested (h)    A  Actual (h:mm)     ◆ {stats['MISMATCH']} mismatches"
                      f"    ○ {stats['UNKNOWN']} unconfirmed")
            if stats['UNAVAILABLE']:
                self.hint = 'Unavailable coverage (!) — refresh required.'
            elif full.differences:
                self.hint = f'{full.differences} comparison differences (≠). Inspect the marked days.'
            elif not full.rows:
                self.hint = 'No activity.'
            elif stats['UNKNOWN'] or stats['MISMATCH']:
                self.hint = 'Select either figure for a day to inspect the confirmation.'
            else:
                self.hint = 'Nothing outstanding in this partial view.' if page.partial else 'Fully reconciled.'
            self.empty = self.hint if full.rows else 'No activity.'
        if page.partial:
            self.hint = '— Outside range. In-range totals only.  ' + self.hint
        if page.provisional:
            self.title.configure(text=self.title.cget('text') + '  · Provisional')
        self.legend.configure(text=legend)
        self._wrap()
        self._measure()
        self._visible(top)

    def _measure(self):
        self._metrics.clear()
        self.name_extent = 0
        self.names_by_key = {}
        self.min_lane = self.bold.measure('0.00') + 4
        for row in self.page.rows:
            x = (48 if row.key[0] == 'project' else 32) + 13*row.label.depth
            face = self.bold if row.branch or not row.amount else self.normal
            text = escaped(row.label.text)
            self.names_by_key[row.key] = text, face
            self.name_extent = max(self.name_extent, x + face.measure(text))
            for v in (*row.days, row.amount):
                if v:
                    self._measure_amount(v)
        for v in (*self.page.daily, self.page.amount):
            if v:
                self._measure_amount(v)

    def _measure_amount(self, value):
        text = quarter_text(value.quarters), duration_text(value.actual_us)
        if text not in self._metrics:
            self._metrics[text] = max(self.bold.measure(text[0]), self.normal.measure(text[1])) + 4
        self.min_lane = max(self.min_lane, self._metrics[text])

    def _visible(self, top=None):
        self.rows = []
        depth = None
        for r in self.page.rows:
            if depth is not None and r.label.depth > depth:
                continue
            self.rows.append(r)
            depth = r.label.depth if r.key in self.collapsed else None
        self.by_id = {r.key[1]: r for r in self.rows if r.amount}
        self.positions = {r.key: i for i, r in enumerate(self.rows)}
        self.offset = self.positions.get(top, self.offset)
        if self.selection:
            task, day = self.selection
            row = self.by_id.get(task)
            if not row:
                self.selection = None
            else:
                self.cursor = row.key
                if day in self.page.dates:
                    self.day = self.page.dates.index(day)
                if day and (day not in self.page.dates or not row.days[self.day] or not row.days[self.day].populated):
                    self.selection = (task, None)
        if self.cursor not in self.positions:
            self.cursor = None
        self._update(ensure=True)

    def _update(self, ensure=False):
        if ensure and self.cursor in self.positions:
            index = self.positions[self.cursor]
            self.offset = max(index-self.capacity+1, min(index, self.offset))
        text = self.hint
        if self.selection:
            label = self.names_by_key[self.by_id[self.selection[0]].key][0]
            if len(label) > 24:
                label = label[:22] + '…'
            d = self.selected
            if d and self.paired:
                confirmed = 'Unknown' if d.confirmed is None else quarter_text(d.confirmed)
                text = (f'{label}  ·  {day_title(d.date)}    {STATUS[d.status]}    Suggested {quarter_text(d.quarters)}'
                        f'    Actual {duration_text(d.actual_us)}    Confirmed {confirmed}    Gap {signed(d.gap)}')
            elif d:
                text = f'{label}    {d.date}    Suggested {quarter_text(d.quarters)}    Actual {duration_text(d.actual_us)}'
        self.detail.configure(text=text)
        self.draw()
        self.changed()

    def expand_all(self, expand):
        if not self.laid_out:
            return
        self.collapsed = set() if expand else {r.key for p in self.pages for r in p.rows if r.branch}
        self._visible()

    def _disclose(self, row):
        self.collapsed.symmetric_difference_update({row.key})
        self._visible()

    def click(self, event):
        if not self.laid_out:
            return
        self.canvas.focus_set()
        i = self.offset + (event.y-self.header)//self.row_height
        self.selection = self.cursor = None
        if not (self.header <= event.y < self.bottom and 0 <= i < len(self.rows)):
            self._update()
            return
        row = self.rows[i]
        self.cursor = row.key
        if event.x < self.left and row.branch and (
                not row.amount or event.x + self.name_pan < 24 + row.label.depth*13):
            self._disclose(row)
            return
        if row.amount:
            col = (event.x-self.left+self.pan)//self.col if event.x >= self.left else -1
            self._pick(row, col)
        self._update(ensure=True)

    def _pick(self, row, col):
        day = None
        if 0 <= col < 7:
            self.day = col
            if row.days[col] and row.days[col].populated:
                day = row.days[col].date
        self.selection = (row.key[1], day)

    def key(self, event):
        if not self.laid_out:
            return
        k = event.keysym
        index = self.positions.get(self.cursor, -1)
        if k in ('Up', 'Down'):
            step = 1 if k == 'Down' else -1
            if index == -1 and step == -1:
                index = len(self.rows)
            for i in range(index + step, len(self.rows) if step > 0 else -1, step):
                row = self.rows[i]
                if row.amount or event.state & 1 or (row.branch and row.key in self.collapsed):
                    self.cursor = row.key
                    self.selection = (row.key[1], None) if row.amount else None
                    break
        elif index >= 0 and k in ('space', 'Return') and self.rows[index].branch and (
                k == 'space' or not self.rows[index].amount):
            self._disclose(self.rows[index])
            return 'break'
        elif index >= 0 and self.rows[index].amount and k in ('Left', 'Right', 'Return'):
            if k == 'Return':
                self._pick(self.rows[index], self.day)
            else:
                self.day = max(0, min(6, self.day + (1 if k == 'Right' else -1)))
                self.selection = (self.cursor[1], None)
            self.pan = max((self.day+1)*self.col-self.viewport, min(self.pan, self.day*self.col))
        else:
            return
        self._update(ensure=True)
        return 'break'

    @staticmethod
    def _scroll(args, pos, size, visible, unit=1):
        if args[0] == 'moveto':
            return round(float(args[1])*size)
        return pos + int(args[1])*(visible if args[2] == 'pages' else unit)

    def scroll(self, *args):
        if not self.laid_out:
            return
        self.offset = self._scroll(args, self.offset, len(self.rows), self.capacity)
        self.draw()
        self.changed()

    def pan_cells(self, *args):
        if self.laid_out:
            self.pan = self._scroll(args, self.pan, 8*self.col, self.viewport, 16)
            self.draw()
            self.changed()

    def pan_names(self, *args):
        if not self.laid_out:
            return
        self.name_pan = self._scroll(args, self.name_pan, self.name_extent, self.left, 16)
        self.draw()

    @staticmethod
    def _limit(bar, pos, size, visible):
        pos = max(0, min(pos, size-visible))
        bar.set(pos/max(1, size), min(1, (pos+visible)/max(1, size)))
        return pos

    def draw(self, event=None):
        self.laid_out = False
        c = self.canvas
        c.delete('all')
        w, h = c.winfo_width()-2, c.winfo_height()-2
        if w < 20 or h < 20:
            return
        if not self.pages:
            c.create_text(w//2, h//2, fill=MUTED, text='Choose a period and select Preview.' if not self.paired
                          else 'Current reconciliation unavailable.')
            return
        needed = self.min_lane * (16 if self.paired else 8)
        self.left = max(160, min(285, w//4, w-needed))
        self.viewport = w-self.left
        self.col = max(self.min_lane * (2 if self.paired else 1), self.viewport//8, self.bold.measure('Wed 00')+5)
        self.pan = self._limit(self.horizontal, self.pan, 8*self.col, self.viewport)
        self.name_pan = self._limit(self.names, self.name_pan, self.name_extent, self.left)
        if self.name_extent > self.left:
            self.names.grid()
        else:
            self.names.grid_remove()
        height = self.bold.metrics('linespace')
        self.header = max(40, 2*height+10) if self.paired else max(34, height+14)
        self.bottom = h-max(30, height+12)
        self.row_height = max(height+6, min(37, (self.bottom-self.header)//10))
        self.capacity = max(1, (self.bottom-self.header)//self.row_height)
        self.offset = self._limit(self.vertical, self.offset, len(self.rows), self.capacity)
        for i in range(self.offset, min(len(self.rows), self.offset+self.capacity+1)):
            y = self.header+(i-self.offset)*self.row_height
            self._paint(y, y+self.row_height, self.rows[i])
        if not self.rows:
            c.create_text(w//2, h//2, fill=MUTED, text=self.empty)
        self._paint(1, self.header, header=True)
        self._paint(self.bottom, h, footer=True)
        self.laid_out = self.bottom > self.header and self.viewport > 0

    def _paint(self, y, end, row=None, *, header=False, footer=False):
        c, page = self.canvas, self.page
        center = (y+end)//2
        chosen = bool(row and row.amount and self.selection and self.selection[0] == row.key[1])
        branch = row and not row.amount
        base = '#e9f0f4' if header or footer else '#e8eff3' if branch and not row.label.depth else (
            '#f3f7fa' if branch else '#e4f5ef' if chosen else 'white')
        c.create_rectangle(0, y, c.winfo_width(), end, fill=base, outline=RULE)
        for i in range(8):
            x = self.left + i*self.col - self.pan
            if x + self.col <= self.left or x > c.winfo_width():
                continue
            outside = i < 7 and not page.included[i]
            if header:
                title = day_title(page.dates[i]) if i < 7 else ('Range' if page.partial else 'Week')
                c.create_text(x+self.col//2, (y+center)//2+1 if self.paired else center,
                              text=title, fill=INK, font=self.bold, tags='date')
            v = None
            if not header and not branch:
                v = ((page.daily if footer else row.days)[i] if i < 7 else
                     page.amount if footer else row.amount)
            populated = v and (i == 7 or v.actual_us or v.quarters
                               or not footer and v.populated)
            for lane in range(2 if self.paired else 1):
                left = x + (self.col//2 if lane else 0)
                right = x + (self.col//2 if self.paired and not lane else self.col)
                color = BLUE if lane else TEAL
                fill = base
                if not branch and (self.paired or footer or i == 7):
                    fill = ('#e0eaff' if lane else '#d4f2e7') if chosen or footer or i == 7 else (
                        '#f1f5ff' if lane else '#eef9f5')
                if outside:
                    fill = '#dce3e9'
                top = center if header and self.paired else y
                if not header or self.paired:
                    c.create_rectangle(left, top, right, end, fill=fill, outline=RULE)
                if header and self.paired:
                    c.create_text((left+right)//2, (top+end)//2, text='A' if lane else 'S',
                                  font=self.small, fill=color)
                if not header and not branch and (outside or populated):
                    text = '—' if outside else duration_text(v.actual_us) if lane else quarter_text(v.quarters)
                    c.create_text((left+right)//2, center, text=text, font=self.normal if lane else self.bold,
                                  fill=MUTED if outside else color)
            c.create_line(x, y, x, end, fill='#c6d5dd')
            if self.paired and row and i < 7 and populated:
                if v.status == 'MISMATCH':
                    c.create_polygon(x+5,y+1,x+9,y+5,x+5,y+9,x+1,y+5,fill='#bc4614',tags='mismatch')
                elif v.status == 'UNKNOWN':
                    c.create_oval(x+2,y+2,x+8,y+8,outline='#7950a8',width=2,tags='unknown')
                elif v.status == 'UNAVAILABLE':
                    c.create_text(x+5, y+6, text='!', fill='#bc4614', font=self.bold)
                if v.flags:
                    c.create_text(x+self.col-7, y+6, text='≠', fill='#bc4614', font=self.bold)
            if chosen and i == self.day and (self.selection[1] or c.focus_get() is c):
                c.create_rectangle(x+1, y+1, x+self.col-1, end-1, outline=TEAL, width=2)
        c.create_rectangle(0, y, self.left, end, fill=base, outline=RULE)
        if row:
            x = 8 + row.label.depth*13-self.name_pan
            if row.branch:
                if row.key in self.collapsed:
                    c.create_polygon(x,center-5,x+7,center,x,center+5,fill=INK)
                else:
                    c.create_polygon(x,center-3,x+10,center-3,x+5,center+4,fill=INK)
            label, face = self.names_by_key[row.key]
            x += 16
            if row.key[0] == 'project':
                c.create_rectangle(x,center-6,x+6,center,fill='#87adbe',outline='')
                c.create_rectangle(x,center-4,x+12,center+5,fill='#87adbe',outline='#477080')
                x += 18
            # Slice only the visible span of a long name, without painting into Monday.
            space = self.left-x-4
            if space > 0:
                if face.measure(label) > space:
                    lo, hi = 0, len(label)
                    while lo < hi:
                        mid = (lo+hi+1)//2
                        if face.measure(label[:mid]+'…') <= space:
                            lo = mid
                        else:
                            hi = mid-1
                    label = label[:lo]+'…' if space >= face.measure('…') else ''
                c.create_text(x, center, text=label, anchor='w', fill=TEAL if chosen else INK, font=face)
            if chosen:
                c.create_rectangle(1, y, c.winfo_width()-2, end, outline='#70ae9b')
                c.create_rectangle(2, y, 6, end, fill=TEAL, outline='')
            if self.cursor == row.key and c.focus_get() is c:
                c.create_rectangle(3, y+2, self.left-2, end-2, outline=BLUE, dash=(3, 2))
        else:
            title = 'Projects and tasks' if header else ('Review tasks' if self.review.get() else 'Week') + (
                ' · in range' if page.partial else ' total')
            c.create_text(10, center, text=title, anchor='w', font=self.bold, fill=INK)
