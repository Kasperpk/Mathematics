#!/usr/bin/env python
"""Review queue for the study notes.

    python tools/review.py                  rebuild review.qmd (also runs before every render)
    python tools/review.py done <page>      record that you restudied <page> today
    python tools/review.py add <page>       put <page> into the queue

A page is in the queue when its front matter has a `review:` list. Each entry is a date
on which you restudied it. The next date is spaced out further after every review.
"""
import datetime, html, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# days until the next review, after the 1st, 2nd, 3rd ... time you restudied a page
INTERVALS = [2, 7, 16, 35, 75, 150]
TODAY = datetime.date.today()
FM = re.compile(r'\A---\r?\n(.*?)\r?\n---\r?\n', re.S)
REVIEW = re.compile(r'^review:[ \t]*(\[[^\]\n]*\])?[ \t]*\r?\n((?:[ \t]+-[ \t]*\S+[ \t]*\r?\n)*)', re.M)


def pages():
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = sorted(d for d in dn if not d.startswith(('_', '.')))
        for f in sorted(fn):
            if f.endswith('.qmd'):
                yield os.path.join(dp, f)


def front_matter(path):
    text = open(path, encoding='utf-8').read()
    m = FM.match(text)
    return (text, m.group(1) + '\n') if m else (text, None)


def field(fm, key):
    m = re.search(r'^%s:[ \t]*(.+?)[ \t]*$' % key, fm, re.M)
    return m.group(1).strip().strip('"\'') if m else None


def dates(fm):
    m = REVIEW.search(fm)
    if not m:
        return None
    found = re.findall(r'\d{4}-\d{2}-\d{2}', (m.group(1) or '') + m.group(2))
    return sorted(datetime.date.fromisoformat(d) for d in found)


def plain(title):
    return re.sub(r'[*_`]', '', title or '')


def collect():
    rows = []
    for path in pages():
        text, fm = front_matter(path)
        if fm is None:
            continue
        ds = dates(fm)
        if ds is None:
            continue
        rel = os.path.relpath(path, ROOT).replace('\\', '/')
        where = ''
        parent = os.path.dirname(path)
        while len(parent) >= len(ROOT):
            idx = os.path.join(parent, 'index.qmd')
            if os.path.isfile(idx) and os.path.abspath(idx) != os.path.abspath(path):
                _, pfm = front_matter(idx)
                where = plain(field(pfm, 'title')) if pfm else ''
                if where:
                    break
            parent = os.path.dirname(parent)
        due = ds[-1] + datetime.timedelta(days=INTERVALS[min(len(ds), len(INTERVALS)) - 1]) if ds else None
        rows.append({'rel': rel, 'title': plain(field(fm, 'title')) or rel, 'where': where, 'dates': ds, 'due': due,
                     'recall': bool(re.search(r'^#+ Recall questions', text, re.M))})
    return rows


def table(rows, show_due):
    out = ['<table class="table review-table">', '<thead><tr><th>Page</th><th>From</th><th>Restudied</th>'
           + ('<th>Next</th>' if show_due else '') + '<th>When restudied</th></tr></thead>', '<tbody>']
    for r in rows:
        href = r['rel'][:-4] + '.html' + ('#recall-questions' if r['recall'] else '')
        last = (f"{len(r['dates'])}×, last {r['dates'][-1].isoformat()}" if r['dates'] else 'never')
        note = '' if r['recall'] else ' <span class="review-note">no recall questions yet</span>'
        cmd = 'python tools/review.py done ' + r['rel']
        due_attr = f' data-due="{r["due"].isoformat()}"' if r['due'] else ''
        out.append(f'<tr{due_attr}><td><a href="{html.escape(href)}">{html.escape(r["title"])}</a>{note}</td>'
                   f'<td>{html.escape(r["where"])}</td><td>{last}</td>'
                   + (f'<td class="review-when">{r["due"].isoformat()}</td>' if show_due else '')
                   + f'<td><button type="button" class="btn btn-sm btn-outline-secondary review-copy" data-cmd="{html.escape(cmd)}">Copy command</button></td></tr>')
    out += ['</tbody>', '</table>']
    return '\n'.join(out)


SCRIPT = """<script>
document.addEventListener('DOMContentLoaded', function () {
  var today = new Date(); today.setHours(0, 0, 0, 0);
  document.querySelectorAll('tr[data-due]').forEach(function (tr) {
    var p = tr.dataset.due.split('-'), due = new Date(+p[0], p[1] - 1, +p[2]);
    var days = Math.round((due - today) / 86400000), cell = tr.querySelector('.review-when');
    if (!cell) return;
    cell.textContent = days < 0 ? (-days) + (days === -1 ? ' day' : ' days') + ' overdue'
      : days === 0 ? 'today' : 'in ' + days + (days === 1 ? ' day' : ' days');
    if (days <= 0) tr.classList.add('review-due');
  });
  document.querySelectorAll('.review-copy').forEach(function (b) {
    b.addEventListener('click', function () {
      navigator.clipboard.writeText(b.dataset.cmd).then(function () {
        var t = b.textContent; b.textContent = 'Copied'; setTimeout(function () { b.textContent = t; }, 1500);
      });
    });
  });
});
</script>"""


def build():
    rows = collect()
    due = sorted((r for r in rows if r['due'] and r['due'] <= TODAY), key=lambda r: r['due'])
    later = sorted((r for r in rows if r['due'] and r['due'] > TODAY), key=lambda r: r['due'])
    new = [r for r in rows if not r['dates']]
    parts = ['---', 'title: "Review"', 'subtitle: "What to restudy next"', 'number-sections: false', 'toc: false', '---', '',
             '<!-- Generated by tools/review.py before every render. Do not edit this file: changes are overwritten. -->', '',
             f'{len(due)} due, {len(later)} coming up, {len(new)} not started. Queue built on {TODAY.isoformat()}.', '',
             'For each page: answer its recall questions before opening them, then redo one exercise without looking at the old solution. '
             'Afterwards press *Copy command* on that row and run it in the terminal; that records today as a restudy. The next date moves further out each time '
             f'({", ".join(str(i) for i in INTERVALS)} days).', '']
    for title, rs, show_due, empty in (('Due', due, True, 'Nothing is due.'),
                                       ('Coming up', later, True, 'Nothing scheduled yet.'),
                                       ('Not started', new, False, 'Every page in the queue has been restudied at least once.')):
        parts += [f'## {title}', '']
        parts += ['```{=html}', table(rs, show_due), '```', ''] if rs else [empty, '']
    parts += ['```{=html}', SCRIPT, '```', '']
    text = '\n'.join(parts)
    target = os.path.join(ROOT, 'review.qmd')
    old = open(target, encoding='utf-8').read() if os.path.isfile(target) else None
    if old != text:
        open(target, 'w', encoding='utf-8', newline='\n').write(text)
    return rows


def record(arg, add_only=False):
    path = arg if os.path.isabs(arg) else os.path.join(ROOT, arg)
    if not os.path.isfile(path):
        path = os.path.join(os.getcwd(), arg)
    if not os.path.isfile(path):
        sys.exit(f'No such page: {arg}')
    text, fm = front_matter(path)
    if fm is None:
        sys.exit(f'{arg} has no front matter (the block between --- lines at the top).')
    ds = dates(fm)
    if add_only and ds is not None:
        print(f'{arg} is already in the queue.'); return
    ds = ds or []
    if not add_only and TODAY not in ds:
        ds.append(TODAY)
    block = 'review:' + (' []\n' if not ds else '\n' + ''.join(f'  - {d.isoformat()}\n' for d in ds))
    new_fm = REVIEW.sub(lambda m: block, fm, count=1) if REVIEW.search(fm) else fm + block
    open(path, 'w', encoding='utf-8', newline='\n').write(text.replace(fm, new_fm, 1))
    if add_only:
        print(f'Added {arg} to the review queue.')
    else:
        nxt = TODAY + datetime.timedelta(days=INTERVALS[min(len(ds), len(INTERVALS)) - 1])
        print(f'Recorded: {arg} restudied {TODAY.isoformat()} ({len(ds)} time{"s" if len(ds) != 1 else ""}). Next: {nxt.isoformat()}.')


if __name__ == '__main__':
    args = sys.argv[1:]
    if args and args[0] in ('done', 'add'):
        if len(args) < 2:
            sys.exit(__doc__)
        for a in args[1:]:
            record(a, add_only=args[0] == 'add')
    elif args and args[0] in ('-h', '--help'):
        sys.exit(__doc__)
    build()
