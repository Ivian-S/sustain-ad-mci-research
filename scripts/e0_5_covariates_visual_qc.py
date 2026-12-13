#!/usr/bin/env python3
"""E0.5: Covariates exact join + selected FreeSurfer QC render (headless).

Place in scripts/ and run from any cwd:
  conda run --no-capture-output -n sustain-audit python -u \
      scripts/e0_5_covariates_visual_qc.py

This uses existing local E0 outputs, not new MRI scans or SuStaIn training.
Output directory: results/data_audit/e0_5_review/
Age and sex are matched to exact (PTID, Image ID, study date) T1 records.
SITEID_reg is associated only with RID_reg within the same registry source.
Education is reported only provisionally when aligned with RID_reg; this
must be validated against the clinical table's construction provenance.
No missing covariate is silently imputed. No auto-exclusion based on QC.
Manual QC should include white/pial surfaces in Freeview, not just MGZ slices.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import time

ROOT = Path("/icislab/volume2/changxukang/projects/SuStaIn")
BASE = ROOT / "results" / "data_audit"
E04 = BASE / "e0_4" / "selected_baseline_private.csv"
QC_INPUT = BASE / "model_readiness" / "visual_qc_priority_private.csv"
XLSX = ROOT / "data" / "all.xlsx"
OUT = BASE / "e0_5_review"
IMAGES = OUT / "qc_montages"
KEY = ("ptid", "image_id", "study_date")
RESULT_COLUMNS = [
    "ptid", "rid", "image_id", "study_date", "diagnosis",
    "fs_key", "fs_subject_dir",
    "age_T1", "sex_T1_raw", "site_reg", "education_reg_candidate",
    "t1_source_records", "age_conflict", "sex_conflict",
    "site_conflict", "education_conflict", "covariate_match_status",
]
RATING_COLUMNS = [
    "qc_number", "fs_key", "image_id", "render_status",
    "mri_volumes_present", "white_pial_surfaces_present",
    "overlay_alignment_checked", "brainmask_skullstrip_rating",
    "aseg_hippocampus_rating", "white_pial_surface_rating",
    "overall_rating", "review_notes",
]

def normalize_ptid(v):
    s = str(v or "").strip().upper()
    if s.startswith("ADNI_"):
        s = s[5:]
    return s if re.fullmatch(r"\d{3}_S_\d{4,5}", s) else None

def normalize_iid(v):
    s = str(v or "").strip()
    if re.fullmatch(r"[iI]?\d{1,10}(?:\.0)?", s):
        s = s.lstrip("Ii")
        try:
            return "I" + str(int(float(s)))
        except (TypeError, ValueError):
            return None
    return None

def normalize_rid(v):
    s = str(v or "").strip()
    if re.fullmatch(r"\d{1,8}(?:\.0)?", s):
        return str(int(float(s)))
    return None

def norm_date(v, epoch):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)):
        try:
            from openpyxl.utils.datetime import from_excel
            d = from_excel(v, epoch=epoch)
            return (d.date() if isinstance(d,datetime) else d).isoformat()
        except (TypeError, ValueError, OverflowError):
            return None
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y",
                "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s,fmt).date().isoformat()
        except ValueError:
            continue
    return None

def normalize_value(v, mode):
    if v is None:
        return None
    s = str(v).strip()
    if s in ("", "-4", "nan", "NaN", "None", "NULL"):
        return None
    if mode in ("age", "education"):
        try:
            n = float(s)
            if not math.isfinite(n):
                return None
            if mode == "age" and not (18 <= n <= 120):
                return None
            if mode == "education" and not (0 <= n <= 40):
                return None
            return round(n, 5)
        except ValueError:
            return None
    return s.upper()

def unique_values(source, field, mode):
    found=set()
    for row in source:
        v = normalize_value(row.get(field),mode)
        if v is not None:
            found.add(v)
    return found

def choose(vals):
    return next(iter(vals)) if len(vals)==1 else None

def read_csv(path):
    if not path.is_file():
        raise RuntimeError("Missing existing E0 output: " + path.name)
    with path.open(newline="",encoding="utf-8") as f:
        return list(csv.DictReader(f))

def save_csv(path, rows, headers):
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w",newline="",encoding="utf-8") as f:
        w = csv.DictWriter(f,fieldnames=headers,extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp,path)

def save_json(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf-8")
    os.replace(tmp,path)

def extract_covariates(baselines):
    from openpyxl import load_workbook
    wanted_t1={
        (normalize_ptid(b["ptid"]),normalize_iid(b["image_id"]),
         norm_date(b["study_date"],None)) for b in baselines
    }
    wanted_rid={normalize_rid(b["rid"]) for b in baselines}
    t1rows=defaultdict(list)
    regrows=defaultdict(list)
    w=load_workbook(XLSX,read_only=True,data_only=True)
    ws=w.worksheets[0]
    ws.reset_dimensions()
    it=ws.iter_rows(values_only=True)
    hdr=[str(x).strip() if x is not None else "" for x in next(it)]
    index={v:i for i,v in enumerate(hdr)}
    needed=["Subject ID_T1","Image ID_T1","Study Date_T1","Age_T1","Sex_T1",
            "RID_reg","SITEID_reg"]
    missing=[k for k in needed if k not in index]
    if missing:
        w.close()
        raise RuntimeError("Missing source-specific columns: "+", ".join(missing))
    education_exists=("PTEDUCAT" in index)
    rows_seen=0
    for values in it:
        rows_seen+=1
        def get(col):
            pos=index.get(col)
            return values[pos] if pos is not None and pos<len(values) else None
        ptid=normalize_ptid(get("Subject ID_T1"))
        iid=normalize_iid(get("Image ID_T1"))
        d=norm_date(get("Study Date_T1"),w.epoch)
        k=(ptid,iid,d)
        if k in wanted_t1:
            t1rows[k].append({"age":get("Age_T1"),"sex":get("Sex_T1")})
        rid=normalize_rid(get("RID_reg"))
        if rid in wanted_rid:
            regrows[rid].append({
                "site":get("SITEID_reg"),
                "education":get("PTEDUCAT") if education_exists else None
            })
        if rows_seen%4000==0:
            print("Clinical rows scanned:",rows_seen,flush=True)
    w.close()
    result=[]
    flags=Counter()
    groups=defaultdict(Counter)
    age_values=[]
    sex_counts=Counter()
    for b in baselines:
        k=(normalize_ptid(b["ptid"]),normalize_iid(b["image_id"]),
           norm_date(b["study_date"],None))
        rid=normalize_rid(b["rid"])
        scans=t1rows.get(k,[])
        regs=regrows.get(rid,[])
        ages=unique_values(scans,"age","age")
        sexes=unique_values(scans,"sex","sex")
        sites=unique_values(regs,"site","site")
        educ=unique_values(regs,"education","education")
        age=choose(ages); sex=choose(sexes)
        site=choose(sites); edu=choose(educ)
        if len(ages)>1: flags["age_conflict"]+=1
        if len(sexes)>1: flags["sex_conflict"]+=1
        if len(sites)>1: flags["site_conflict"]+=1
        if len(educ)>1: flags["education_conflict"]+=1
        if len(scans)==0: flags["missing_exact_T1_row"]+=1
        if age is None: flags["age_missing_or_ambiguous"]+=1
        if sex is None: flags["sex_missing_or_ambiguous"]+=1
        if site is None: flags["site_missing_or_ambiguous"]+=1
        if edu is None: flags["education_missing_or_ambiguous"]+=1
        if age is not None: age_values.append(age)
        if sex is not None: sex_counts[sex]+=1
        g=b.get("diagnosis","unknown")
        groups[g]["subjects"]+=1
        if age is not None and sex is not None: groups[g]["T1_age_and_sex"]+=1
        if site is not None: groups[g]["site_reg"]+=1
        if edu is not None: groups[g]["education_provisional"]+=1
        result.append({
            "ptid":b["ptid"],"rid":b["rid"],
            "image_id":b["image_id"],"study_date":b["study_date"],
            "diagnosis":g,"fs_key":b["fs_key"],
            "fs_subject_dir":b.get("fs_subject_dir",""),
            "age_T1":age if age is not None else "",
            "sex_T1_raw":sex or "",
            "site_reg":site or "",
            "education_reg_candidate":edu if edu is not None else "",
            "t1_source_records":len(scans),
            "age_conflict":int(len(ages)>1),
            "sex_conflict":int(len(sexes)>1),
            "site_conflict":int(len(sites)>1),
            "education_conflict":int(len(educ)>1),
            "covariate_match_status":
                "ok_T1_age_sex" if age is not None and sex is not None
                else "missing_or_ambiguous_T1_age_sex",
        })
    result.sort(key=lambda x:(x["ptid"],x["image_id"]))
    by_group={g:dict(v) for g,v in sorted(groups.items())}
    return result,{
        "clinical_rows_scanned":rows_seen,
        "exact_T1_matches":sum(x["t1_source_records"]>0 for x in result),
        "baseline_count":len(result),
        "flags":dict(flags),
        "age_range":(
            [round(min(age_values),2), round(max(age_values),2)]
            if age_values else []),
        "sex_categories":dict(sex_counts),
        "by_group":by_group,
        "education_alignment_provisional":True,
    }

def render_one(fs_dir,out_path):
    # Import only when rendering; missing optional packages are reported.
    import numpy as np
    import nibabel as nib
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    root=Path(fs_dir)/"mri"
    main=(root/"brainmask.mgz")
    if not main.is_file():
        main=root/"norm.mgz"
    segpath=root/"aparc+aseg.mgz"
    if not (main.is_file() and segpath.is_file()):
        raise RuntimeError("missing_anatomical_mgz")
    m=nib.as_closest_canonical(nib.load(str(main)))
    s=nib.as_closest_canonical(nib.load(str(segpath)))
    if m.shape != s.shape or not np.allclose(m.affine,s.affine,atol=1e-3):
        raise RuntimeError("volume_grid_mismatch")
    brain=np.asarray(m.dataobj,dtype=np.float32)
    seg=np.asarray(s.dataobj,dtype=np.int32)
    labels=np.isin(seg,[17,53])
    where=np.argwhere(labels)
    if len(where)>20:
        centers=np.median(where,axis=0).astype(int)
        left=np.argwhere(seg==17)
        right=np.argwhere(seg==53)
        lx=int(np.median(left[:,0])) if len(left) else int(centers[0])
        rx=int(np.median(right[:,0])) if len(right) else int(centers[0])
    else:
        where=np.argwhere(brain>0)
        if len(where)<100:
            raise RuntimeError("empty_brain_volume")
        centers=np.median(where,axis=0).astype(int)
        lx=rx=int(centers[0])
    display=[
        ("Axial", 2, int(centers[2])),
        ("Coronal", 1, int(centers[1])),
        ("Sagittal A", 0, lx),
        ("Sagittal B", 0, rx),
    ]
    valid=brain[brain>0]
    lo,hi=np.percentile(valid,[2,99]) if len(valid) else (0,1)
    if hi<=lo:
        hi=lo+1
    fig,axes=plt.subplots(1,4,figsize=(13.6,3.8),dpi=120)
    for ax,(title,axis,idx) in zip(axes,display):
        idx=max(0,min(idx,brain.shape[axis]-1))
        b=np.rot90(np.take(brain,idx,axis=axis))
        mask=np.rot90(np.take(labels,idx,axis=axis))
        cortical=np.rot90(np.take(
            ((seg>=1000)&(seg<3000)).astype(np.int8),idx,axis=axis))
        ax.imshow(b,cmap="gray",vmin=lo,vmax=hi,interpolation="nearest")
        if mask.any():
            overlay=np.ma.masked_where(~mask,mask.astype(float))
            ax.imshow(overlay,cmap="autumn",alpha=.6,vmin=0,vmax=1)
        if cortical.any():
            ax.contour(cortical,levels=[.5],colors=["cyan"],linewidths=.35)
        ax.set_title(title,fontsize=10)
        ax.axis("off")
    fig.suptitle("FreeSurfer volume QC: orange=hippocampus; cyan=cortical labeling",
                 fontsize=11)
    fig.tight_layout(rect=(0,.02,1,.91))
    fig.savefig(out_path,dpi=120,bbox_inches="tight")
    plt.close(fig)
    return {
        "mri_volumes_present":True,
        "hippocampus_labels_present":bool(labels.any()),
        "white_pial_surfaces_present":all(
            (Path(fs_dir)/"surf"/f"{hemi}.{kind}").is_file()
            for hemi in ("lh","rh") for kind in ("white","pial")
        ),
    }

def qc_report(qc, limit):
    try:
        import nibabel
        import matplotlib
        import numpy
        render_allowed=True
        unavailable=""
    except ImportError as exc:
        render_allowed=False
        unavailable=exc.name or "unknown"
    ratings=[]
    reasons=Counter()
    for i,row in enumerate(qc[:limit],start=1):
        key=row.get("fs_key","")
        if not key or not row.get("fs_subject_dir"):
            continue
        status="not_rendered"
        props={}
        if render_allowed:
            try:
                props=render_one(
                    row["fs_subject_dir"],IMAGES/f"qc_{i:03d}.png")
                status="rendered"
            except (OSError,ValueError,RuntimeError,IndexError) as exc:
                status="failed_"+str(exc).splitlines()[0][:60]
        else:
            status="skipped_missing_"+unavailable
        reasons[status]+=1
        ratings.append({
            "qc_number":i,"fs_key":key,
            "image_id":row.get("image_id",""),
            "render_status":status,
            "mri_volumes_present":props.get("mri_volumes_present",""),
            "white_pial_surfaces_present":props.get(
                "white_pial_surfaces_present",""),
            "overlay_alignment_checked":bool(props) and status=="rendered",
            "brainmask_skullstrip_rating":"",
            "aseg_hippocampus_rating":"",
            "white_pial_surface_rating":"",
            "overall_rating":"","review_notes":""
        })
        if i%10==0:
            print(f"Volume QC images {i}/{min(limit,len(qc))}",flush=True)
    ratings_file=OUT/"qc_ratings_template_private.csv"
    if ratings_file.exists():
        # Keep reviewer-entered decisions on repeated invocations.
        prior=read_csv(ratings_file)
        expected={(str(r["qc_number"]),r["fs_key"]) for r in ratings}
        actual={(str(r.get("qc_number","")),r.get("fs_key","")) for r in prior}
        if expected != actual:
            raise RuntimeError(
                "QC rating template has different subjects; move/archive it before a new selection")
    else:
        save_csv(ratings_file,ratings,RATING_COLUMNS)
    return {
        "selected_qc_subjects":min(limit,len(qc)),
        "render_status_counts":dict(reasons),
        "warning":"Volume montages do NOT verify pial/white surfaces. Inspect in Freeview."
    }

def open_freeview(index):
    import shutil
    import subprocess
    qc=read_csv(QC_INPUT)
    if index < 1 or index > len(qc):
        raise RuntimeError(f"Freeview QC number must be 1..{len(qc)}")
    if not shutil.which("freeview"):
        raise RuntimeError("Freeview executable not found in current environment")
    folder=Path(qc[index-1]["fs_subject_dir"])
    if not folder.is_dir():
        raise RuntimeError("Selected FreeSurfer folder unavailable")
    base=folder/"mri"
    brain=base/"brainmask.mgz"
    if not brain.is_file(): brain=base/"norm.mgz"
    seg=base/"aparc+aseg.mgz"
    if not (brain.is_file() and seg.is_file()):
        raise RuntimeError("Missing MRI/segmentation volumes for Freeview")
    cmd=[
        "freeview","-v",str(brain),
        str(seg)+":colormap=lut:opacity=0.25",
        "-f",
    ]
    for hemi in ("lh","rh"):
        for surface,color in (("white","yellow"),("pial","red")):
            f=folder/"surf"/f"{hemi}.{surface}"
            if f.is_file():
                cmd.append(str(f)+f":edgecolor={color}")
    print("Opening Freeview QC index",index,flush=True)
    subprocess.run(cmd,check=False)

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--qc-limit",type=int,default=39)
    p.add_argument("--no-render",action="store_true")
    p.add_argument("--freeview-index",type=int,default=0,
                   help="Open selected subject in Freeview GUI; skips cohort scan.")
    a=p.parse_args()
    if a.freeview_index:
        open_freeview(a.freeview_index)
        return
    if a.qc_limit < 0 or a.qc_limit > 200:
        p.error("--qc-limit should be 0..200")
    start=time.monotonic()
    os.umask(0o077)
    OUT.mkdir(parents=True,exist_ok=True)
    IMAGES.mkdir(parents=True,exist_ok=True)
    baselines=read_csv(E04)
    qc=read_csv(QC_INPUT)
    print(f"E0.5: {len(baselines)} baseline subjects, {len(qc)} visual QC priorities",flush=True)
    cov,stats=extract_covariates(baselines)
    save_csv(OUT/"scan_covariates_private.csv",cov,RESULT_COLUMNS)
    if a.no_render:
        render_stats={"selected_qc_subjects":0,
                      "render_status_counts":{"disabled":len(qc)},
                      "warning":"Volume rendering skipped by user flag"}
    else:
        render_stats=qc_report(qc,a.qc_limit)
    summary={
        "run_utc":datetime.now(timezone.utc).isoformat(),
        "covariates":stats,
        "visual_qc":render_stats,
        "elapsed_seconds":round(time.monotonic()-start,2),
        "next_step":"Review montage and Freeview white/pial surfaces, record pass/review/fail.",
        "interpretation_limits":[
            "No imputation of age/sex/site, no automatic image QC exclusion.",
            "Age/Sex are joined from the exact T1 record (PTID, Image ID, Study Date).",
            "SITEID_reg is joined only within the registry source by RID_reg.",
            "PTEDUCAT source alignment is provisional until spreadsheet provenance checked.",
            "Images use volume labels and do not constitute full cortical-surface QC.",
            "No normative reference fitting or SuStaIn training performed."
        ],
    }
    save_json(OUT/"aggregate_summary.json",summary)
    lines=[
        "E0.5 T1 COVARIATES + MRI VOLUME VISUAL QC (PRE-QC)",
        "Selected baselines: "+str(len(baselines)),
        "Exact matching T1 source entries: "+str(stats["exact_T1_matches"]),
        "Covariate flags: "+json.dumps(stats["flags"],ensure_ascii=False),
        "Sex source categories: "+json.dumps(stats["sex_categories"],ensure_ascii=False),
        "Age range among matched: "+str(stats["age_range"]),
        "Covariate coverage by group: "+json.dumps(stats["by_group"],ensure_ascii=False),
        "Visual QC selection: "+str(render_stats["selected_qc_subjects"]),
        "QC render outcomes: "+json.dumps(render_stats["render_status_counts"],ensure_ascii=False),
        "Volume images do not check white/pial surfaces; use Freeview separately.",
        "Education candidate mapping provisional; no automatic subject exclusions.",
        "Wall time seconds: "+str(summary["elapsed_seconds"])
    ]
    (OUT/"shareable_summary.txt").write_text(
        "\n".join(lines)+"\n",encoding="utf-8")
    print("\n".join(lines),flush=True)

if __name__=="__main__":
    main()
