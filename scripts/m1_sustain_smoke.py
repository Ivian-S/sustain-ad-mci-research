#!/usr/bin/env python3
"""Run the PRE-QC M1 engineering smoke test on existing local E0 outputs."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

# Set thread limits before importing numerical libraries.
for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "results" / "data_audit"
RAW = BASE / "model_readiness" / "candidate_raw_model_inputs_private.csv"
COV = BASE / "e0_5_review" / "scan_covariates_private.csv"
OUT = BASE / "m1_smoke"
KEYS = ["ptid", "rid", "image_id", "fs_key"]
SHARED = ["diagnosis", "study_date", "fs_subject_dir"]
COVARIATES = ["age_T1", "sex_T1_raw"]
FEATURES = [
    "morph_bilateral_entorhinal_thickness_mm",
    "morph_bilateral_inferiortemporal_thickness_mm",
    "morph_bilateral_precuneus_thickness_mm",
    "morph_left_hippocampus_fraction_etiv",
]
QUOTAS = {"CU": 65, "MCI": 65, "Dementia": 30}
SEED = 20261124
HOLDOUT_FRACTION = 0.2
AGE_CENTER = 75
THRESHOLDS = [1, 2]
Z_MAX = 5
N_STARTPOINTS = 1
N_SUBTYPES = 1
N_MCMC = 200


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def records(raw_path, cov_path):
    def read(path, columns):
        frame = pd.read_csv(path, usecols=KEYS + SHARED + columns, dtype=str, keep_default_na=False)
        if frame.empty or not frame[KEYS + SHARED].ne("").all().all():
            raise ValueError("Empty input or missing scan identifiers")
        if any(not frame[col].is_unique for col in ("ptid", "rid", "fs_key")):
            raise ValueError("Input contains a repeated PTID, RID or FS key")
        return frame

    raw = read(raw_path, FEATURES)
    cov = read(cov_path, COVARIATES)
    joined = raw.merge(cov, on=KEYS, how="outer", suffixes=("", "_cov"), indicator=True,
                       validate="one_to_one")
    if len(joined) != len(raw) or not joined["_merge"].eq("both").all():
        raise ValueError("The two input tables have different participant/scan keys")
    for field in SHARED:
        if not joined[field].eq(joined[f"{field}_cov"]).all():
            raise ValueError(f"Scan metadata mismatch in {field}")
    if not pd.to_datetime(joined["study_date"], format="%Y-%m-%d", errors="raise").notna().all():
        raise ValueError("Missing scan date")
    columns = KEYS + ["diagnosis", "study_date"] + FEATURES + COVARIATES
    return joined[columns].sort_values("ptid", ignore_index=True)


def prepare(data):
    diagnoses = data["diagnosis"]
    if set(diagnoses) != set(QUOTAS):
        raise ValueError("Unexpected diagnosis groups")
    observed = data[FEATURES].astype(float).to_numpy()
    age = data["age_T1"].astype(float).to_numpy()
    sex = data["sex_T1_raw"].map({"M": 1, "F": 0}).to_numpy(dtype=float)
    if not np.isfinite(observed).all() or (observed <= 0).any():
        raise ValueError("Morphology must be finite and positive")
    if not np.isfinite(age).all() or (age <= 0).any() or not np.isfinite(sex).all():
        raise ValueError("Invalid age or sex")

    rng = np.random.default_rng(SEED)
    train, holdout, unused = [], [], []
    for group, quota in QUOTAS.items():
        indices = rng.permutation(np.flatnonzero(diagnoses.eq(group)))
        count = round(HOLDOUT_FRACTION * len(indices))
        if count == 0 or len(indices) - count < quota:
            raise ValueError(f"Insufficient candidates in the {group} group")
        holdout.extend(indices[:count])
        train.extend(indices[count:count + quota])
        unused.extend(indices[count + quota:])
    if len(set(train) | set(holdout) | set(unused)) != len(data):
        raise RuntimeError("Participant split is incomplete or overlapping")

    reference = [i for i in train if diagnoses.iat[i] == "CU"]
    design = np.column_stack((np.ones(len(data)), age - AGE_CENTER, sex))
    coefficients, _, rank, _ = np.linalg.lstsq(design[reference], observed[reference], rcond=None)
    if rank != design.shape[1] or len(reference) <= rank:
        raise ValueError("CU reference design is rank deficient or too small")
    residual = observed[reference] - design[reference] @ coefficients
    sd = np.sqrt(np.square(residual).sum(axis=0) / (len(reference) - rank))
    if not np.isfinite(sd).all() or (sd <= 0).any():
        raise ValueError("Invalid residual standard deviation in training CU")
    z_raw = (design[train] @ coefficients - observed[train]) / sd
    if not np.isfinite(z_raw).all():
        raise RuntimeError("Non-finite Z-score")
    z = np.clip(z_raw, 0, Z_MAX)
    pilot = data.iloc[train].reset_index(drop=True)
    for j, feature in enumerate(FEATURES):
        pilot[f"unclipped_z__{feature}"] = z_raw[:, j]
        pilot[f"z__{feature}"] = z[:, j]
    reference_model = {
        "features": FEATURES, "covariate_order": ["intercept", "age_T1_minus_75", "male"],
        "coefficients": coefficients.tolist(), "residual_sd": sd.tolist(),
        "residual_df": int(len(reference) - rank),
    }
    statistics = {
        "candidates": len(data), "train": dict(Counter(diagnoses.iloc[train])),
        "holdout": dict(Counter(diagnoses.iloc[holdout])), "unused_development": len(unused),
        "reference_cu": len(reference), "z_shape": list(z.shape),
        "below_zero_by_feature": (z_raw < 0).sum(axis=0).tolist(),
        "above_max_by_feature": (z_raw > Z_MAX).sum(axis=0).tolist(),
    }
    return pilot, data.iloc[holdout][KEYS + ["diagnosis", "study_date"]], z, reference_model, statistics


def fit(z, folder, zscore_class):
    n = len(z)
    events = z.shape[1] * len(THRESHOLDS)
    sustain_dir = folder / "sustain_fit"
    sustain_dir.mkdir()
    model = zscore_class(
        data=z, Z_vals=np.tile(THRESHOLDS, (z.shape[1], 1)),
        Z_max=np.full(z.shape[1], Z_MAX), biomarker_labels=FEATURES,
        N_startpoints=N_STARTPOINTS, N_S_max=N_SUBTYPES, N_iterations_MCMC=N_MCMC,
        output_folder=str(sustain_dir), dataset_name="m1_smoke",
        use_parallel_startpoints=False, seed=SEED,
    )
    start = monotonic()
    sequences, weights, subtype, p_subtype, stage, p_stage, posterior = model.run_sustain_algorithm(plot=False)
    seconds = monotonic() - start

    if sequences.shape != (N_SUBTYPES, events, N_MCMC) or not np.all(
        np.sort(sequences, axis=1) == np.arange(events)[None, :, None]
    ):
        raise RuntimeError("Invalid sampled event sequences")
    for early_event in range(z.shape[1]):
        early_pos = np.argmax(sequences == early_event, axis=1)
        late_pos = np.argmax(sequences == early_event + z.shape[1], axis=1)
        if not np.all(early_pos < late_pos):
            raise RuntimeError("A higher threshold precedes a lower threshold for the same feature")

    def check_probability(name, value, shape):
        if value.shape != shape or not np.isfinite(value).all() or (value < -1e-8).any() or (value > 1 + 1e-8).any():
            raise RuntimeError(f"Invalid {name} probabilities")

    check_probability("subtype mixtures", weights, (N_SUBTYPES, N_MCMC))
    check_probability("joint subtype/stage", posterior, (n, events + 1, N_SUBTYPES))
    if not np.allclose(weights.sum(axis=0), 1) or not np.allclose(posterior.sum(axis=(1, 2)), 1):
        raise RuntimeError("Model probabilities do not sum to one")
    check_probability("most likely subtype", p_subtype, (n, 1))
    check_probability("most likely stage", p_stage, (n, 1))
    if subtype.shape != (n, 1) or not np.all(subtype == 0):
        raise RuntimeError("Unexpected assigned subtype")
    if stage.shape != (n, 1) or not np.isin(stage, np.arange(events + 1)).all():
        raise RuntimeError("Invalid assigned stage")
    np.savez_compressed(folder / "posterior_private.npz", sequences=sequences, weights=weights,
                        joint_probability=posterior)
    assignments = dict(subtype=subtype.ravel().astype(int), subtype_probability=p_subtype.ravel(),
                       stage=stage.ravel().astype(int), stage_probability=p_stage.ravel())
    return assignments, {
        "fit_seconds": round(seconds, 3), "sampled_sequence_shape": list(sequences.shape),
        "mixture_weight_shape": list(weights.shape), "posterior_shape": list(posterior.shape),
        "stage_counts": np.bincount(assignments["stage"], minlength=events + 1).tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()

    model_info = None
    if not args.prepare_only:
        os.environ["MPLBACKEND"] = "Agg"
        from pySuStaIn.ZscoreSustain import ZscoreSustain
        dist = metadata.distribution("pySuStaIn")
        model_info = {"version": dist.version,
                      "source": json.loads(dist.read_text("direct_url.json") or "null")}

    os.umask(0o077)
    start = monotonic()
    mode = "prepare-only" if args.prepare_only else "fit"
    config = {
        "mode": mode, "scope": "PRE-QC engineering smoke test",
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "sha256": {path.name: sha256(path) for path in (RAW, COV, Path(__file__))},
        "versions": {"python": sys.version.split()[0], "numpy": np.__version__, "pandas": pd.__version__,
                     "pySuStaIn": model_info},
        "seed": SEED, "features": FEATURES, "training_counts": QUOTAS,
        "holdout_fraction": HOLDOUT_FRACTION, "age_center": AGE_CENTER,
        "z_clip": [0, Z_MAX], "z_thresholds": THRESHOLDS, "n_subtypes": N_SUBTYPES,
        "n_startpoints": N_STARTPOINTS, "n_mcmc": N_MCMC, "threads": 1,
    }
    if not args.prepare_only:
        config["installed_packages"] = dict(sorted(
            (dist.metadata["Name"], dist.version) for dist in metadata.distributions()
        ))
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_id = f"{stamp}_{mode}_{digest[:12]}"
    folder = OUT / run_id
    folder.mkdir(parents=True, exist_ok=False)
    write_json(folder / "config.json", config)
    print(f"Run {run_id} ({config['scope']})", flush=True)

    pilot, holdout, z, reference, stats = prepare(records(RAW, COV))
    pilot.to_csv(folder / "pilot_train_private.csv", index=False)
    holdout.to_csv(folder / "untouched_holdout_private.csv", index=False)
    write_json(folder / "CU_reference_private.json", reference)
    summary = {"run_id": run_id, "mode": mode, **stats}
    if not args.prepare_only:
        assignments, diagnostics = fit(z, folder, ZscoreSustain)
        pilot[KEYS].assign(**assignments).to_csv(folder / "pilot_train_stage_private.csv", index=False)
        summary.update(diagnostics)
    summary["wall_seconds"] = round(monotonic() - start, 3)
    write_json(folder / "summary_private.json", summary)
    safe = "M1 PRE-QC engineering smoke test\n" + json.dumps(summary, indent=2) + "\n"
    (folder / "shareable_summary.txt").write_text(safe, encoding="utf-8")
    print(safe, end="")


if __name__ == "__main__":
    main()
