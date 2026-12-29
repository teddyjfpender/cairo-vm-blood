"""Draw the README chart from the same prepared-window medians checked by make reports."""
import argparse
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "blood/results/stock-arm64"
OUTPUT = ROOT / "docs/images/speed.svg"
PEERS = (("blood", "Blood"), ("c", "Upstream C"))
LEFT, SCALE = 144, 69


def medians(workers, phase, trials):
    directory = RESULTS if workers == 1 else RESULTS / f"w{workers}"
    runs = []
    for trial in range(1, trials + 1):
        path = directory / f"{phase}-{trial}.json"
        run = json.loads(path.read_bytes())
        shared = run["shared"]
        if (run["blood_workers"], shared["blocks"], shared["transactions"]) != (workers, 100, 374):
            raise ValueError(f"unexpected worker count or workload in {path}")
        runs.append(shared)
    return {peer: median(run[f"{peer}_ns_median"] for run in runs)
            for peer in ("blood", "c", "rust")}


def chart():
    body = []
    description = []
    for phase, title, trials, top in (("full", "First pass", 6, 98), ("warm", "Repeated", 2, 294)):
        body.append(f'<text class="heading" x="24" y="{top}">{title}</text>')
        body.append(f'<text class="soft" x="776" y="{top}" text-anchor="end">Median time</text>')
        for tick in range(8):
            x = LEFT + tick * SCALE
            body.append(f'<text class="soft" x="{x}" y="{top}" text-anchor="middle">{tick}×</text>')
            if tick != 1:
                body.append(f'<path class="grid" d="M{x} {top + 10}v156"/>')

        for index, workers in enumerate((1, 4, 8)):
            times = medians(workers, phase, trials)
            label = "1 worker" if workers == 1 else f"{workers} workers"
            y = top + 17 + index * 52
            body.append(f'<text x="24" y="{y + 24}">{label}</text>')
            for peer, name in PEERS:
                ratio = times["rust"] / times[peer]
                elapsed = times[peer] / 1e6
                end = LEFT + SCALE * ratio
                if ratio > 7:
                    raise ValueError("extend the chart axis for the new measurements")
                description.append(f"{title}, {label}, {name} {ratio:.2f}× Rust throughput in {elapsed:.1f} ms.")
                body.extend([
                    f'<path class="{peer}" d="M{LEFT} {y}H{end - 4:.2f}a4 4 0 0 1 4 4v9a4 4 0 0 1 -4 4H{LEFT}z"/>',
                    f'<text class="value" x="{end + 8:.2f}" y="{y + 13}">{ratio:.2f}×</text>',
                    f'<text x="776" y="{y + 13}" text-anchor="end">{elapsed:.1f} ms</text>',
                ])
                y += 21
        body.append(f'<path class="parity" d="M{LEFT + SCALE} {top + 10}v156"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 510" role="img" aria-labelledby="title desc">
<title id="title">Blood and upstream C throughput relative to Perseverance (Rust)</title>
<desc id="desc">{' '.join(description)}</desc>
<style>
  .card {{ fill: #fff; stroke: #d8dee4 }}
  text {{ fill: #1f2328; font: 15px -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; font-variant-numeric: tabular-nums }}
  .title {{ font-size: 20px; font-weight: 600 }}
  .heading {{ font-weight: 600 }}
  .value {{ font-size: 14px; font-weight: 600; paint-order: stroke; stroke: #fff; stroke-width: 4px }}
  .soft {{ fill: #57606a; font-size: 13px }}
  .grid {{ stroke: #e3e7eb }}
  .parity {{ stroke: #373c44; stroke-width: 1.5; stroke-dasharray: 5 4 }}
  .blood {{ fill: #c1264b }}
  .c {{ fill: #257de0 }}
  @media (prefers-color-scheme: dark) {{
    .card {{ fill: #161b22; stroke: #3d444d }}
    text {{ fill: #f0f3f6 }}
    .value {{ stroke: #161b22 }}
    .soft {{ fill: #b1bac4 }}
    .grid {{ stroke: #343c46 }}
    .parity {{ stroke: #f0f3f6 }}
    .blood {{ fill: #ff6585 }}
    .c {{ fill: #4599f4 }}
  }}
</style>
<rect class="card" x="0.5" y="0.5" width="799" height="509" rx="10"/>
<text class="title" x="24" y="35">Block execution vs. Perseverance (Rust)</text>
<text class="soft" x="24" y="59">100 Starknet blocks · 374 Invoke V3 transactions · SN_MAIN 0.14.4 · Apple M5 Max</text>
<rect class="blood" x="566" y="22" width="14" height="14" rx="3"/>
<text x="588" y="35">Blood</text>
<rect class="c" x="660" y="22" width="14" height="14" rx="3"/>
<text x="682" y="35">Upstream C</text>
<path class="grid" d="M24 75H776M24 272H776M24 468H776"/>
{chr(10).join(body)}
<path class="parity" d="M24 489h27"/>
<text class="soft" x="61" y="493">1× marks Rust throughput at the same worker count. Longer bars mean more blocks per second.</text>
</svg>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the published SVG is stale")
    args = parser.parse_args()
    svg = chart().encode("utf-8")
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_bytes() != svg:
            raise SystemExit("Refresh the README chart with python3 -B tools/speed_chart.py")
    else:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_bytes(svg)
