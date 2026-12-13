#!/usr/bin/env python3
"""E0.2 local validation: no SMB scan and no Excel re-read.

Reads the E0.2 local JSONL and candidate CSV, produces aggregate QA counts.
PRIVATE FILE: contains the project's workstation path; do not publish.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path('/icislab/volume2/changxukang/projects/SuStaIn')
OUT = ROOT / "results" / "data_audit" / "e0_2"
GROUPS = ("CU", "MCI", "Dementia")
SCOPES = ("fs_recon", "fs_processed", "t1_nii")
STRONG = {"image_id_path_candidate", "image_id_log_candidate"}

def read_json(path):
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as f:
        return json.load(f)

def jsonl(path, key):
    records = []
    seen = set()
    duplicates = 0
    invalid = 0
    if not path.is_file():
        return records, {"lines": 0, "duplicates": 0, "invalid": 0}
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                identifier = entry[key]
                if identifier in seen:
                    duplicates += 1
                    continue
                seen.add(identifier)
                records.append(entry)
            except (json.JSONDecodeError, KeyError, TypeError):
                invalid += 1
    return records, {
        "lines": len(records) + duplicates + invalid,
        "unique": len(records),
        "duplicates": duplicates,
        "invalid": invalid
    }

def nonblank(row, col):
    value = row.get(col)
    return value is not None and str(value).strip() not in ("", "None")

def yes(row, col):
    return str(row.get(col, "")).lower() in ("1", "true", "yes")

def distinct(rows, field):
    return len({r.get(field) for r in rows if nonblank(r, field)})

def valid_date(s):
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None

def main():
    candidate_path = OUT / "fs_t1_clinical_candidates.csv"
    if not candidate_path.is_file():
        sys.exit("STOP: E0.2 candidate CSV is missing.")
    with candidate_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    fs, fsmeta = [], {}
    for scope in SCOPES[:2]:
        recs, meta = jsonl(OUT / ("index_" + scope + ".jsonl"), "subject_dir")
        fs.extend(recs)
        fsmeta[scope] = meta
    t1, t1meta = jsonl(OUT / "index_t1_nii.jsonl", "path")
    states = {
        scope: read_json(OUT / ("state_" + scope + ".json"))
        for scope in SCOPES
    }
    strong = [r for r in rows if r.get("source_match_level") in STRONG]
    clinical_ok = [
        r for r in strong if yes(r, "fs_complete_triple") and
        r.get("visit_match_status") == "date_window_candidate"
    ]
    rel = defaultdict(set)
    for r in rows:
        if nonblank(r, "ptid") and nonblank(r, "image_id"):
            rel[r["image_id"]].add(r["ptid"])
    image_id_multipatient = sum(len(s) > 1 for s in rel.values())
    cross_labels = defaultdict(set)
    for r in clinical_ok:
        if r.get("diagnosis") in GROUPS:
            cross_labels[r["ptid"]].add(r["diagnosis"])

    # If a source log names a different image ID, it is at least a conflict
    # that should be reviewed, even when that ID is absent from the workbook.
    log_conflict = []
    log_present = []
    for r in rows:
        raw = (r.get("fs_image_id_log") or "").strip()
        if raw:
            log_present.append(r)
            ids = set(raw.split("|"))
            if r.get("image_id") not in ids:
                log_conflict.append(r)

    t1shape = Counter()
    by_both = defaultdict(int)
    by_id_only = defaultdict(int)
    for obj in t1:
        ps = obj.get("ptids") or []
        ii = obj.get("image_ids_path") or []
        if ps and ii:
            t1shape["both_ptid_image_id"] += 1
        elif ii:
            t1shape["image_id_only"] += 1
        elif ps:
            t1shape["ptid_only"] += 1
        else:
            t1shape["neither_token"] += 1
        if len(ps) == 1 and len(ii) == 1:
            by_both[(ps[0], ii[0])] += 1
        elif len(ps) == 0 and len(ii) == 1:
            by_id_only[ii[0]] += 1

    with_exact_nii, with_idonly_nii, without_nii, multiple_nii = [], [], [], []
    for r in strong:
        key = (r.get("ptid"), r.get("image_id"))
        n = by_both.get(key, 0)
        idonly = by_id_only.get(key[1], 0)
        if n:
            with_exact_nii.append(r)
        elif idonly and len(rel.get(key[1], set())) == 1:
            with_idonly_nii.append(r)
        else:
            without_nii.append(r)
        if n + idonly > 1:
            multiple_nii.append(r)

    groups = {}
    for g in GROUPS:
        g_rows = [r for r in clinical_ok if r.get("diagnosis") == g]
        m = [r for r in g_rows if nonblank(r, "MMSE")]
        f = [r for r in g_rows if yes(r, "MMSE_followup_ge_6m")]
        both = [r for r in g_rows if nonblank(r, "MMSE")
                and yes(r, "MMSE_followup_ge_6m")]
        groups[g] = {
            "clinical_subjects": distinct(g_rows, "ptid"),
            "baseline_MMSE_subjects": distinct(m, "ptid"),
            "future_MMSE_flag_subjects": distinct(f, "ptid"),
            "same_row_baseline_and_6m_flag_subjects": distinct(both, "ptid"),
            "same_row_baseline_and_6m_flag_rows": len(both),
            "diagnosis_within_30d_subjects": distinct([
                r for r in g_rows if nonblank(r, "diagnosis_delta_days")
                and abs(int(r["diagnosis_delta_days"])) <= 30
            ], "ptid"),
            "baseline_MMSE_within_30d_subjects": distinct([
                r for r in m if nonblank(r, "MMSE_delta_days")
                and abs(int(r["MMSE_delta_days"])) <= 30
            ], "ptid"),
            "fs_core_mri_files_present_subjects": distinct([
                r for r in g_rows if yes(r, "fs_has_norm")
                and yes(r, "fs_has_aparc_aseg") and yes(r, "fs_has_lh_white")
            ], "ptid"),
        }

    by_status = Counter(r.get("visit_match_status") or "missing" for r in rows)
    levels = Counter(r.get("source_match_level") or "missing" for r in rows)
    incomplete_states = [s for s, d in states.items()
                         if not d.get("complete", False)]
    checkpoint_compare = {
        s: {
            "checkpoint_records_written": states[s].get("records_written"),
            "unique_index_records": fsmeta.get(s, t1meta).get("unique", 0),
            "index_duplicate_lines": fsmeta.get(s, t1meta).get("duplicates", 0),
            "index_invalid_lines": fsmeta.get(s, t1meta).get("invalid", 0),
            "checkpoint_pending_dirs": len(states[s].get("pending", [])),
            "scan_errors": states[s].get("errors", 0)
        } for s in SCOPES
    }
    anomalies = []
    for scope, d in checkpoint_compare.items():
        if d["checkpoint_records_written"] != d["unique_index_records"]:
            anomalies.append(scope + ": checkpoint/index count mismatch")
        if d["index_duplicate_lines"] or d["index_invalid_lines"]:
            anomalies.append(scope + ": duplicate/invalid JSONL lines")
        if d["scan_errors"]:
            anomalies.append(scope + ": scan I/O errors; index may be incomplete")
    if log_conflict:
        anomalies.append("FS log and matched Image ID disagree for some candidates")
    if image_id_multipatient:
        anomalies.append("Image ID reused across multiple candidate PTIDs")
    if sum(len(labels) > 1 for labels in cross_labels.values()):
        anomalies.append("Same PTID appears in multiple dated diagnostic groups")
    if incomplete_states:
        anomalies.append("Some scan scopes are still incomplete")

    result = {
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "scope_complete": {s: d.get("complete", False) for s, d in states.items()},
        "index_integrity": checkpoint_compare,
        "total_candidate_rows": len(rows),
        "unique_candidate_ptids": distinct(rows, "ptid"),
        "unique_candidate_fs_dirs": distinct(rows, "fs_subject_dir"),
        "strong_image_id_rows": len(strong),
        "strong_image_id_unique_ptids": distinct(strong, "ptid"),
        "clinical_ok_strong_rows": len(clinical_ok),
        "clinical_ok_strong_ptids": distinct(clinical_ok, "ptid"),
        "visit_match_status_rows": dict(by_status),
        "match_level_rows": dict(levels),
        "group_overlap_ptids": sum(len(v) > 1 for v in cross_labels.values()),
        "image_ids_multiple_ptids": image_id_multipatient,
        "log_ids_present_rows": len(log_present),
        "log_image_id_mismatch_rows": len(log_conflict),
        "t1_nii_index_pattern": dict(t1shape),
        "t1_nii_strong_candidate_rows": {
            "ptid_and_image_id_path_both_match": len(with_exact_nii),
            "image_id_only_unambiguous_in_candidates": len(with_idonly_nii),
            "no_corresponding_indexed_t1_path": len(without_nii),
            "multiple_t1_path_candidates": len(multiple_nii),
        },
        "groups": groups,
        "anomalies_or_cautions": anomalies,
        "interpretation": [
            "Baseline+future count is same-row intersection, still pre-QC.",
            "T1 NIfTI matches are path-token candidates, not voxel/content verification.",
            "Image ID reuse evaluated only among current candidates.",
            "Incomplete scope means lower bounds on discovered subjects.",
            "Clinical labels may evolve over time; overlapping CU/MCI subjects are not necessarily errors."
        ],
    }
    (OUT / "e0_2_validation_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "E0.2 VALIDATION (aggregate only; no identifiers / server paths)",
        "Run UTC: " + result["run_utc"],
        "Scan complete: " + json.dumps(result["scope_complete"]),
        "Index integrity: " + json.dumps(checkpoint_compare, ensure_ascii=False),
        "FS-to-T1 clinical candidate rows: " + str(len(rows)),
        "Unique PTIDs in any candidate: " + str(result["unique_candidate_ptids"]),
        "Matched source levels: " + json.dumps(dict(levels)),
        "Clinical visit statuses: " + json.dumps(dict(by_status)),
        "Strong image-id candidates with dated diagnosis and cognition: "
             + str(len(clinical_ok)) + " rows / " +
             str(distinct(clinical_ok, "ptid")) + " distinct PTIDs",
        "Source log image ID: present_rows=" + str(len(log_present)) +
            ", mismatch_rows=" + str(len(log_conflict)),
        "T1 NIfTI path ID patterns: " +
             json.dumps(dict(t1shape), ensure_ascii=False),
        "Strong candidates with candidate NIfTI paths: " +
             json.dumps(result["t1_nii_strong_candidate_rows"], ensure_ascii=False),
        "Same PTID with multiple dated diagnoses: " +
             str(result["group_overlap_ptids"]),
    ]
    for group, info in groups.items():
        lines.append(group + ": " + json.dumps(info, ensure_ascii=False))
    lines.append("CAUTIONS: " + json.dumps(anomalies, ensure_ascii=False))
    lines.append("Pre-QC only: no confirmed FS input provenance or final cohort.")
    (OUT / "e0_2_validation_summary.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))

if __name__ == "__main__":
    main()
