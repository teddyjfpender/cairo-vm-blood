"""Render both complete admission sweeps from process-isolated comparisons."""

from html import escape
from math import ceil

from compare import Case


def admission_chart(meta, rows):
    sizes = sorted(((c.a, c.b) for c in rows if c.mode == "admission"),
                   key=lambda size: (size[0] * size[1], size[0]))
    modes = [("admission", "Increasing nonce"), ("gaps", "Reverse + duplicate")]

    def ratio(mode, a, b):
        stats = rows[Case(mode, a, b)]["summary"]
        return stats["rust"]["median_ns"] / stats["blood"]["median_ns"]

    scale = max(2, ceil(max(ratio(mode, a, b) for a, b in sizes for mode, _ in modes)))
    descriptions = []
    for a, b in sizes:
        comparisons = [f"{label} {ratio(mode, a, b):.2f}×" for mode, label in modes]
        descriptions.append(f"{a:,} × {b:,}. " + ", ".join(comparisons) + ".")

    bottom = 135 + 38 * len(sizes)
    height = bottom + 86
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 {height}" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Blood admission throughput relative to Perseverance</title>',
        '<desc id="desc">Accounts by depth. ' + " ".join(descriptions) + '</desc>',
        """<style>
text { fill:#1f2328; font:14px system-ui,sans-serif; font-variant-numeric:tabular-nums }
.card { fill:#fff; stroke:#d1d9e0 }
.title { font-size:21px; font-weight:650 }
.strong { font-weight:630 }
.note { fill:#57606a; font-size:13px }
.bar { fill:#bf2350 }
.guide { stroke:#373c44; stroke-width:1.5; stroke-dasharray:3 3 }
.track { fill:#eff2f5 }
.rule { stroke:#d8dee4 }
@media (prefers-color-scheme:dark) {
text { fill:#f0f3f6 }
.card { fill:#161b22; stroke:#3d444d }
.note { fill:#b1bac4 }
.bar { fill:#ff6585 }
.guide { stroke:#f0f3f6 }
.track { fill:#30363d }
.rule { stroke:#3d444d }
}
</style>""",
        f'<rect x="1" y="1" width="838" height="{height-2}" rx="14" class="card"/>',
    ]

    def text(x, y, label, cls="", anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" class="{cls}" text-anchor="{anchor}">'
                   f'{escape(label)}</text>')

    text(26, 37, "Transaction admission and drain", "title")
    text(813, 36, meta["cpu"] + "  ·  macOS", "note", "end")
    text(26, 63, "Relative throughput   ·   Higher is faster   ·   Dashed line marks Perseverance at 1×", "note")
    text(26, 101, "Accounts × depth", "strong")
    for i, (a, b) in enumerate(sizes):
        text(26, 138 + 38*i, f"{a:,} × {b:,}")

    for col, (mode, label) in enumerate(modes):
        left = 207 + col * 316
        text(left, 101, label, "strong")
        for i, (a, b) in enumerate(sizes):
            y = 133 + 38*i
            for width, cls in ((222, "track"), (222 * ratio(mode, a, b) / scale, "bar")):
                svg.append(f'<rect x="{left}" y="{y-7}" width="{width:.2f}" height="14" rx="3" class="{cls}"/>')
            text(left+289, y+5, f"{ratio(mode, a, b):.2f}×", "strong", "end")
        svg.append(f'<path d="M {left+222/scale:.2f} 115 V {bottom-22}" class="guide"/>')
    svg.append(f'<path d="M 26 {bottom} H 814" class="rule"/>')
    a, b = sizes[-1]
    text(26, bottom+29, f"Peak RSS at {a*b:,} transactions, increasing nonce", "strong")
    stats = rows[Case("admission", a, b)]["summary"]
    rss = [stats[name]["median_peak_bytes"]/2**20 for name in ("blood", "rust")]
    text(813, bottom+29, f"Blood {rss[0]:,.0f} MiB    ·    Rust {rss[1]:,.0f} MiB", "strong", "end")
    text(26, bottom+58, f'Medians over {meta["pairs"]} pairs   ·   Prevalidated Invoke V3   ·   Excludes execution, storage and transport', "note")
    return "\n".join([*svg, "</svg>", ""])
