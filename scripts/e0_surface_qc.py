#!/usr/bin/env python3
"""Render private cortical surface QC montages for the existing E0.5 review list."""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import monotonic

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import nibabel as nib
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "results" / "data_audit"
QUEUE = AUDIT / "model_readiness" / "visual_qc_priority_private.csv"
REVIEW = AUDIT / "e0_5_review"
RATINGS = REVIEW / "qc_ratings_template_private.csv"
SURFACES = (("white", "#ffd84e"), ("pial", "#ff6574"))


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def intersection(vertices, faces, axis, index):
    """Intersect triangle edges with the native voxel plane for this image slice."""
    # The half-open test handles edges ending at a vertex exactly on the plane.
    distances = vertices[faces, axis] - index
    below = distances < 0
    crosses_face = below.any(axis=1) & ~below.all(axis=1)
    triangles = vertices[faces[crosses_face]]
    distances, below = distances[crosses_face], below[crosses_face]
    row, start = np.nonzero(below != np.roll(below, -1, axis=1))
    end = (start + 1) % 3
    t = distances[row, start] / (distances[row, start] - distances[row, end])
    points = triangles[row, start] + t[:, None] * (triangles[row, end] - triangles[row, start])
    axes = [other for other in range(3) if other != axis]
    return points[:, axes].reshape(-1, 2, 2)


def load_meshes(fs_dir, image):
    original = nib.load(fs_dir / "mri" / "orig.mgz")
    # Surface RAS -> conformed orig voxel -> scanner RAS -> displayed voxel.
    transform = np.linalg.inv(image.affine) @ original.affine @ np.linalg.inv(original.header.get_vox2ras_tkr())
    meshes = []
    for hemi in ("lh", "rh"):
        for kind, color in SURFACES:
            vertices, faces, info = nib.freesurfer.read_geometry(fs_dir / "surf" / f"{hemi}.{kind}",
                                                                 read_metadata=True)
            if not info or not np.array_equal(info["volume"], original.shape[:3]):
                raise ValueError("Surface volume geometry dimensions do not match orig.mgz")
            direction = np.column_stack((info["xras"], info["yras"], info["zras"]))
            spacing = direction * info["voxelsize"]
            center = original.affine @ np.append(np.asarray(original.shape[:3]) / 2, 1)
            if not (np.allclose(spacing, original.affine[:3, :3], atol=1e-3)
                    and np.allclose(info["cras"], center[:3], atol=1e-3)):
                raise ValueError("Surface volume geometry does not match orig.mgz affine")
            if (not len(vertices) or not len(faces) or not np.isfinite(vertices).all()
                    or faces.min() < 0 or faces.max() >= len(vertices)):
                raise ValueError("Unreadable or invalid surface mesh")
            vertices = nib.affines.apply_affine(transform, vertices)
            if not ((vertices >= -0.5) & (vertices < np.asarray(image.shape[:3]) - 0.5)).all():
                raise ValueError("Surface vertices fall outside the review volume")
            meshes.append((vertices, faces, color))
    return meshes


def render(fs_dir, qc_number, out_path, plt, LineCollection, Line2D):
    image = nib.as_closest_canonical(nib.load(fs_dir / "mri" / "norm.mgz"))
    volume = np.asarray(image.dataobj)
    meshes = load_meshes(fs_dir, image)
    cortex = np.concatenate([vertices for vertices, _, _ in meshes])
    window = np.percentile(volume[volume > 0], [2, 99])
    positions = np.round(np.quantile(cortex, [0.25, 0.5, 0.75], axis=0)).astype(int)
    view_names = ("Sagittal", "Coronal", "Axial")
    fig, axes = plt.subplots(3, 3, figsize=(10, 10), dpi=130)
    try:
        for axis, axes_row in enumerate(axes):
            for index, ax in zip(positions[:, axis], axes_row):
                image_slice = np.take(volume, index, axis=axis).T
                ax.imshow(image_slice, origin="lower", cmap="gray", vmin=window[0], vmax=window[1])
                for vertices, faces, color in meshes:
                    segments = intersection(vertices, faces, axis, index)
                    ax.add_collection(LineCollection(segments, colors=color, linewidths=0.45))
                ax.set_title(f"{view_names[axis]} {index}", fontsize=10)
                ax.set_axis_off()
        fig.suptitle(f"QC {qc_number:03d} · cortical surface overlay")
        handles = [Line2D([], [], color=color, label=kind) for kind, color in SURFACES]
        fig.legend(handles=handles, loc="lower center", ncol=2)
        fig.tight_layout(rect=(0, 0.04, 1, 0.96))
        fig.savefig(out_path, dpi=130)
    finally:
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, help="Render one existing 1-based QC review number")
    args = parser.parse_args()
    queue = read_csv(QUEUE)
    ratings = read_csv(RATINGS)
    expected = [(str(i), row["fs_key"], row["image_id"]) for i, row in enumerate(queue, 1)]
    actual = [(row["qc_number"], row["fs_key"], row["image_id"]) for row in ratings]
    if expected != actual or len({row["fs_key"] for row in queue}) != len(queue):
        raise RuntimeError("Existing review queue and rating template do not agree")
    if args.case is not None and not 1 <= args.case <= len(queue):
        parser.error(f"--case must be in 1..{len(queue)}")

    os.umask(0o077)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = REVIEW / "surface_review" / stamp
    output.mkdir(parents=True, exist_ok=False)
    os.environ["MPLCONFIGDIR"] = str(output / "matplotlib_cache")
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D

    start = monotonic()
    results = []
    cases = [(args.case, queue[args.case - 1])] if args.case else enumerate(queue, 1)
    for number, row in cases:
        try:
            render(Path(row["fs_subject_dir"]), number, output / f"qc_{number:03d}_surface.png",
                   plt, LineCollection, Line2D)
            status = "rendered"
        except (OSError, ValueError, IndexError, KeyError, nib.filebasedimages.ImageFileError) as exc:
            status = f"failed_{type(exc).__name__}"
        results.append({"qc_number": number, "fs_key": row["fs_key"], "render_status": status})
        print(f"QC {number:03d} {status}", flush=True)
    rendered = sum(result["render_status"] == "rendered" for result in results)
    summary = {"output_run": stamp, "rendered": rendered, "selected": len(results),
               "wall_seconds": round(monotonic() - start, 3)}
    (output / "manifest_private.json").write_text(
        json.dumps({**summary, "cases": results}, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary))
    if rendered != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
