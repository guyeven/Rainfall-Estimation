"""Correct synthesized wet-antenna observations and export rain-only inputs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from cml_attenuation.itu_r_p_8383 import k_alpha
from cml_attenuation.noisy_measurements import DEFAULT_FILM, leijnse_wet_antenna_db


def _solve_uniform_rain(
    observed_db: float,
    length_km: float,
    frequency_ghz: float,
    pol: str,
    *,
    film: dict[str, Any],
    max_rain_mmph: float = 500.0,
    tolerance_mmph: float = 1e-9,
    max_iterations: int = 200,
) -> tuple[float, float, int]:
    """Invert Aobs = k L R**alpha + 2*A_antenna(R) by bisection."""
    observed = float(observed_db)
    if not np.isfinite(observed):
        raise ValueError("observed attenuation must be finite")
    if observed <= 0.0 or length_km <= 0.0:
        return 0.0, 0.0, 0
    pol_name = str(pol).strip().upper()
    pol_name = {"H": "horizontal", "V": "vertical"}.get(pol_name, pol_name.lower())
    k, alpha = k_alpha(float(frequency_ghz), pol_name)
    k, alpha = float(k), float(alpha)
    def predicted(rain: float) -> float:
        return (k * length_km * rain**alpha
                + 2.0 * leijnse_wet_antenna_db(rain, frequency_ghz, **film))
    lo, hi = 0.0, min(1.0, float(max_rain_mmph))
    while predicted(hi) < observed and hi < max_rain_mmph:
        hi = min(2.0 * hi, float(max_rain_mmph))
    if predicted(hi) < observed:
        raise ValueError(
            f"Could not bracket corrected rain rate for A_obs={observed:g} dB "
            f"below configured maximum {max_rain_mmph:g} mm/h"
        )
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        mid = 0.5 * (lo + hi)
        residual = predicted(mid) - observed
        if abs(residual) <= 1e-10 or hi - lo <= tolerance_mmph:
            lo = hi = mid
            break
        if residual < 0.0:
            lo = mid
        else:
            hi = mid
    rain = 0.5 * (lo + hi)
    rain_only_db = k * length_km * rain**alpha
    return float(rain), float(rain_only_db), iterations


def correct_input(
    source: str | Path,
    destination: str | Path,
    *,
    film: dict[str, Any] | None = None,
    max_rain_mmph: float = 500.0,
) -> dict[str, Any]:
    """Write corrected observations as rain-only attenuation for solvers.

    The inverse uses link length represented inside the reconstruction grid,
    matching the existing solver's path integration.
    """
    source, destination = Path(source), Path(destination)
    settings = dict(DEFAULT_FILM)
    settings.update(film or {})
    payload = json.loads(source.read_text(encoding="utf-8"))
    segments = payload["segments_by_link"]
    solved = 0
    for link in payload["links"]:
        li = int(link["link_index"])
        length_km = sum(float(seg["ds_m"]) for seg in segments.get(str(li), [])) / 1000.0
        observed = float(link.get("A_observed_db", link["A_db"]))
        rain, rain_only_db, iterations = _solve_uniform_rain(
            observed, length_km, float(link["freq_ghz"]), str(link["pol"]),
            film=settings, max_rain_mmph=max_rain_mmph,
        )
        link.update({
            "A_observed_db": observed,
            "corrected_rain_equivalent_mmph": rain,
            "A_wet_antenna_model_db": observed - rain_only_db,
            "A_db": rain_only_db,
            "correction_iterations": iterations,
        })
        solved += int(rain > 0.0)
    payload["correction_model"] = {
        "name": "uniform_rain_Leijnse2008_inverse",
        "equation": "A_observed = k(f)*L*R**alpha(f) + 2*A_antenna(R)",
        "max_rain_mmph": float(max_rain_mmph),
        "output_attenuation": "rain-only ITU-R P.838 attenuation",
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"input": str(source), "output": str(destination), "links": len(payload["links"]), "positive_rate_links": solved}
