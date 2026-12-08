import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import rectpack.maxrects as maxrects
import os
from collections import Counter, defaultdict
from matplotlib.backends.backend_pdf import PdfPages

# ====================== НАСТРОЙКИ ======================
KERF = 3.0
MAX_ROTATE_DIM = 1500
OUTPUT_DIR = "nesting_results"
os.makedirs(OUTPUT_DIR, exist_ok=True)
NO_ROTATE_COLORS = ['9006', '9007']

maxrects_algorithms = [
    maxrects.MaxRectsBssf,
    maxrects.MaxRectsBaf,
    maxrects.MaxRectsBlsf,
]
# =====================================================

def clean_dim(val):
    if isinstance(val, str):
        return float(val.replace(' mm', '').replace(',', '.').strip())
    return float(val) if pd.notna(val) else 0.0


# ====================== ЗАГРУЗКА ДАННЫХ ======================
items_df = pd.read_csv('cnc-items.csv')
stock_df = pd.read_csv('cnc-stock.csv')

for col in ['Length', 'Width']:
    items_df[col] = items_df[col].apply(clean_dim)
    stock_df[col] = stock_df[col].apply(clean_dim)

stock_df['Qty'] = stock_df['Qty'].astype(int)


def can_rotate_func(row):
    material = str(row.get('Material', '')).upper()
    if any(code in material for code in NO_ROTATE_COLORS):
        return False
    return max(row['Length'], row['Width']) <= MAX_ROTATE_DIM


items_df['can_rotate'] = items_df.apply(can_rotate_func, axis=1)

# Разворачиваем все детали
all_parts = []
for _, row in items_df.iterrows():
    for _ in range(int(row['Qty'])):
        all_parts.append({
            'id': row['Description'],
            'l': row['Length'],
            'w': row['Width'],
            'area': row['Length'] * row['Width'],
            'can_rotate': row['can_rotate']
        })

all_parts.sort(key=lambda x: x['area'], reverse=True)
total_parts_count = len(all_parts)


# ====================== УПАКОВКА ======================
def pack_sheet(parts, indices, sheet_l, sheet_w, pack_algo_class):
    """Pack one sheet, placing each part at most once.

    Same strategy as rectpack's Global packer (always place the remaining part
    with the best fit next), but rotation is decided per part: grain-locked
    parts are only tried as-is, rotatable parts in both orientations.
    rectpack itself only supports rotation on/off for the whole sheet.
    """
    sheet = pack_algo_class(sheet_l, sheet_w, rot=False)
    remaining = list(indices)

    while remaining:
        best = None
        for idx in remaining:
            p = parts[idx]
            orientations = [(p['l'], p['w'])]
            if p['can_rotate'] and p['l'] != p['w']:
                orientations.append((p['w'], p['l']))
            for w, h in orientations:
                fit = sheet.fitness(w, h)
                if fit is not None and (best is None or fit < best[0]):
                    best = (fit, idx, w, h)
        if best is None:
            break
        _, idx, w, h = best
        sheet.add_rect(w, h, rid=idx)
        remaining.remove(idx)

    # Same tuple shape as rectpack's rect_list(): (bin, x, y, w, h, rid)
    return [(0, r.x, r.y, r.width, r.height, r.rid) for r in sheet.rectangles]


def try_pack_with_algo(parts, stock_df, pack_algo_class, kerf=KERF):
    available_stock = stock_df.copy()
    remaining_indices = list(range(len(parts)))
    results = []
    placed_rects_info = []

    while remaining_indices:
        best = None
        best_eff = -1.0

        for _, s_row in available_stock[available_stock['Qty'] > 0].iterrows():
            rect_list = pack_sheet(parts, remaining_indices,
                                   s_row['Length'] - kerf, s_row['Width'] - kerf,
                                   pack_algo_class)
            if not rect_list:
                continue

            used_idx = {r[5] for r in rect_list}
            used_area = sum(parts[i]['area'] for i in used_idx)
            eff = used_area / (s_row['Length'] * s_row['Width'])

            if eff > best_eff:
                best_eff = eff
                best = {
                    'rect_list': rect_list,
                    'eff': eff,
                    'sheet_l': s_row['Length'],
                    'sheet_w': s_row['Width'],
                    'desc': s_row['Description'],
                    'used_idx': used_idx
                }

        if not best:
            break

        available_stock.loc[available_stock['Description'] == best['desc'], 'Qty'] -= 1

        part_names = [parts[i]['id'] for i in best['used_idx']]
        part_counter = Counter(part_names)
        parts_str = "; ".join(f"{name} ({cnt})" for name, cnt in sorted(part_counter.items()))

        results.append({
            'Used PL': best['desc'],
            'Stock Length': int(best['sheet_l']),
            'Stock Width': int(best['sheet_w']),
            'Efficiency %': round(best['eff'] * 100, 2),
            'Items Count': len(best['used_idx']),
            'Parts': parts_str
        })

        placed_rects_info.append((best['rect_list'], best['sheet_l'], best['sheet_w'],
                                  best['eff'], best['desc']))

        remaining_indices = [i for i in remaining_indices if i not in best['used_idx']]

    remaining_parts = [parts[i] for i in remaining_indices]
    return {
        'results': results,
        'placed_rects': placed_rects_info,
        'remaining_parts': remaining_parts
    }


# ====================== ЗАПУСК ======================
print("Запуск оптимизации...\n")

best_solution = None
best_avg_eff = -1.0

for algo_class in maxrects_algorithms:
    print(f"Тестируем → {algo_class.__name__}")
    solution = try_pack_with_algo(all_parts, stock_df, algo_class)
    num_sheets = len(solution['placed_rects'])
    print(f"  Листов: {num_sheets}")

    if num_sheets > 0:
        effs = [r['Efficiency %'] for r in solution['results']]
        avg_eff = np.mean(effs)
        print(f"  Средний КПД: {avg_eff:.2f}%")

        if avg_eff > best_avg_eff:
            best_avg_eff = avg_eff
            best_solution = solution
            print("  >>> Новый лучший результат!\n")
        else:
            print()
    else:
        print()

# ====================== СОХРАНЕНИЕ CSV ======================
if best_solution:
    report_df = pd.DataFrame(best_solution['results'])
    report_df.to_csv(os.path.join(OUTPUT_DIR, 'optimized_best_with_grain.csv'), index=False)

    remaining = best_solution.get('remaining_parts', [])
    if remaining:
        unpacked_df = pd.DataFrame([{
            'Part ID': p['id'],
            'Length (mm)': p['l'],
            'Width (mm)': p['w'],
            'Status': 'UNPACKED'
        } for p in remaining])
        unpacked_df.to_csv(os.path.join(OUTPUT_DIR, 'unpacked_parts.csv'), index=False)
        print(f"⚠️  Не размещено деталей: {len(remaining)}")

    print(f"\nЛУЧШИЙ РЕЗУЛЬТАТ: {len(best_solution['placed_rects'])} листов, средний КПД {best_avg_eff:.2f}%")


# ====================== УМНАЯ ПОДПИСЬ ======================
def draw_smart_label(ax, x, y, pw, ph, part):
    min_side = min(pw, ph)
    can_rotate = part.get('can_rotate', True)

    if min_side >= 280:
        base_font = min(7.8, min_side / 42)

        main_lines = f"{part['id']}\n{int(pw)} × {int(ph)} мм"
        ax.text(x + pw/2, y + ph/2 + ph*0.05, main_lines,
                ha='center', va='center',
                fontsize=base_font,
                fontweight='medium',
                color='#111111',
                bbox=dict(facecolor='white', alpha=0.95, edgecolor='#555555', 
                          linewidth=0.4, pad=2.5),
                linespacing=1.15,
                clip_on=True)

        if not can_rotate:
            grain_font = base_font * 1.55
            ax.text(x + pw/2, y + ph/2 - ph*0.18, "+ grain",
                    ha='center', va='center',
                    fontsize=grain_font,
                    fontweight='bold',
                    color='#b71c1c',
                    bbox=dict(facecolor='#fff3e0', alpha=0.96, edgecolor='#d84315', 
                              linewidth=0.6, pad=2),
                    clip_on=True)
    else:
        text = part['id']
        max_fs = min(9.5, min_side / 17)
        length_factor = max(0.55, 1 - (len(text) - 15) * 0.028)
        fontsize = max_fs * length_factor

        ax.text(x + pw/2, y + ph/2, text,
                ha='center', va='center',
                fontsize=fontsize,
                fontweight='bold',
                color='#111111',
                bbox=dict(facecolor='white', alpha=0.96, edgecolor='#444444', 
                          linewidth=0.4, pad=1.8),
                clip_on=True)


# ====================== PDF GENERATION ======================
if best_solution:
    pdf_path = os.path.join(OUTPUT_DIR, 'Nesting_All_Sheets.pdf')

    layout_groups = defaultdict(list)
    for rect_list, w, h, eff, desc in best_solution['placed_rects']:
        # Group only truly identical cutting plans: same sheet AND same placements.
        placements = tuple(sorted((r[1], r[2], r[3], r[4], all_parts[r[5]]['id']) for r in rect_list))
        key = (desc, round(w), round(h), placements)
        layout_groups[key].append((rect_list, w, h, eff, desc))

    colors = plt.cm.Set3(np.linspace(0, 1, 12))

    with PdfPages(pdf_path) as pdf:
        page_num = 0
        for key, layouts in layout_groups.items():
            page_num += 1
            rect_list, w, h, eff, desc = layouts[0]
            sheets_count = len(layouts)
            parts_on_sheet = len(rect_list)

            fig, ax = plt.subplots(figsize=(17, 10.5))
            ax.set_xlim(-70, w + 95)
            ax.set_ylim(-65, h + 80)
            ax.set_aspect('equal')
            ax.set_facecolor('white')
            fig.patch.set_facecolor('white')

            border = plt.Rectangle((0, 0), w, h, linewidth=1.8, edgecolor='#222222', facecolor='none')
            ax.add_patch(border)

            header = (
                f"Раскрой #{page_num}   |   {desc} ({int(w)} × {int(h)} мм)\n"
                f"КПД: {eff*100:.2f}%   |   Листов этого типа: {sheets_count} шт.   |   "
                f"Деталей на лист: {parts_on_sheet}"
            )
            ax.text(w/2, h + 48, header, ha='center', va='bottom', fontsize=10.5, fontweight='bold',
                    bbox=dict(facecolor='#f5f5f5', edgecolor='#333333', pad=6))

            for rect in rect_list:
                x, y, pw, ph, rid = rect[1], rect[2], rect[3], rect[4], rect[5]
                part = all_parts[rid]

                color = colors[rid % 12]
                rect_patch = plt.Rectangle((x, y), pw, ph, linewidth=0.8, 
                                           edgecolor='#222222', facecolor=color, alpha=0.88)
                ax.add_patch(rect_patch)

                draw_smart_label(ax, x, y, pw, ph, part)

            # Размерные линии
            ax.annotate('', xy=(w, -18), xytext=(0, -18),
                        arrowprops=dict(arrowstyle='<->', color='#333333', lw=1.2))
            ax.text(w/2, -38, f'{int(w)} мм', ha='center', va='top', fontsize=9.5, fontweight='bold')

            ax.annotate('', xy=(-18, h), xytext=(-18, 0),
                        arrowprops=dict(arrowstyle='<->', color='#333333', lw=1.2))
            ax.text(-42, h/2, f'{int(h)} мм', ha='center', va='center', fontsize=9.5, 
                    fontweight='bold', rotation=90)

            ax.set_xticks([])
            ax.set_yticks([])
            ax.grid(False)

            plt.tight_layout()
            fig.savefig(os.path.join(OUTPUT_DIR, f"layout_{str(page_num).zfill(2)}.png"), 
                        dpi=280, facecolor='white', bbox_inches='tight')
            pdf.savefig(fig, facecolor='white', bbox_inches='tight')
            plt.close(fig)

    print(f"\n✅ PDF создан: {pdf_path}")
    print(f"Уникальных раскроев: {len(layout_groups)}")