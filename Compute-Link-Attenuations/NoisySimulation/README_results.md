# Noisy simulation results

This directory records the synthetic wet-antenna robustness runs for the 200-patch benchmark: 100 winter patches from `HundredPatches` and 100 summer patches from `June2023HundredPatches`.

## Processing performed

1. For every link, use the ground-truth rain rate in the grid cell containing each endpoint.
2. Convert each endpoint rain rate to a water-film thickness using the Leijnse thin-film power law, `d = gamma * R^delta`, with `gamma = 2.06e-5`, `delta = 0.24`, and rain in mm/h. Use each link's carrier frequency in the electromagnetic layer-transmission calculation. The configured antenna-cover assumptions are complex refractive index `1.73 + 0.014j`, cover thickness `1 mm`, and temperature `293 K` for modeled water permittivity.
3. Add the two endpoint model outputs to the benchmark ITU path attenuation and round the resulting observation to `0.1 dB`.
4. Correct each rounded observation by numerically solving the uniform-rain equation `A_obs = k(f) * L * R_eq^alpha(f) + 2 * A_antenna(R_eq; f)`. Export the corresponding rain-only path attenuation `k(f) * L * R_eq^alpha(f)` as the solver's link attenuation input, retaining link geometry.
5. Run IDW and the Convex Solver on those corrected inputs. Original benchmark inputs and solution directories are left intact; the noisy run writes to separate output directories.

This is a synthetic model-based robustness experiment. The endpoint rain rates in step 2 can differ, while the correction in step 4 assumes one uniform rate for both antenna terms and along the link.

## Output folders

Each folder contains one reconstruction solution per patch (`100` files each):

- `runs/solutions/sol_dir_idw_noisy` — winter IDW
- `runs/solutions/sol_dir_convex_noisy` — winter Convex Solver
- `runs/solutions/sol_dir_idw_june2023_noisy` — summer IDW
- `runs/solutions/sol_dir_convex_june2023_noisy` — summer Convex Solver

The per-patch and summary metric CSVs are in `results/`.

## Metrics across all 200 patches

Entries are mean +/- sample standard deviation across patch-level metrics. NRMSE and NBias are normalized by each patch's mean ground-truth rain rate; Pearson correlation is computed between the pixel maps within each patch.

| Setting | Method | NRMSE | NBias | Pearson r |
|---|---|---:|---:|---:|
| Noise-free baseline | IDW | 0.590 +/- 0.341 | 0.012 +/- 0.082 | 0.835 +/- 0.071 |
| Noise-free baseline | Convex Solver | 0.415 +/- 0.261 | 0.011 +/- 0.031 | 0.918 +/- 0.045 |
| Noisy simulation | IDW | 0.591 +/- 0.341 | 0.006 +/- 0.081 | 0.834 +/- 0.071 |
| Noisy simulation | Convex Solver | 0.418 +/- 0.261 | -0.001 +/- 0.031 | 0.917 +/- 0.046 |

The noise-free baseline values are from the project's original 200-patch benchmark summary. The noisy values are computed from the per-patch records in `results/noisy_metrics_per_patch_200.csv` and summarized in `results/noisy_metrics_summary_200.csv`.
