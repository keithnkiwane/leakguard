"""Grouped bar chart (SVG, no plotting library): recall per leak type for baseline vs LeakGuard on each dataset."""
from xml.sax.saxutils import escape

COLORS = ["#b0b7c3", "#1f4e79", "#e0c39a", "#b5651d", "#9fc5a8", "#2e7d4f"]


def bar_svg(groups: list, series: list, title: str, path) -> None:
    """groups: x labels. series: [(name, [value 0..1 per group])]. Writes a grouped bar chart."""
    W, H, left, top, bottom = 960, 420, 60, 40, 90
    plot_w, plot_h = W - left - 20, H - top - bottom
    gw = plot_w / len(groups)
    bw = (gw - 16) / len(series)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H + 30}" font-family="Arial, sans-serif" font-size="12">',
           '<rect width="100%" height="100%" fill="white"/>',
           f'<text x="{W / 2}" y="22" text-anchor="middle" font-size="16" font-weight="bold">{escape(title)}</text>']
    for pct in range(0, 101, 25):
        y = top + plot_h * (1 - pct / 100)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{W - 20}" y2="{y:.1f}" stroke="#ddd"/><text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{pct}%</text>')
    for i, g in enumerate(groups):
        x0 = left + i * gw + 8
        for j, (name, values) in enumerate(series):
            r = values[i] or 0.0
            h = plot_h * r
            x = x0 + j * bw
            out.append(f'<rect x="{x:.1f}" y="{top + plot_h - h:.1f}" width="{bw - 2:.1f}" height="{h:.1f}" fill="{COLORS[j % len(COLORS)]}">'
                       f'<title>{escape(name)} {escape(g)}: {100 * r:.1f}%</title></rect>')
        out.append(f'<text x="{x0 + (gw - 16) / 2:.1f}" y="{top + plot_h + 18}" text-anchor="middle">{escape(g)}</text>')
    for j, (name, _) in enumerate(series):
        lx = left + (j % 3) * 290
        ly = H - 20 + (j // 3) * 20
        out.append(f'<rect x="{lx}" y="{ly - 10}" width="12" height="12" fill="{COLORS[j % len(COLORS)]}"/><text x="{lx + 18}" y="{ly}">{escape(name)}</text>')
    out.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(out))


def recall_svg(results: dict, leak_types: list, path) -> None:
    """results: {dataset: {"baseline": {lt: metrics}, "leakguard": {lt: metrics}}}"""
    series = [(f"{name} - {ds}", [(results[ds][key].get(lt) or {}).get("recall") for lt in leak_types])
              for ds in results for key, name in (("baseline", "Baseline"), ("leakguard", "LeakGuard"))]
    bar_svg([lt.replace("_", " ") for lt in leak_types], series, "Recall by leak type: naive baseline vs LeakGuard (synthetic data)", path)
