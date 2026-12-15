#!/usr/bin/env python
"""Fill the tables in the notes that come from Excel workbooks.

    python tools/excel.py              update every note (also runs before every render)
    python tools/excel.py <page> ...   update only these notes

A table comes from Excel when it sits in a block like this one:

    ::: {#tbl-name excel="workbook.xlsx" sheet="Sheet1" range="A1:F3"}

    Caption of the table
    :::

The workbook path is relative to the note, and the first row of the range is the header.
Only the table inside the block is replaced. The numbers are the ones Excel last saved,
shown with the decimals or percent format of the cell; other formats are shown as plain numbers.
"""
import datetime, os, re, sys
from decimal import Decimal, ROUND_HALF_UP

from review import ROOT, pages

FENCE = re.compile(r'^\s*(`{3,}|~{3,})')
DIV_OPEN = re.compile(r'^\s*:{3,}\s*[^\s:]')
DIV_CLOSE = re.compile(r'^\s*:{3,}\s*$')
ATTRIBUTE = re.compile(r'([\w-]+)=(?:"([^"]*)"|\'([^\']*)\'|([^\s}"\']+))')
NUMBER_FORMAT = re.compile(r'(#,##)?0(?:\.(0+))?(%)?')
# Maths by the rule Quarto uses, so that prices such as $5 and $6 are not taken for maths.
MATHS = re.compile(r'(\$(?=\S)[^$]+(?<=\S)\$(?!\d))')
ROW_PART = re.compile(MATHS.pattern + r'|\\.|.')


class Problem(Exception):
    pass


def number(value, cell_format):
    """A number as Excel shows it. Rounding to 12 digits first removes noise like 1.0499999999999998."""
    value = Decimal(f'{value:.12g}')
    m = NUMBER_FORMAT.fullmatch(cell_format)
    if not m:
        text = f'{value:f}'
        return text.rstrip('0').rstrip('.') if '.' in text else text
    thousands, decimals, percent = m.groups()
    if percent:
        value *= 100
    value = value.quantize(Decimal(1).scaleb(-len(decimals or '')), ROUND_HALF_UP)
    return f'{value:{"," if thousands else ""}f}' + (percent or '')


def cell_text(cell):
    value = cell.value
    if value is None:
        return ''
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, (int, float)):
        return number(value, cell.number_format)
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        value = value.date()
    text = ' '.join(str(value).split())
    # A | would end the cell, except inside maths, where it must stay as it is.
    return ''.join(p if MATHS.fullmatch(p) else p.replace('|', r'\|') for p in MATHS.split(text))


def read_range(path, sheet, cells, cache):
    """The cells of a range as rows of text."""
    import openpyxl
    from openpyxl.utils import range_boundaries
    if path not in cache:
        if not os.path.isfile(path):
            raise Problem(f'there is no workbook {os.path.relpath(path, ROOT)}')
        try:
            # Loaded twice: once for the saved results, once to see which cells are formulas.
            cache[path] = [openpyxl.load_workbook(path, data_only=d) for d in (True, False)]
        except PermissionError:
            raise Problem(f'{os.path.relpath(path, ROOT)} is locked by another program')
    values, formulas = cache[path]
    if sheet not in values.sheetnames:
        raise Problem(f'{os.path.basename(path)} has no sheet "{sheet}", only: {", ".join(values.sheetnames)}')
    try:
        bounds = range_boundaries(cells)
    except ValueError:
        bounds = (None,)
    if None in bounds:
        raise Problem(f'"{cells}" is not a range such as A1:F3')
    left, top, right, bottom = bounds
    box = dict(min_row=top, max_row=bottom, min_col=left, max_col=right)
    rows = []
    for shown, source in zip(values[sheet].iter_rows(**box), formulas[sheet].iter_rows(**box)):
        for v, f in zip(shown, source):
            if f.data_type == 'f' and v.value is None:
                raise Problem(f'the formula in {sheet}!{f.coordinate} has no saved result; '
                              'open the workbook in Excel and save it')
            if v.data_type == 'e':
                raise Problem(f'{sheet}!{v.coordinate} shows the error {v.value}')
        rows.append([cell_text(c) for c in shown])
    if not any(any(r) for r in rows):
        raise Problem(f'{sheet}!{cells} is empty')
    return rows


def split_row(line):
    """The cells of one table row, without the spacing and escapes an editor may change."""
    cells = ['']
    for p in (m.group() for m in ROW_PART.finditer(line.strip())):
        if p == '|':
            cells.append('')
        else:
            cells[-1] += p
    if cells[0] == '':
        cells = cells[1:]
    if cells and cells[-1] == '':
        cells = cells[:-1]
    return [re.sub(r'\\([^\w\s])', r'\1', c.strip()) for c in cells]


def same(old_lines, rows):
    """Does the table in the note already show these cells?"""
    old = [split_row(l) for l in old_lines]
    if len(old) < 2 or len(old[1]) != len(rows[0]):
        return False
    new = [split_row(l) for l in table(rows)]
    return old[:1] + old[2:] == new[:1] + new[2:]


def table(rows):
    widths = [max(3, *(len(r[i]) for r in rows)) for i in range(len(rows[0]))]
    out = ['| ' + ' | '.join(c.ljust(w) for c, w in zip(r, widths)) + ' |' for r in rows]
    out.insert(1, '|' + '|'.join(':' + '-' * w + ':' for w in widths) + '|')
    return out


def blocks(lines):
    """(first, last, attributes) of every Excel block; first and last are its ::: lines."""
    fence, i = None, 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        if m and fence is None:
            fence = m.group(1)
        elif fence:
            if re.fullmatch(r'\s*%s{%d,}\s*' % (re.escape(fence[0]), len(fence)), lines[i]):
                fence = None
        elif DIV_OPEN.match(lines[i]) and re.search(r'\sexcel=|\{excel=', lines[i]):
            depth, end = 1, i
            while depth:
                end += 1
                if end == len(lines):
                    raise Problem(f'line {i + 1}: the block has no closing :::')
                depth += 1 if DIV_OPEN.match(lines[end]) else -1 if DIV_CLOSE.match(lines[end]) else 0
            yield i, end, {a[0]: a[1] or a[2] or a[3] for a in ATTRIBUTE.findall(lines[i])}
            i = end
        i += 1


def update(path, cache):
    """Refresh the tables of one note. Returns True when the note changed."""
    with open(path, encoding='utf-8', newline='') as f:
        text = f.read()
    if 'excel=' not in text:
        return False
    eol = '\r\n' if '\r\n' in text else '\n'
    raw = text.split('\n')
    lines = [l.rstrip('\r') for l in raw]
    changes = []
    for first, last, attributes in blocks(lines):
        try:
            missing = [k for k in ('excel', 'sheet', 'range') if not attributes.get(k)]
            if missing:
                raise Problem(f'the block needs {" and ".join(missing)}')
            book = os.path.normpath(os.path.join(os.path.dirname(path), attributes['excel']))
            rows = read_range(book, attributes['sheet'], attributes['range'], cache)
            if any(l.lstrip().startswith(('+-', '+=')) for l in lines[first + 1:last]):
                raise Problem('the block holds a grid table; delete it and run this again')
            inside = [n for n in range(first + 1, last) if lines[n].lstrip().startswith('|')]
            if inside and inside[-1] - inside[0] + 1 != len(inside):
                raise Problem('the block holds more than one table')
        except Problem as p:
            raise Problem(f'line {first + 1}: {p}')
        indent = re.match(r'\s*', lines[first]).group()
        new = [indent + l for l in table(rows)]
        if not inside:
            gap = [''] if lines[first + 1].strip() else []
            changes.append((first + 1, first + 1, [''] + new + gap))
        elif not same([lines[n] for n in inside], rows):
            changes.append((inside[0], inside[-1] + 1, new))
    for start, stop, new in reversed(changes):
        raw[start:stop] = [l + eol[:-1] for l in new]
    if changes:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('\n'.join(raw))
    return bool(changes)


def main(args):
    if args and args[0] in ('-h', '--help'):
        sys.exit(__doc__)
    cache, problems, updated = {}, [], 0
    for path in [os.path.abspath(a) for a in args] or pages():
        name = os.path.relpath(path, ROOT).replace('\\', '/')
        try:
            if update(path, cache):
                updated += 1
                print(f'Updated the Excel tables in {name}')
        except Problem as p:
            problems.append(f'{name}, {p}')
    if problems:
        sys.exit('Excel tables not updated:\n  ' + '\n  '.join(problems))
    if not updated:
        print('Excel tables are up to date')


if __name__ == '__main__':
    main(sys.argv[1:])
