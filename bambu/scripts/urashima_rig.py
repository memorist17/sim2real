"""Export the printed robot (v3 head-arms build, white) as a light rig for the guest page's body image.

    uv run python -I bambu/scripts/urashima_rig.py --params bambu/params-v3headarms.json

Same parts and colours as bambu/scripts/showcase.py (the white showcase GLB and photos), grouped by
what moves together: the torso with its shell, and per leg the femur (hip) and the foot (knee). Meshes
are thinned by vertex clustering (finer for the white printed parts, coarser for the servos that hide
inside) and stored as int16 positions in 0.05 mm with uint16/uint32 indices, robot frame, mm, z up.
Writes tools/urashima_rig.json (layout, colours, joints) and tools/urashima_rig.bin (the arrays).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
QUANT = 0.05  # mm per int16 step
GRID = {"shell": 0.0, "pla": 0.6, "servo": 1.6, "electronics": 1.0, "battery": 1.0}  # cluster size, mm
COLORS = {"pla": [0.94, 0.94, 0.92], "shell": [0.94, 0.94, 0.92], "servo": [0.16, 0.18, 0.24],
          "electronics": [0.12, 0.45, 0.25], "battery": [0.25, 0.25, 0.28]}


def cluster(vertices, faces, grid):
    """Vertex clustering: snap to a grid, merge, drop collapsed and repeated triangles."""
    if grid <= 0:
        return vertices, faces
    keys = np.round(vertices / grid).astype(np.int64)
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    sums = np.zeros((len(uniq), 3))
    np.add.at(sums, inverse.ravel(), vertices)
    verts = sums / np.bincount(inverse.ravel())[:, None]
    f = inverse.ravel()[faces]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    _, keep = np.unique(np.sort(f, axis=1), axis=0, return_index=True)
    f = f[np.sort(keep)]
    used, f = np.unique(f, return_inverse=True)
    return verts[used], f.reshape(-1, 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default=None)
    ap.add_argument("--scripts", default=str(HERE), help="bambu/scripts holding sesame_model.py (and its build)")
    ap.add_argument("--out", default=str(HERE.parent.parent / "tools" / "urashima_rig"))
    a = ap.parse_args()
    sys.path.insert(0, a.scripts)
    import trimesh  # noqa: F401  (sesame_model needs it)
    from analyze import load_shell
    from sesame_model import STEP_POSE, SesameModel, load_params

    params = load_params(a.params) if a.params else load_params()
    model = SesameModel(params)
    groups: dict = {}
    for p, _, mesh in model.posed({"hip": STEP_POSE["hip"], "knee": STEP_POSE["knee"]}):  # the rig's zero pose
        if mesh is not None:
            groups.setdefault((p.group, p.leg, p.kind), []).append(mesh)
    shell, _, _ = load_shell(params=params)
    for name, m in shell.items():
        groups.setdefault(("torso", None, "shell"), []).append(m)

    blob, meshes = bytearray(), []
    for (group, leg, kind), parts in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2])):
        v = np.concatenate([m.vertices for m in parts])
        offs = np.cumsum([0] + [len(m.vertices) for m in parts[:-1]])
        f = np.concatenate([m.faces + o for m, o in zip(parts, offs)])
        v, f = cluster(v, f, GRID[kind])
        q = np.round(v / QUANT).astype(np.int16)
        idx = f.astype(np.uint16 if len(v) < 65536 else np.uint32)
        while len(blob) % 4:
            blob.append(0)
        meshes.append({"group": group, "leg": leg, "kind": kind, "color": COLORS[kind],
                       "pos": [len(blob), len(v)], "index": [len(blob) + q.nbytes + (-q.nbytes) % 4, int(idx.size),
                                                             "u16" if idx.dtype == np.uint16 else "u32"]})
        blob += q.tobytes()
        while len(blob) % 4:
            blob.append(0)
        assert len(blob) == meshes[-1]["index"][0]
        blob += idx.tobytes()
    legs = {n: {"hip_point": l.hip_point.round(3).tolist(), "hip_sign": l.hip_sign, "knee_point": l.knee_point.round(3).tolist(),
                "knee_axis": l.knee_axis.round(5).tolist(), "knee_sign": l.knee_sign, "tip": l.tip.round(3).tolist()}
            for n, l in model.legs.items()}
    head = {"source": "bambu/scripts/urashima_rig.py (" + params["shell"]["variant"] + ", white, as showcase.py)",
            "units": "mm, robot frame, z up", "quant_mm": QUANT, "zero_pose": STEP_POSE, "meshes": meshes, "legs": legs,
            "joint_rule": "hip: rotate about z through hip_point by hip_sign*(hip-zero.hip); knee: then about the "
                          "carried knee_axis through the carried knee_point by knee_sign*(knee-zero.knee)",
            "bytes": len(blob)}
    out = pathlib.Path(a.out)
    out.with_suffix(".bin").write_bytes(bytes(blob))
    out.with_suffix(".json").write_text(json.dumps(head, separators=(",", ":")) + "\n")
    tris = sum(m["index"][1] for m in meshes) // 3
    print(f"{len(meshes)} meshes, {tris} triangles, {len(blob)} bytes -> {out.with_suffix('.bin')}")


if __name__ == "__main__":
    main()
