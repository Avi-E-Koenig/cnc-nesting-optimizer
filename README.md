# CNC Nesting Optimizer

Plans how to cut rectangular sheet-metal parts out of stock sheets with as little waste as possible, then produces a print-ready cutting plan (PDF + PNG per layout) and a CSV report for the shop floor.

Built for a real metal-cladding and CNC manufacturer, where it fed nesting results back into the company's ERP. This repo is the standalone core of that engine.

![Sample cutting plan: grain-locked panels and corners kept in orientation, strips rotated to fill the sheet](docs/sample-layout.png)
<sub>Sample layout from <code>examples/</code>: grain-locked parts (<b>+ grain</b>) keep their orientation; rotatable strips are turned to fill the gap.</sub>

## What it does

1. **Reads two CSVs:** the parts to cut (`cnc-items.csv`) and the sheets in stock (`cnc-stock.csv`). Dimensions like `1200,5 mm` are cleaned automatically.
2. **Expands quantities** into individual parts and sorts them largest-first.
3. **Respects grain direction:** parts in brushed or grained finishes (material codes `9006`, `9007` by default) and parts longer than 1500 mm are marked as fixed-orientation.
4. **Packs greedily, one sheet at a time:** for every sheet type still in stock, it tries a full packing and keeps the sheet with the highest material efficiency. Within a sheet, the best-fitting remaining part goes next, trying both orientations only for parts allowed to rotate. It repeats until every part is placed or stock runs out.
5. **Races three MaxRects heuristics** (Best Short Side Fit, Best Area Fit, Bottom-Left) and keeps whichever gives the best average efficiency.
6. **Generates the cutting plan:** identical layouts (same sheet, same placements) are grouped into one page ("×3 sheets of this layout"), with colour-coded parts, size-aware labels, a red `+ grain` marker on fixed-orientation parts, and dimension lines.

## Output

Everything is written to `nesting_results/`:

| File | Contents |
|---|---|
| `Nesting_All_Sheets.pdf` | One page per unique layout: sheet size, efficiency, sheet count, parts per sheet |
| `layout_NN.png` | The same layouts as 280 dpi images |
| `optimized_best_with_grain.csv` | Per sheet: stock used, efficiency %, item count, part list |
| `unpacked_parts.csv` | Parts that didn't fit any available stock (only if there are any) |

> Console messages and PDF labels are currently in Russian.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp examples/*.csv .          # or drop in your own CSVs
python nesting_optimizer.py
```

## Input format

`cnc-items.csv`: parts to cut

| Column | Example | Notes |
|---|---|---|
| `Description` | `Panel A` | Shown on the layout |
| `Length`, `Width` | `1200 mm` | Number, optional `mm`, comma or dot decimals |
| `Qty` | `4` | |
| `Material` | `RAL 9006` | Codes in `NO_ROTATE_COLORS` lock grain orientation |

`cnc-stock.csv`: sheets available

| Column | Example |
|---|---|
| `Description` | `Sheet 3000x1500` |
| `Length`, `Width` | `3000 mm` |
| `Qty` | `10` |

## Configuration

Constants at the top of `nesting_optimizer.py`:

| Constant | Default | Meaning |
|---|---|---|
| `KERF` | `3.0` | Cut width in mm, subtracted from the usable sheet size |
| `MAX_ROTATE_DIM` | `1500` | Parts longer than this are never rotated |
| `NO_ROTATE_COLORS` | `['9006', '9007']` | Material codes with a visible grain |
| `OUTPUT_DIR` | `nesting_results` | Where results go |

## Known limitations

- Kerf is subtracted once from the sheet edge, not between neighbouring parts.
- Greedy sheet-by-sheet packing is fast and good in practice, but not guaranteed optimal.

## Stack

Python · [rectpack](https://github.com/secnot/rectpack) (MaxRects) · pandas · NumPy · Matplotlib
