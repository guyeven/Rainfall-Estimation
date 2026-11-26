"""Run wet-antenna simulation, correction, then configured reconstruction solvers.

Use an ordinary batch-solve YAML/JSON config with these additional entries:

  input.gt_dir: path to gt_<patch_id>.npz files
  noisy_simulation.output_dir: directory for intermediate files
  noisy_simulation.resolution_db: measurement quantization (default 0.1)

The configured ``solvers`` entries are passed to the existing batch solver,
which continues to select IDW, Convex Solver, or other methods from YAML.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any


CODE_ROOT = Path(__file__).resolve().parent
if str(CODE_ROOT) not in sys.path:
    sys.path.insert(0, str(CODE_ROOT))

from cml_attenuation.config_io import deep_get, load_config_file, resolve_path
from cml_attenuation.correct_noisy_measurements import correct_input
from cml_attenuation.noisy_measurements import simulate_input


def run(config_path: str | Path) -> int:
    config_path = Path(config_path).resolve()
    config = load_config_file(config_path)
    base_dir = config_path.parent

    est_dir = resolve_path(deep_get(config, "input.est_dir"), base_dir=base_dir)
    gt_dir = resolve_path(deep_get(config, "input.gt_dir"), base_dir=base_dir)
    output_dir = resolve_path(
        deep_get(config, "noisy_simulation.output_dir", "noisy_simulation"), base_dir=base_dir
    )
    if est_dir is None or gt_dir is None or output_dir is None:
        raise ValueError("Config requires input.est_dir, input.gt_dir, and noisy_simulation.output_dir")
    if not est_dir.is_dir():
        raise FileNotFoundError(f"Estimator input directory not found: {est_dir}")
    if not gt_dir.is_dir():
        raise FileNotFoundError(f"Ground-truth directory not found: {gt_dir}")

    pattern = str(deep_get(config, "input.file_pattern", "est_input_*.json"))
    recursive = bool(deep_get(config, "input.recursive", False))
    source_files = sorted(est_dir.rglob(pattern) if recursive else est_dir.glob(pattern))
    if not source_files:
        raise FileNotFoundError(f"No estimator inputs found in {est_dir} with pattern {pattern!r}")
    stems: dict[str, list[Path]] = {}
    for path in source_files:
        stems.setdefault(path.stem, []).append(path)
    duplicates = {stem: paths for stem, paths in stems.items() if len(paths) > 1}
    if duplicates:
        examples = "; ".join(f"{stem}: {paths}" for stem, paths in list(duplicates.items())[:5])
        raise ValueError(f"Recursive input selection has duplicate stems and would overwrite intermediates: {examples}")
    simulated_dir = output_dir / "simulated_measurements"
    corrected_dir = output_dir / "corrected_est_inputs"
    resolution = float(deep_get(config, "noisy_simulation.resolution_db", 0.1))
    film = deep_get(config, "noisy_simulation.film", {}) or {}
    max_rain = float(deep_get(config, "noisy_simulation.correction.max_rain_mmph", 500.0))

    corrected_files: list[Path] = []
    for source in source_files:
        simulated = simulated_dir / source.name
        corrected = corrected_dir / source.name
        simulate_input(source, simulated, gt_dir=gt_dir, resolution_db=resolution, film=film)
        correct_input(simulated, corrected, film=film, max_rain_mmph=max_rain)
        corrected_files.append(corrected)
        print(f"Prepared noisy and corrected observations: {source.name}")

    solvers_raw: Any = config.get("solvers")
    if not solvers_raw:
        raise ValueError("Config must include one or more 'solvers' entries")
    parallel = config.get("parallel", {}) or {}
    patch_workers = max(1, int(parallel.get("patch_workers", 1)))
    timing = config.get("timing", {}) or {}
    resume = bool(config.get("resume", False)) and not bool(config.get("overwrite", False))

    # Import the canonical orchestrator after setting CODE_ROOT on sys.path.
    from batch_solve_multi import normalize_solvers_cfg, run_solver_batch

    failures = 0
    for solver in normalize_solvers_cfg(solvers_raw):
        label, solver_failures, completed = run_solver_batch(
            solver,
            est_files=corrected_files,
            base_dir=base_dir,
            patch_workers=patch_workers,
            solver_workers=1,
            timing_cfg=timing,
            config_path=config_path,
            resume=resume,
        )
        failures += int(solver_failures)
        print(f"{label}: completed {completed} patch run(s), failures={solver_failures}")
    if failures:
        print(f"Noisy batch completed with {failures} failed solver run(s).")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="Batch-solve YAML/JSON with noisy_simulation settings")
    args = parser.parse_args()
    return run(args.config)


if __name__ == "__main__":
    raise SystemExit(main())
