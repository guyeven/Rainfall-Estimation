"""Synthesize quantized CML attenuation observations with wet antennas.

The wet-antenna calculation follows the Leijnse et al. (2008) thin-film
model as implemented in pycomlink (MIT-licensed implementation). Ground-truth
rain at each link endpoint sets that endpoint's film thickness and loss.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np


DEFAULT_FILM = {
    "gamma": 2.06e-5,
    "delta": 0.24,
    "antenna_index": 1.73 + 0.014j,
    "antenna_thickness_m": 0.001,
    "temperature_k": 293.0,
}


def water_permittivity(f_hz: float, temperature_k: float = 293.0) -> complex:
    """Complex relative permittivity of liquid water (Liebe et al., 1991)."""
    f_ghz = float(f_hz) * 1e-9
    theta = 1.0 - 300.0 / float(temperature_k)
    e0 = 77.66 - 103.3 * theta
    e1 = 0.0671 * e0
    f1 = 20.2 + 146.4 * theta + 316.0 * theta * theta
    e2 = 3.52 + 7.52 * theta
    f2 = 39.8 * f1
    return complex(e2 + (e1 - e2) / (1.0 - 1j * f_ghz / f2)
                   + (e0 - e1) / (1.0 - 1j * f_ghz / f1))


def leijnse_wet_antenna_db(
    rain_mmph: float,
    frequency_ghz: float,
    *,
    gamma: float = DEFAULT_FILM["gamma"],
    delta: float = DEFAULT_FILM["delta"],
    antenna_index: complex = DEFAULT_FILM["antenna_index"],
    antenna_thickness_m: float = DEFAULT_FILM["antenna_thickness_m"],
    temperature_k: float = DEFAULT_FILM["temperature_k"],
) -> float:
    """Return Leijnse-model wet-antenna attenuation for one antenna in dB."""
    rain = float(rain_mmph)
    if not np.isfinite(rain) or rain < 0:
        raise ValueError("rain_mmph must be finite and nonnegative")
    if rain == 0.0:
        return 0.0
    f_hz = float(frequency_ghz) * 1e9
    if not np.isfinite(f_hz) or f_hz <= 0:
        raise ValueError("frequency_ghz must be finite and positive")

    n_air = 1.0 + 0.0j
    n_ant = complex(antenna_index)
    n_water = complex(np.sqrt(water_permittivity(f_hz, temperature_k)))
    film_m = float(gamma) * rain ** float(delta)
    expo = 1j * 2.0 * np.pi * f_hz / 299792458.0
    l_ant = float(antenna_thickness_m)

    x1 = ((n_air + n_water) * (n_water + n_ant) * (n_ant + n_air)
          * np.exp(-expo * (n_ant * l_ant + n_water * film_m)))
    x2 = ((n_air - n_water) * (n_water - n_ant) * (n_ant + n_air)
          * np.exp(-expo * (n_ant * l_ant - n_water * film_m)))
    x3 = ((n_air + n_water) * (n_water - n_ant) * (n_ant - n_air)
          * np.exp(expo * (n_ant * l_ant - n_water * film_m)))
    x4 = ((n_air - n_water) * (n_water + n_ant) * (n_ant - n_air)
          * np.exp(expo * (n_ant * l_ant + n_water * film_m)))
    y1 = (n_air + n_ant) ** 2 * np.exp(-expo * n_ant * l_ant)
    y2 = -((n_air - n_ant) ** 2) * np.exp(expo * n_ant * l_ant)
    transmission_power = abs((x1 + x2 + x3 + x4) / (2.0 * n_water * (y1 + y2))) ** 2
    loss_db = 10.0 * np.log10(transmission_power)
    if not np.isfinite(loss_db):
        raise ArithmeticError("Leijnse wet-antenna calculation was non-finite")
    return float(loss_db)


def _load_gt(gt_dir: str | Path, est_path: Path, expected_shape: tuple[int, int]) -> np.ndarray:
    patch_id = est_path.stem.removeprefix("est_input_")
    gt_path = Path(gt_dir) / f"gt_{patch_id}.npz"
    if not gt_path.exists():
        raise FileNotFoundError(f"Ground-truth file not found: {gt_path}")
    with np.load(gt_path) as archive:
        key = next((k for k in ("R_gt", "R_gt_mmph", "rain", "gt") if k in archive.files), None)
        if key is None:
            raise KeyError(f"No recognized rain field in {gt_path}; keys={archive.files}")
        gt = np.asarray(archive[key], dtype=np.float64)
    if gt.shape != expected_shape or not np.all(np.isfinite(gt)):
        raise ValueError(f"Invalid ground-truth shape or values in {gt_path}: {gt.shape}")
    if np.any(gt < 0):
        raise ValueError(f"Ground-truth rain contains negative values: {gt_path}")
    return gt


def _endpoint_rain(gt: np.ndarray, link: dict[str, Any], header: dict[str, Any], suffix: str) -> float:
    pixel = float(header["pixel_size_m"])
    h, w = gt.shape
    x = float(link[f"x{suffix}_m"])
    y = float(link[f"y{suffix}_m"])
    if not np.isfinite(x + y):
        raise ValueError("Link endpoint coordinates must be finite")
    col = int(np.floor(x / pixel))
    row = int(np.floor(y / pixel))
    # Coordinates exactly on the east/south outer boundary belong to the edge cell.
    if x == w * pixel:
        col = w - 1
    if y == h * pixel:
        row = h - 1
    if not (0 <= row < h and 0 <= col < w):
        raise ValueError(f"Link endpoint ({x}, {y}) m falls outside the GT grid")
    return float(gt[row, col])


def simulate_input(
    source: str | Path,
    destination: str | Path,
    *,
    gt_dir: str | Path,
    resolution_db: float = 0.1,
    film: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write a copy of an estimator input with modeled WAA and quantization."""
    source, destination = Path(source), Path(destination)
    resolution = float(resolution_db)
    if not np.isfinite(resolution) or resolution <= 0:
        raise ValueError("resolution_db must be finite and positive")
    settings = dict(DEFAULT_FILM)
    settings.update(film or {})
    payload = json.loads(source.read_text(encoding="utf-8"))
    header = payload["header"]
    gt = _load_gt(gt_dir, source, (int(header["H"]), int(header["W"])))
    for link in payload["links"]:
        original = float(link["A_db"])
        length_m = float(np.hypot(float(link["x1_m"]) - float(link["x0_m"]),
                                  float(link["y1_m"]) - float(link["y0_m"])))
        if length_m > 0:
            ra = _endpoint_rain(gt, link, header, "0")
            rb = _endpoint_rain(gt, link, header, "1")
            waa_a = leijnse_wet_antenna_db(ra, float(link["freq_ghz"]), **settings)
            waa_b = leijnse_wet_antenna_db(rb, float(link["freq_ghz"]), **settings)
        else:
            # A zero-length metadata record is not a physical link; match the
            # benchmark's convention of leaving its attenuation at zero.
            ra = rb = waa_a = waa_b = 0.0
        observed = float(np.round((original + waa_a + waa_b) / resolution) * resolution)
        link.update({
            "A_noise_free_db": original,
            "rain_endpoint0_mmph": ra,
            "rain_endpoint1_mmph": rb,
            "waa_endpoint0_db": waa_a,
            "waa_endpoint1_db": waa_b,
            "A_observed_db": observed,
            "A_db": observed,
        })
    payload["measurement_model"] = {
        "name": "Leijnse2008_water_film_plus_quantization",
        "resolution_db": resolution,
        "film_parameters": {
            "gamma": settings["gamma"], "delta": settings["delta"],
            "antenna_index": str(settings["antenna_index"]),
            "antenna_thickness_m": settings["antenna_thickness_m"],
            "temperature_k": settings["temperature_k"],
        },
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"input": str(source), "output": str(destination), "links": len(payload["links"])}
