#!/usr/bin/env python3
"""E0.2: resumable, directory-scoped FS/T1 index + source-specific clinical join.

Uses known paths from LOCAL_ENV_PRIVATE.md. LOCAL PRIVATE SCRIPT -- do not git add.
No full raw_data scan, FreeSurfer processing, or SuStaIn training.
All subject-level outputs remain under ignored results/data_audit/e0_2/.
A matching image ID in a path/log is CANDIDATE evidence, not proven provenance/QC.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict, deque
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time

ROOT = Path('/icislab/volume2/changxukang/projects/SuStaIn')
ADNI = Path('/home/icis_cxk/adni_remote/GeXinting/ADNI')
XLSX = Path('/icislab/volume2/changxukang/projects/SuStaIn/data/all.xlsx')
OUT = ROOT / "results" / "data_audit" / "e0_2"
sys.path.insert(0, str(ROOT / "scripts"))
PTID_RE = re.compile(r"(?<![A-Za-z0-9])(\d{3}_S_\d{4,5})(?![A-Za-z0-9])", re.I)
IID_RE = re.compile(r"(?<![A-Za-z0-9])I(\d{4,9})(?!\d)", re.I)
DATE_RE = re.compile(r"(?<!\d)(20\d\d)[-_/](\d\d)[-_/](\d\d)(?!\d)")
TRIPLE = {"aseg.stats", "lh.aparc.stats", "rh.aparc.stats"}
SCOPE_PATHS = {
    "fs_recon": ADNI / "recon_all_new",
    "fs_processed": ADNI / "processed_data",
    "t1_nii": ADNI / "data" / "T1_nii",
}
COG = {
    "MMSE": ("RID_MMSE", "VISDATE_MMSE", "MMSCORE_MMSE", 0, 30),
    "ADAS13": ("RID_ADAS", "VISDATE_ADAS", "TOTAL13_ADAS", 0, 85),
    "CDRSB": ("RID_CDR", "VISDATE_CDR", "CDRSB_CDR", 0, 18),
}
CSV_FIELDS = [
    "fs_scope", "fs_subject_dir", "fs_complete_triple",
    "fs_has_norm", "fs_has_aparc_aseg", "fs_has_lh_white",
    "fs_ptid_status", "fs_image_id_path", "fs_image_id_log",
    "source_match_level", "candidate_scan_count",
    "ptid", "rid", "image_id", "study_date",
    "image_id_other_dates", "t1_nii_path_count",
    "diagnosis", "diagnosis_date", "diagnosis_source", "diagnosis_delta_days",
    "MMSE", "MMSE_date", "MMSE_delta_days",
    "ADAS13", "ADAS13_date", "ADAS13_delta_days",
    "CDRSB", "CDRSB_date", "CDRSB_delta_days",
    "index_date", "MMSE_followup_ge_6m", "MMSE_around_12m",
    "MMSE_around_24m", "visit_match_status"
]

def safe_write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def tokens(s):
    p = {m.group(1).upper() for m in PTID_RE.finditer(str(s))}
    i = {"I" + str(int(m.group(1))) for m in IID_RE.finditer(str(s))}
    return sorted(p), sorted(i)

def path_date_hints(s):
    out = set()
    for match in DATE_RE.finditer(str(s)):
        try:
            from datetime import date
            out.add(date(*map(int, match.groups())).isoformat())
        except ValueError:
            pass
    return sorted(out)

def read_log_image_ids(subject_path):
    p = subject_path / "scripts" / "recon-all.log"
    if not p.is_file():
        return []
    try:
        # Only a short excerpt, and only for a detected FS stats directory.
        with p.open("r", encoding="utf-8", errors="ignore") as f:
            sample = f.read(64 * 1024)
        return tokens(sample)[1]
    except OSError:
        return []

def fs_record(scope, root, stats_dir, filenames):
    subject = stats_dir.parent
    rel = subject.relative_to(root).as_posix()
    ptids, ids_path = tokens(rel)
    ids_log = read_log_image_ids(subject)
    return {
        "scope": scope, "subject_dir": str(subject),
        "stats_dir": str(stats_dir),
        "complete_triple": TRIPLE.issubset(filenames),
        "present_stats": sorted(TRIPLE & filenames),
        "ptids": ptids, "image_ids_path": ids_path,
        "image_ids_log": ids_log, "path_date_hints": path_date_hints(rel),
        "has_norm": (subject / "mri" / "norm.mgz").is_file(),
        "has_aparc_aseg": (subject / "mri" / "aparc+aseg.mgz").is_file(),
        "has_lh_white": (subject / "surf" / "lh.white").is_file(),
        "has_orig_mgz": (subject / "mri" / "orig.mgz").is_file(),
        "has_orig_001_mgz": (subject / "mri" / "orig" / "001.mgz").is_file(),
    }

def image_record(scope, root, path):
    rel = path.relative_to(root).as_posix()
    ps, ids = tokens(rel)
    return {"scope": scope, "path": str(path), "ptids": ps,
            "image_ids_path": ids, "path_date_hints": path_date_hints(rel)}

def read_jsonl(path, key):
    result = {}
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try:
                    obj = json.loads(line)
                    result[obj[key]] = obj
                except (ValueError, KeyError):
                    raise RuntimeError("Corrupt index JSONL: " + path.name)
    return list(result.values())

def scan_scope(scope, max_seconds, max_dirs):
    root = SCOPE_PATHS[scope]
    state_file = OUT / f"state_{scope}.json"
    index_file = OUT / f"index_{scope}.jsonl"
    if state_file.is_file():
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if state.get("root") != str(root):
            raise RuntimeError("Scope root changed; inspect state before continuing.")
        queue = deque(state["pending"])
        if state.get("complete"):
            return state
    else:
        if index_file.is_file():
            raise RuntimeError("Existing index without checkpoint: inspect before continuing.")
        state = {"root": str(root), "complete": False,
                 "scanned_dirs": 0, "observed_entries": 0,
                 "records_written": 0, "errors": 0, "pending": ["."]}
        queue = deque(["."])
    if not root.is_dir():
        state["root_missing"] = True
        state["pending"] = []
        state["complete"] = True
        safe_write_json(state_file, state)
        return state

    started = time.monotonic()
    dirs_this_run = 0
    with index_file.open("a", encoding="utf-8") as output:
        while queue and dirs_this_run < max_dirs and time.monotonic()-started < max_seconds:
            relative = queue.popleft()
            current = root if relative == "." else root / relative
            try:
                with os.scandir(current) as it:
                    entries = list(it)
            except OSError:
                state["errors"] += 1
                # Do not silently count an unreadable directory as complete.
                # Record it and proceed with the rest; summary is incomplete if errors > 0.
                continue
            state["scanned_dirs"] += 1
            dirs_this_run += 1
            state["observed_entries"] += len(entries)
            filenames = set()
            children = []
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if scope.startswith("fs_") and current.name == "stats":
                            continue
                        if scope.startswith("fs_") and entry.name in (
                            "mri", "surf", "scripts", "label", "touch", "tmp"):
                            continue
                        children.append(entry.name)
                    elif entry.is_file(follow_symlinks=False):
                        filenames.add(entry.name)
                        if scope == "t1_nii" and entry.name.lower().endswith(
                            (".nii", ".nii.gz")
                        ):
                            record = image_record(scope, root, Path(entry.path))
                            output.write(json.dumps(record, ensure_ascii=False) + "\n")
                            state["records_written"] += 1
                except OSError:
                    state["errors"] += 1
            if scope.startswith("fs_") and current.name == "stats":
                if TRIPLE & filenames:
                    rec = fs_record(scope, root, current, filenames)
                    output.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    state["records_written"] += 1
                children = []
            for child in sorted(children):
                queue.append(
                    child if relative == "." else relative + "/" + child
                )
            if dirs_this_run % 200 == 0:
                output.flush()
                state["pending"] = list(queue)
                safe_write_json(state_file, state)
        output.flush()
        state["pending"] = list(queue)
        state["complete"] = len(queue) == 0 and state["errors"] == 0
        safe_write_json(state_file, state)
    return state

def make_clinical_index():
    import openpyxl
    from adni_match_audit_v3 import (
        clean, norm_rid, norm_ptid, parse_date, valid_score, choose_diag, closest
    )
    w = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    ws = w.worksheets[0]
    ws.reset_dimensions()
    it = ws.iter_rows(values_only=True)
    headers = [clean(v) for v in next(it)]
    ci = {v: i for i, v in enumerate(headers)}
    required = [
        "RID_reg", "PTID_reg", "Subject ID_T1",
        "Study Date_T1", "Image ID_T1",
        "RID_DXSUM", "EXAMDATE_DXSUM",
        "RID_MMSE", "VISDATE_MMSE", "MMSCORE_MMSE"
    ]
    if any(k not in ci for k in required):
        raise RuntimeError("Required clinical workbook column missing")
    p2r, r2p = defaultdict(set), defaultdict(set)
    scans = {}
    diagnoses = defaultdict(dict)
    cogs = {name: defaultdict(dict) for name in COG}
    counts = Counter()
    for vals in it:
        counts["rows_read"] += 1
        def get(name):
            j = ci.get(name)
            return vals[j] if j is not None and j < len(vals) else None
        rid, ptid = norm_rid(get("RID_reg")), norm_ptid(get("PTID_reg"))
        if rid and ptid:
            p2r[ptid].add(rid)
            r2p[rid].add(ptid)
        subject = norm_ptid(get("Subject ID_T1"))
        sid = get("Image ID_T1")
        iid = normalize_image_id(sid)
        scan_date = parse_date(get("Study Date_T1"), w.epoch)
        if subject and iid and scan_date:
            key = (subject, iid, scan_date.isoformat())
            scans[key] = {
                "ptid": subject, "image_id": iid,
                "study_date": scan_date,
            }
        elif subject:
            counts["t1_rows_missing_iid_or_date"] += 1

        did = norm_rid(get("RID_DXSUM"))
        ddate = parse_date(get("EXAMDATE_DXSUM"), w.epoch)
        diag, origin = choose_diag(get)
        if did and ddate and diag:
            diagnoses[did][(ddate, diag)] = (ddate, diag, origin)
        for name, (rfield, dfield, vfield, lo, hi) in COG.items():
            crid = norm_rid(get(rfield))
            cdate = parse_date(get(dfield), w.epoch)
            score = valid_score(get(vfield), lo, hi)
            if crid and cdate and score is not None:
                cogs[name][crid][(cdate, score)] = (cdate, score)
    w.close()
    mapping = {
        p: next(iter(rs))
        for p, rs in p2r.items()
        if len(rs) == 1 and len(r2p[next(iter(rs))]) == 1
    }
    scans_by_ptid = defaultdict(list)
    for s in scans.values():
        scans_by_ptid[s["ptid"]].append(s)
    image_date_mapping = defaultdict(set)
    for s in scans.values():
        image_date_mapping[(s["ptid"], s["image_id"])].add(s["study_date"])
    clinical = defaultdict(list)
    for ptid, ss in scans_by_ptid.items():
        rid = mapping.get(ptid)
        for s in sorted(ss, key=lambda x: (x["study_date"], x["image_id"])):
            d = s["study_date"]
            data = dict(ptid=ptid, rid=rid, image_id=s["image_id"],
                        study_date=d.isoformat(),
                        image_id_other_dates=int(
                            len(image_date_mapping[(ptid, s["image_id"])]) > 1))
            if not rid:
                data["visit_match_status"] = "unresolved_identity"
                clinical[ptid].append(data)
                continue
            dx = closest(list(diagnoses[rid].values()), d, 180)
            if dx:
                data.update(diagnosis=dx[1],
                            diagnosis_date=dx[0].isoformat(),
                            diagnosis_source=dx[2],
                            diagnosis_delta_days=(dx[0]-d).days)
            base_dates = []
            for name in COG:
                base = closest(list(cogs[name][rid].values()), d, 90)
                if base:
                    data[name] = base[1]
                    data[name+"_date"] = base[0].isoformat()
                    data[name+"_delta_days"] = (base[0]-d).days
                    base_dates.append(base[0])
            if dx and base_dates:
                # Include diagnosis date as a label-available time, if used.
                index = max([d, dx[0], *base_dates])
                data["index_date"] = index.isoformat()
                mmse = list(cogs["MMSE"][rid].values())
                days = [(md-index).days for md,_ in mmse]
                data["MMSE_followup_ge_6m"] = int(any(x >= 180 for x in days))
                data["MMSE_around_12m"] = int(any(180 <= x <= 545 for x in days))
                data["MMSE_around_24m"] = int(any(550 <= x <= 910 for x in days))
                data["visit_match_status"] = "date_window_candidate"
            else:
                data["visit_match_status"] = (
                    "no_diagnosis_within_180d" if dx is None
                    else "no_cognition_within_90d"
                )
            clinical[ptid].append(data)
    return clinical, {
        "clinical_rows_read": counts["rows_read"],
        "unique_scans_with_id_and_date": len(scans),
        "mapped_ptids": len(mapping),
        "unmapped_scan_ptids": sum(p not in mapping for p in scans_by_ptid),
        "image_ids_with_multiple_dates": sum(
            len(ds) > 1 for ds in image_date_mapping.values()
        ),
    }

def normalize_image_id(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if re.fullmatch(r"\d{1,10}(\.0)?", s):
        return "I" + str(int(float(s)))
    if re.fullmatch(r"[Ii]\d{1,10}", s):
        return "I" + str(int(s[1:]))
    return None

def build_join():
    clinical, cmeta = make_clinical_index()
    fs = []
    scope_states = {}
    for scope in SCOPE_PATHS:
        state_file = OUT / f"state_{scope}.json"
        scope_states[scope] = (
            json.loads(state_file.read_text(encoding="utf-8"))
            if state_file.is_file() else {"complete": False}
        )
        if scope.startswith("fs_"):
            fs.extend(read_jsonl(OUT / f"index_{scope}.jsonl", "subject_dir"))
    t1_files = read_jsonl(OUT / "index_t1_nii.jsonl", "path")
    t1_by_ptid_iid = defaultdict(list)
    for f in t1_files:
        if len(f["ptids"]) == 1 and len(f["image_ids_path"]) == 1:
            t1_by_ptid_iid[
                (f["ptids"][0], f["image_ids_path"][0])
            ].append(f["path"])

    merged = []
    states = Counter()
    for record in fs:
        fs_ptids = record["ptids"]
        fs_ids_path = set(record["image_ids_path"])
        fs_ids_log = set(record["image_ids_log"])
        if not record["complete_triple"]:
            states["incomplete_fs_stats"] += 1
        if len(fs_ptids) != 1:
            states["fs_unresolved_ptid"] += 1
            continue
        ptid = fs_ptids[0]
        scans = clinical.get(ptid, [])
        known_ids = {s["image_id"] for s in scans}
        path_matches = fs_ids_path & known_ids
        log_matches = fs_ids_log & known_ids
        if fs_ids_path and not path_matches:
            level, eligible = "path_id_not_in_xlsx", []
        elif len(path_matches) > 1:
            level, eligible = "multiple_path_ids", [
                s for s in scans if s["image_id"] in path_matches
            ]
        elif len(path_matches) == 1:
            idmatch = next(iter(path_matches))
            if log_matches and idmatch not in log_matches:
                level = "path_log_id_conflict"
            else:
                level = "image_id_path_candidate"
            eligible = [s for s in scans if s["image_id"] == idmatch]
        elif len(log_matches) == 1:
            level = "image_id_log_candidate"
            idmatch = next(iter(log_matches))
            eligible = [s for s in scans if s["image_id"] == idmatch]
        elif log_matches:
            level, eligible = "multiple_log_ids", [
                s for s in scans if s["image_id"] in log_matches
            ]
        else:
            level, eligible = "ptid_only_unresolved", scans
        states[level] += 1
        if not eligible:
            continue
        for s in eligible:
            row = dict(s)
            row.update({
                "fs_scope": record["scope"],
                "fs_subject_dir": record["subject_dir"],
                "fs_complete_triple": record["complete_triple"],
                "fs_has_norm": record["has_norm"],
                "fs_has_aparc_aseg": record["has_aparc_aseg"],
                "fs_has_lh_white": record["has_lh_white"],
                "fs_ptid_status": "unique",
                "fs_image_id_path": "|".join(sorted(fs_ids_path)),
                "fs_image_id_log": "|".join(sorted(fs_ids_log)),
                "source_match_level": level,
                "candidate_scan_count": len(eligible),
                "t1_nii_path_count": len(t1_by_ptid_iid[
                    (ptid, s["image_id"])]),
            })
            merged.append(row)

    with (OUT / "fs_t1_clinical_candidates.csv").open(
        "w", encoding="utf-8", newline=""
    ) as f:
        writer = csv.DictWriter(f, CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(merged)

    random_seed = 20261120
    rand = random.Random(random_seed)
    sample = []
    for group in ("CU", "MCI"):
        matching = [
            r for r in merged
            if r.get("diagnosis") == group
            and r.get("visit_match_status") == "date_window_candidate"
            and r.get("fs_complete_triple")
        ]
        matching.sort(key=lambda r: (
            r["source_match_level"] not in
            ("image_id_path_candidate", "image_id_log_candidate"),
            r["ptid"], r["image_id"], r["fs_subject_dir"]
        ))
        strong = [r for r in matching if r["source_match_level"] in
                  ("image_id_path_candidate", "image_id_log_candidate")]
        other = [r for r in matching if r not in strong]
        rand.shuffle(strong)
        rand.shuffle(other)
        seen_people = set()
        for r in strong + other:
            if r["ptid"] in seen_people:
                continue
            sample.append(r)
            seen_people.add(r["ptid"])
            if len(seen_people) == 10:
                break
    with (OUT / "qc_review_sample_20.csv").open(
        "w", encoding="utf-8", newline=""
    ) as f:
        writer = csv.DictWriter(f, CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sample)

    complete_fs = [r for r in fs if r.get("complete_triple")]
    level_by_group = {}
    for label in ("CU", "MCI", "Dementia"):
        rows = [r for r in merged if
                r.get("diagnosis") == label and
                r.get("fs_complete_triple") and
                r.get("visit_match_status") == "date_window_candidate"]
        strong = [r for r in rows if r["source_match_level"] in
                  ("image_id_path_candidate", "image_id_log_candidate")]
        level_by_group[label] = {
            "subjects_any_fs_candidate": len({r["ptid"] for r in rows}),
            "subjects_image_id_candidate": len({r["ptid"] for r in strong}),
            "subjects_image_id_candidate_MMSE_baseline": len({
                r["ptid"] for r in strong if r.get("MMSE") is not None
            }),
            "subjects_image_id_candidate_MMSE_6m_followup": len({
                r["ptid"] for r in strong
                if r.get("MMSE_followup_ge_6m")
            }),
            "subject_counts_not_final_qc": True,
        }
    safe = {
        "script": "e0_2_targeted_index_match_0.2.0",
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "clinical": cmeta,
        "scope": {
            scope: {k: v for k, v in state.items()
                    if k in ("complete", "scanned_dirs", "observed_entries",
                             "records_written", "errors", "root_missing")}
            for scope, state in scope_states.items()
        },
        "index": {"fs_index_directories": len(fs),
                  "fs_complete_stats_triples": len(complete_fs),
                  "t1_nii_files_seen": len(t1_files)},
        "source_match_levels_per_fs_directory": dict(states),
        "candidates": {"fs_to_T1_clinical_candidate_rows": len(merged),
                       "qc_sample_rows": len(sample),
                       "groups": level_by_group},
        "limits": [
            "IMAGE_ID paths/logs imply candidate source identity, not verified recon input.",
            "PTID-only matches are unresolved and must not enter final cohort.",
            "Clinical diagnosis coding is provisional and may require ADNI-phase check.",
            "No FreeSurfer segmentation/image QC performed.",
            "Incomplete scopes give partial, non-final coverage counts.",
            "T1_nii scope does not exhaust raw_data or other T1 locations.",
        ],
    }
    safe_write_json(OUT / "aggregate_summary.json", safe)
    lines = [
        "E0.2 TARGETED INDEX/MATCH: provisional aggregate",
        "Run UTC: " + safe["run_utc"],
        "Scope status (must be complete for exhaustive counts):",
    ]
    for scope, st in safe["scope"].items():
        lines.append("  " + scope + ": complete=" +
                     str(st.get("complete", False)) +
                     " scanned_dirs=" + str(st.get("scanned_dirs", 0)) +
                     " seen=" + str(st.get("observed_entries", 0)) +
                     " errors=" + str(st.get("errors", 0)))
    lines += [
        "FS indexed directories: " + str(len(fs)),
        "FS complete stats triples: " + str(len(complete_fs)),
        "T1 NIfTI found in scoped directory: " + str(len(t1_files)),
        "FS source match levels: " + json.dumps(dict(states), ensure_ascii=False),
        "FS-T1-clinical candidate rows: " + str(len(merged)),
        "Sample QC rows: " + str(len(sample)),
        "Clinical rows read: " + str(cmeta["clinical_rows_read"]),
        "Distinct T1 (PTID, ImageID, study date): " +
        str(cmeta["unique_scans_with_id_and_date"]),
    ]
    for label, group in level_by_group.items():
        lines.append(label + " candidate coverage: " +
                     json.dumps(group, ensure_ascii=False))
    lines += [
        "WARNING: These counts are PRE-QC and NOT the final SuStaIn cohort.",
        "Subject-level data are in local ignored e0_2/ CSV/JSONL only.",
    ]
    (OUT / "shareable_summary.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds-per-scope", type=int, default=240)
    p.add_argument("--max-dirs-per-scope", type=int, default=80000)
    p.add_argument("--no-scan", action="store_true",
                   help="Use existing checkpoints/index only; rebuild clinical join")
    p.add_argument("--scope", choices=(*SCOPE_PATHS, "all"), default="all")
    a = p.parse_args()
    if not (ROOT / "scripts" / "adni_match_audit_v3.py").is_file():
        sys.exit("STOP: expected project script adni_match_audit_v3.py missing.")
    check = subprocess.run(
        ["git", "check-ignore", "-q", "--",
         "results/data_audit/e0_2/fs_t1_clinical_candidates.csv"],
        cwd=ROOT, capture_output=True
    )
    if check.returncode != 0:
        sys.exit("STOP: E0.2 local output is not Git-ignored.")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.no_scan:
        scopes = SCOPE_PATHS if a.scope == "all" else (a.scope,)
        for scope in scopes:
            stat = scan_scope(scope, a.seconds_per_scope, a.max_dirs_per_scope)
            print("Scope", scope, "complete=", stat["complete"],
                  "dirs=", stat["scanned_dirs"], "errors=", stat["errors"],
                  flush=True)
    build_join()

if __name__ == "__main__":
    main()
