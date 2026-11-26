#!/usr/bin/env python3
"""Summarize per-km uniform-rate versus endpoint-GT WAA difference by link length.

Uses saved simulated_measurements and corrected_est_inputs from both seasonal runs.
Writes a CSV summary and a vector SVG chart under NoisySimulation/results/.
"""
from __future__ import annotations

import cmath
import csv
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
OUTPUT = ROOT / "results"
BINS = [(0.0, 1.0, "[0, 1)"), (1.0, 2.0, "[1, 2)"),
        (2.0, 4.0, "[2, 4)"), (4.0, 8.0, "[4, 8)"),
        (8.0, 16.0, "[8, 16)"), (16.0, 24.0, "[16, 24]")]
C0 = 299792458.0
GAMMA = 2.06e-5
DELTA = 0.24
N_ANT = 1.73 + 0.014j
ANT_THICKNESS_M = 0.001
TEMP_K = 293.0


def water_permittivity(f_hz: float) -> complex:
    f_ghz = f_hz * 1e-9
    theta = 1.0 - 300.0 / TEMP_K
    e0 = 77.66 - 103.3 * theta
    e1 = 0.0671 * e0
    f1 = 20.2 + 146.4 * theta + 316.0 * theta * theta
    e2 = 3.52 + 7.52 * theta
    f2 = 39.8 * f1
    return complex(e2 + (e1 - e2) / (1.0 - 1j * f_ghz / f2)
                   + (e0 - e1) / (1.0 - 1j * f_ghz / f1))


def antenna_waa_db(rain_mmph: float, frequency_ghz: float) -> float:
    """Same Leijnse-style layer calculation as noisy_measurements.py."""
    rain = float(rain_mmph)
    if rain <= 0.0:
        return 0.0
    f_hz = frequency_ghz * 1e9
    n_air = 1.0 + 0.0j
    n_ant = N_ANT
    n_water = cmath.sqrt(water_permittivity(f_hz))
    film_m = GAMMA * rain ** DELTA
    expo = 1j * 2.0 * math.pi * f_hz / C0
    l_ant = ANT_THICKNESS_M
    x1 = ((n_air+n_water)*(n_water+n_ant)*(n_ant+n_air)
          * cmath.exp(-expo*(n_ant*l_ant+n_water*film_m)))
    x2 = ((n_air-n_water)*(n_water-n_ant)*(n_ant+n_air)
          * cmath.exp(-expo*(n_ant*l_ant-n_water*film_m)))
    x3 = ((n_air+n_water)*(n_water-n_ant)*(n_ant-n_air)
          * cmath.exp(expo*(n_ant*l_ant-n_water*film_m)))
    x4 = ((n_air-n_water)*(n_water+n_ant)*(n_ant-n_air)
          * cmath.exp(expo*(n_ant*l_ant+n_water*film_m)))
    y1 = (n_air+n_ant)**2 * cmath.exp(-expo*n_ant*l_ant)
    y2 = -((n_air-n_ant)**2) * cmath.exp(expo*n_ant*l_ant)
    transmission_power = abs((x1+x2+x3+x4)/(2*n_water*(y1+y2)))**2
    return 10.0 * math.log10(transmission_power)


def bin_index(length_km: float) -> int | None:
    for i, (lo, hi, _) in enumerate(BINS):
        if lo <= length_km < hi or (i == len(BINS)-1 and length_km == hi):
            return i
    return None


def collect() -> list[list[float]]:
    values: list[list[float]] = [[] for _ in BINS]
    season_runs = [("winter", RUNS / "leijnse_0p1db"),
                   ("summer", RUNS / "june2023_leijnse_0p1db")]
    count_zero = count_overflow = count_seen = 0
    for _, run in season_runs:
        sim_dir = run / "simulated_measurements"
        cor_dir = run / "corrected_est_inputs"
        for sim_path in sorted(sim_dir.glob("est_input_*.json")):
            cor_path = cor_dir / sim_path.name
            sim = json.loads(sim_path.read_text())
            corrected = json.loads(cor_path.read_text())
            rates = {int(l["link_index"]): float(l["corrected_rain_equivalent_mmph"])
                     for l in corrected["links"]}
            for link in sim["links"]:
                count_seen += 1
                length = math.hypot(float(link["x1_m"])-float(link["x0_m"]),
                                    float(link["y1_m"])-float(link["y0_m"])) / 1000.0
                if length == 0.0:
                    count_zero += 1
                    continue
                bi = bin_index(length)
                if bi is None:
                    count_overflow += 1
                    continue
                r_eq = rates[int(link["link_index"])]
                waa_uniform = 2.0 * antenna_waa_db(r_eq, float(link["freq_ghz"]))
                waa_gt = float(link["waa_endpoint0_db"]) + float(link["waa_endpoint1_db"])
                values[bi].append((waa_uniform - waa_gt) / length)
    print(f"links read={count_seen}; zero-length skipped={count_zero}; outside bins={count_overflow}")
    if count_overflow:
        raise RuntimeError("At least one nonzero link falls outside the specified histogram bins")
    return values


def write_csv(values: list[list[float]]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with (OUTPUT / "waa_difference_per_km_by_length.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["length_bin_km", "n_links", "mean_difference_db_per_km", "sample_sd_db_per_km"])
        for (_, _, label), xs in zip(BINS, values):
            w.writerow([label, len(xs), f"{statistics.mean(xs):.9f}" if xs else "",
                        f"{statistics.stdev(xs):.9f}" if len(xs) > 1 else ""])


def write_svg(values: list[list[float]]) -> None:
    width, height = 1100, 680
    left, right, top, bottom = 100, 40, 50, 140
    ys = [v for group in values for v in group]
    means = [statistics.mean(v) for v in values]
    sds = [statistics.stdev(v) if len(v)>1 else 0.0 for v in values]
    ymin = min(0.0, min(m-s for m,s in zip(means,sds)))
    ymax = max(0.0, max(m+s for m,s in zip(means,sds)))
    pad = 0.08 * max(ymax-ymin, 0.1)
    ymin -= pad; ymax += pad
    plot_h = height-top-bottom
    plot_w = width-left-right
    def ypx(y): return top+(ymax-y)/(ymax-ymin)*plot_h
    def esc(s): return s.replace('&','&amp;').replace('<','&lt;')
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<style>text{font-family:Arial,sans-serif;fill:#222}.grid{stroke:#ddd;stroke-width:1}.axis{stroke:#333;stroke-width:1.5}.err{stroke:#285f8f;stroke-width:3}.point{fill:#285f8f}</style>',
           f'<text x="{width/2}" y="28" text-anchor="middle" font-size="21">Per-km uniform-rate minus endpoint-GT wet-antenna attenuation</text>']
    for k in range(6):
        val=ymin+(ymax-ymin)*k/5; py=ypx(val)
        parts += [f'<line class="grid" x1="{left}" x2="{width-right}" y1="{py:.1f}" y2="{py:.1f}"/>',
                  f'<text x="{left-12}" y="{py+5:.1f}" text-anchor="end" font-size="14">{val:.2f}</text>']
    y0=ypx(0)
    parts.append(f'<line class="axis" x1="{left}" x2="{width-right}" y1="{y0:.1f}" y2="{y0:.1f}"/>')
    parts += [f'<line class="axis" x1="{left}" x2="{left}" y1="{top}" y2="{height-bottom}"/>',
              f'<line class="axis" x1="{left}" x2="{width-right}" y1="{height-bottom}" y2="{height-bottom}"/>']
    parts.append(f'<text transform="translate(25 {height/2}) rotate(-90)" text-anchor="middle" font-size="16">Difference in combined WAA per link length (dB/km)</text>')
    for i,((_,_,label),m,sd,xs) in enumerate(zip(BINS,means,sds,values)):
        x=left+plot_w*(i+.5)/len(BINS); y1=ypx(m+sd); y2=ypx(m-sd); ym=ypx(m)
        parts += [f'<line class="err" x1="{x:.1f}" x2="{x:.1f}" y1="{y1:.1f}" y2="{y2:.1f}"/>',
                  f'<line class="err" x1="{x-10:.1f}" x2="{x+10:.1f}" y1="{y1:.1f}" y2="{y1:.1f}"/>',
                  f'<line class="err" x1="{x-10:.1f}" x2="{x+10:.1f}" y1="{y2:.1f}" y2="{y2:.1f}"/>',
                  f'<circle class="point" cx="{x:.1f}" cy="{ym:.1f}" r="7"/>',
                  f'<text x="{x:.1f}" y="{height-bottom+28}" text-anchor="middle" font-size="14">{esc(label)}</text>',
                  f'<text x="{x:.1f}" y="{height-bottom+50}" text-anchor="middle" font-size="12">n={len(xs):,}</text>']
    parts.append(f'<text x="{left+plot_w/2}" y="{height-22}" text-anchor="middle" font-size="16">Link length bin (km); 200 patches pooled</text>')
    parts.append('</svg>')
    (OUTPUT / "waa_difference_per_km_by_length.svg").write_text('\n'.join(parts))


def main() -> None:
    values=collect()
    write_csv(values)
    write_svg(values)
    for (_,_,label),xs in zip(BINS,values):
        print(f"{label} km: n={len(xs)}, mean={statistics.mean(xs):.6f} dB/km, sd={statistics.stdev(xs):.6f} dB/km")

if __name__ == '__main__':
    main()
