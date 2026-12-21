"""Offline SKU matrix validation. No browser or marketplace network access."""
import argparse
import json
from pathlib import Path

PLATFORMS = {'taobao', 'tmall', '1688'}
STATES = {'in_stock', 'out_of_stock', 'unknown'}


def names(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise ValueError('Expected 1–100 variant names')
    if any(not isinstance(v, str) or not v.strip() or len(v) > 200 or v != v.strip() for v in values):
        raise ValueError('Invalid variant name')
    if len(set(values)) != len(values):
        raise ValueError('Duplicate variant')
    return values


def analyze(products):
    if not isinstance(products, list) or not 1 <= len(products) <= 100:
        raise ValueError('Expected 1–100 products')
    result = []
    seen = set()
    cells = 0
    for p in products:
        if not isinstance(p, dict) or set(p) != {'platform', 'product_id', 'colors', 'sizes', 'observations'}:
            raise ValueError('Invalid product fields')
        platform, pid = p['platform'], p['product_id']
        if not isinstance(platform, str) or platform not in PLATFORMS or not isinstance(pid, str) or not pid.strip() or len(pid) > 200:
            raise ValueError('Invalid product identity')
        key = (platform, pid)
        if key in seen:
            raise ValueError('Duplicate product')
        seen.add(key)
        colors, sizes = names(p['colors']), names(p['sizes'])
        cells += len(colors) * len(sizes)
        if cells > 100000:
            raise ValueError('Batch exceeds 100000 combinations')
        observations = p['observations']
        if not isinstance(observations, list) or len(observations) > 20000:
            raise ValueError('Invalid observations')
        matrix = {}
        for o in observations:
            if not isinstance(o, dict) or set(o) != {'color', 'size', 'state'}:
                raise ValueError('Invalid observation')
            c, s, state = o['color'], o['size'], o['state']
            if c not in colors or s not in sizes or not isinstance(state, str) or state not in STATES:
                raise ValueError('Invalid observation value')
            if (c, s) in matrix and matrix[c, s] != state:
                matrix[c, s] = 'unknown'  # conflicting evidence remains uncertain
            else:
                matrix[c, s] = state
        for c in colors:
            states = {s: matrix.get((c, s), 'unknown') for s in sizes}
            eligible = all(v == 'in_stock' for v in states.values())
            result.append({'platform': platform, 'product_id': pid, 'color': c,
                           'eligible': eligible, 'sizes': states})
    return result


def export_xlsx(rows, output):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    output = Path(output)
    if output.suffix.lower() != '.xlsx':
        raise ValueError('Expected .xlsx output')
    wb = Workbook()
    summary = wb.active
    summary.title = '颜色筛选'
    detail = wb.create_sheet('库存明细')
    def append(sheet, values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'  # never interpret supplier text as a formula
    append(summary, ['平台', '商品ID', '颜色', '全部尺寸有货', '缺货数', '未知数'])
    append(detail, ['平台', '商品ID', '颜色', '尺寸', '库存状态'])
    for r in rows:
        states = r['sizes']
        prefix = [r['platform'], r['product_id'], r['color']]
        append(summary, prefix + [r['eligible'], sum(v == 'out_of_stock' for v in states.values()), sum(v == 'unknown' for v in states.values())])
        for s, state in states.items():
            append(detail, prefix + [s, state])
    for sheet in (summary, detail):
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='173B5B')
        for col in sheet.columns:
            sheet.column_dimensions[col[0].column_letter].width = 24
    with output.open('xb') as f:
        wb.save(f)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    if args.input.stat().st_size > 10_000_000:
        raise ValueError('Input too large')
    rows = analyze(json.loads(args.input.read_text(encoding='utf-8-sig')))
    export_xlsx(rows, args.output)
    print(json.dumps({'colors': len(rows), 'eligible': sum(r['eligible'] for r in rows)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
