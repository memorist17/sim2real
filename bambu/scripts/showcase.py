"""White showcase of a shell variant: GLB model + studio-style renders + viewer page.

Usage:
    uv run python -I bambu/scripts/showcase.py --params bambu/params-v3headarms.json

Writes bambu/showcase/<variant>-white/ :
    sesame-dome-white.glb   whole robot (stand pose) + shell, metres, printed parts white
    photos/*.jpg            MuJoCo offscreen renders (deterministic, not real photographs)
    index.html              rotatable viewer (<model-viewer>) + photo gallery
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import mujoco
import numpy as np
import trimesh
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from analyze import load_shell  # noqa: E402
from sesame_model import BAMBU, SesameModel, load_params  # noqa: E402

WHITE = (0.94, 0.94, 0.92, 1.0)  # white PLA
COLORS = {"pla": WHITE, "shell": WHITE, "servo": (0.16, 0.18, 0.24, 1.0),
          "electronics": (0.12, 0.45, 0.25, 1.0), "battery": (0.25, 0.25, 0.28, 1.0)}
FLOOR = {"stand": -30.6, "tuck": -5.0}

SHOTS = [  # name, pose, azimuth, elevation, distance mm, lookat z
    ("01-hero", "stand", 140, -18, 430, 50),
    ("02-front", "stand", 180, -6, 400, 50),
    ("03-side", "stand", 90, -6, 400, 50),
    ("04-back", "stand", 0, -12, 420, 50),
    ("05-top", "stand", 120, -70, 420, 40),
    ("06-low", "stand", 210, 4, 360, 40),
    ("07-arm-closeup", "stand", 75, 8, 230, 40),
    ("08-tucked", "tuck", 140, -22, 420, 50),
]
DARK_SHOTS = [  # black background, high three-quarter views
    ("d1-front-left", "stand", 145, -38, 440, 40),
    ("d2-front-right", "stand", 215, -38, 440, 40),
    ("d3-back-left", "stand", 35, -40, 440, 40),
    ("d4-front-high", "stand", 180, -50, 430, 40),
    ("d5-side-high", "stand", 100, -45, 430, 40),
    ("d6-tucked", "tuck", 145, -40, 430, 40),
]


def colored_meshes(model, params, pose_name):
    out = []
    for p, _, mesh in model.posed(params["poses"][pose_name]):
        if mesh is not None:
            out.append((p.name, mesh, COLORS.get(p.kind, WHITE)))
    shell, _, _ = load_shell(params=params)
    out += [(k, m, COLORS["shell"]) for k, m in shell.items()]
    return out


def export_glb(meshes, path):
    scene = trimesh.Scene()
    for name, mesh, rgba in meshes:
        m = mesh.copy()
        m.apply_scale(0.001)
        m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))  # Z-up -> glTF Y-up
        m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=[int(c * 255) for c in rgba], metallicFactor=0.0,
            roughnessFactor=0.55 if rgba == WHITE else 0.4))
        scene.add_geometry(m, node_name=name, geom_name=name)
    scene.export(path)


def studio(meshes, floor_z, dark=False):
    spec = mujoco.MjSpec()
    v = spec.visual
    v.global_.offwidth, v.global_.offheight = 3200, 2400
    v.quality.offsamples = 8
    v.quality.shadowsize = 8192
    v.map.shadowclip = 0.35
    v.map.znear = 0.002
    v.headlight.ambient = [0.32, 0.32, 0.32]
    v.headlight.diffuse = [0.25, 0.25, 0.25]
    v.headlight.specular = [0.05, 0.05, 0.05]
    spec.add_texture(name="sky", type=mujoco.mjtTexture.mjTEXTURE_SKYBOX, builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
                     rgb1=[0.0] * 3 if dark else [0.96, 0.96, 0.97], rgb2=[0.0] * 3 if dark else [0.96, 0.96, 0.97],
                     width=256, height=256)
    w = spec.worldbody
    w.add_light(pos=[0.3, -0.25, 0.9], dir=[-0.3, 0.25, -0.9], diffuse=[0.75, 0.75, 0.72],
                specular=[0.2, 0.2, 0.2], castshadow=True, type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL)
    w.add_light(pos=[-0.6, 0.5, 0.5], dir=[0.6, -0.5, -0.5], diffuse=[0.25, 0.26, 0.3], castshadow=False,
                type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL)
    spec.add_material(name="floor", specular=0.0, shininess=0.0, reflectance=0.0)
    w.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[20, 20, 0.01], pos=[0, 0, floor_z / 1000], material="floor",
               rgba=[0.035, 0.035, 0.04, 1] if dark else [0.93, 0.93, 0.94, 1])
    if dark:  # cool rim light from behind so the white edges separate from the black
        w.add_light(pos=[-0.5, 0.0, 0.4], dir=[0.8, 0.0, -0.45], diffuse=[0.35, 0.38, 0.45], castshadow=False,
                    type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL)
    for i, (_, mesh, rgba) in enumerate(meshes):
        spec.add_mesh(name=f"m{i}", uservert=(mesh.vertices / 1000).ravel().tolist(),
                      userface=mesh.faces.ravel().tolist(), inertia=mujoco.mjtMeshInertia.mjMESH_INERTIA_SHELL)
        w.add_geom(type=mujoco.mjtGeom.mjGEOM_MESH, meshname=f"m{i}", rgba=rgba, contype=0, conaffinity=0)
    return spec.compile()


def render_shots(model_by_pose, out, shots=SHOTS):
    out.mkdir(parents=True, exist_ok=True)
    names = []
    for name, pose, az, el, dist, look in shots:
        mj = model_by_pose[pose]
        data = mujoco.MjData(mj)
        mujoco.mj_forward(mj, data)
        with mujoco.Renderer(mj, 2400, 3200) as r:
            cam = mujoco.MjvCamera()
            cam.lookat[:] = [0, 0, look / 1000]
            cam.distance, cam.azimuth, cam.elevation = dist / 1000, az, el
            r.update_scene(data, cam)
            img = Image.fromarray(r.render()).resize((1600, 1200), Image.LANCZOS)
        img.save(out / f"{name}.jpg", quality=92)
        names.append(f"{name}.jpg")
    return names


PAGE = """<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sesame dome（白）</title>
<script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/model-viewer.min.js"></script>
<style>
 body{margin:0;font-family:system-ui,sans-serif;background:#f4f5f7;color:#222}
 header{padding:16px 24px}h1{margin:0;font-size:22px}p{margin:4px 0;color:#555;font-size:14px}
 model-viewer{width:100%;height:70vh;background:linear-gradient(#fff,#e3e6ea)}
 .g{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px;padding:16px 24px}
 .g figure{margin:0;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px #0002}
 .g img{width:100%;display:block;cursor:zoom-in}.g figcaption{padding:6px 10px;font-size:13px;color:#555}
</style></head><body>
<header><h1>Sesame — V3頭アーム版 dome（白）</h1>
<p>ドラッグで回転・ホイールで拡大。<a href="sesame-dome-white.glb" download>GLBをダウンロード</a></p>
<p>写真はCADからのレンダー（MuJoCo）で、実物の撮影ではありません。</p></header>
<model-viewer src="sesame-dome-white.glb" camera-controls auto-rotate shadow-intensity="1" exposure="1.05"
 camera-orbit="140deg 72deg auto" environment-image="neutral" alt="Sesame dome white"></model-viewer>
<section class="g">__FIGS__</section>
</body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default=str(BAMBU / "params-v3headarms.json"))
    params = load_params(ap.parse_args().params)
    variant = params["shell"]["variant"]
    out = BAMBU / "showcase" / f"{variant}-white"
    out.mkdir(parents=True, exist_ok=True)
    model = SesameModel(params)
    meshes = {pose: colored_meshes(model, params, pose) for pose in FLOOR}
    export_glb(meshes["stand"], out / "sesame-dome-white.glb")
    mj = {pose: studio(meshes[pose], FLOOR[pose]) for pose in FLOOR}
    shots = render_shots(mj, out / "photos")
    dark = render_shots({pose: studio(meshes[pose], FLOOR[pose], dark=True) for pose in FLOOR},
                        out / "photos-dark", DARK_SHOTS)
    figs = "".join(f'<figure><a href="{d}/{n}"><img src="{d}/{n}" loading="lazy"></a>'
                   f'<figcaption>{n[3:-4]}</figcaption></figure>'
                   for d, names in (("photos", shots), ("photos-dark", dark)) for n in names)
    (out / "index.html").write_text(PAGE.replace("__FIGS__", figs))
    print(json.dumps({"out": str(out.relative_to(BAMBU.parent)), "photos": shots + dark,
                      "glb_bytes": (out / "sesame-dome-white.glb").stat().st_size}, indent=1))


if __name__ == "__main__":
    main()
