"""Accessible overview of integrated proposal and live publication measurements."""

from html import escape
from math import ceil

from run import Shape


def proposal_chart(meta, rows):
    cases = [c for c in rows if c.mode == "propose" and not c.first]
    panels = [("propose", "Build, identify and pack"), ("publish", "Publish live batches")]
    width = 920
    bottom = 145 + 39 * len(cases)
    height = bottom + 107
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Block proposal throughput relative to Perseverance</title>',
        "",
        """<style>
text { fill:#1f2328; font:15px system-ui,sans-serif; font-variant-numeric:tabular-nums }
.card { fill:#fff; stroke:#d1d9e0 }
.title { font-size:22px; font-weight:660 }
.strong { font-weight:630 }
.note { fill:#57606a; font-size:14px }
.propose { fill:#bf2350 }
.publish { fill:#006b68 }
.track { fill:#eff2f5 }
.guide { stroke:#373c44; stroke-width:1.6; stroke-dasharray:3 3 }
.rule { stroke:#d8dee4 }
@media (prefers-color-scheme:dark) {
text { fill:#f0f3f6 }
.card { fill:#161b22; stroke:#3d444d }
.note { fill:#b1bac4 }
.propose { fill:#ff6585 }
.publish { fill:#54dcc9 }
.track { fill:#30363d }
.guide { stroke:#f0f3f6 }
.rule { stroke:#3d444d }
}
</style>""",
        f'<rect x="1" y="1" width="{width-2}" height="{height-2}" rx="14" class="card"/>',
    ]

    def text(x, y, label, cls="", anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" class="{cls}" text-anchor="{anchor}">{escape(label)}</text>')

    def ratio(mode, c):
        stats = rows[Shape(mode, c.count, c.width)]["summary"]
        return stats["rust"]["median_ns"] / stats["blood"]["median_ns"]

    label = "macOS" if meta["system"] == "Darwin" else "Linux guest"
    text(26, 39, "Blood block proposal throughput", "title")
    text(894, 38, f'{meta.get("cpu", meta["machine"])}  ·  {label}', "note", "end")
    text(26, 66, "Relative to Perseverance   ·   Higher is faster   ·   Dashed lines mark 1×", "note")
    text(26, 109, "Tx × calldata words", "strong")
    scale = max(2, ceil(max(ratio(mode, c) for mode, _ in panels for c in cases)))
    alt = []
    for i, case in enumerate(cases):
        text(26, 146 + i * 39, f"{case.count:,} × {case.width:,}")
        details = ", ".join(f"{title} {ratio(mode, case):.2f}×" for mode, title in panels)
        alt.append(f"{case.count:,} transactions × {case.width:,} words. {details}.")
    svg[2] = '<desc id="desc">' + escape(" ".join(alt)) + '</desc>'
    for col, (mode, title) in enumerate(panels):
        start = 211 + col * 353
        text(start, 109, title, "strong")
        for i, case in enumerate(cases):
            value = ratio(mode, case)
            y = 141 + i * 39
            for size, cls in ((252, "track"), (252 * value / scale, mode)):
                svg.append(f'<rect x="{start}" y="{y-8}" width="{size:.2f}" height="16" rx="3" class="{cls}"/>')
            text(start+330, y+5, f"{value:.2f}×", "strong", "end")
        svg.append(f'<path d="M{start+252/scale:.2f} 123 V{bottom-23}" class="guide"/>')
    svg.append(f'<path d="M26 {bottom-1} H894" class="rule"/>')
    stats = rows[Shape("propose", 11793, 8)]["summary"]
    peak = [stats[name]["median_peak_bytes"] / 2**20 for name in ("blood", "rust")]
    text(26, bottom+31, "Process peak at 11,793 × 8, build and pack", "strong")
    text(894, bottom+31, f"Blood {peak[0]:,.1f} MiB   ·   Perseverance {peak[1]:,.1f} MiB", "strong", "end")
    text(26, bottom+60, "Medians across repeated calls with prevalidated inputs and scripted outcomes.", "note")
    text(26, bottom+83, "Live publication retains separate batches and excludes payload hashing. Neither test runs the VM.", "note")
    return "\n".join([*svg, "</svg>", ""])
