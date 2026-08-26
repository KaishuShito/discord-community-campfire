#!/usr/bin/env python3
"""Render anonymous Community Campfire images for Discord embeds.

The public CLI starts Blender in background mode. Blender calls the same file
again with ``--blender-worker`` to build and render the scene. Only the Python
standard library, Blender's bundled Python, and ffmpeg are required.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "vendor" / "kenney-nature-kit" / "source" / "Models" / "GLTF format"
DEFAULT_OUT = ROOT / "assets" / "campfire"
PERIODS = ("morning", "day", "night")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Render Community Campfire Discord embed artwork."
    )
    result.add_argument("--period", choices=PERIODS, default="night")
    result.add_argument("--fire-level", type=int, choices=range(1, 11), default=5)
    result.add_argument("--output", type=Path)
    result.add_argument("--all", action="store_true", help="Render all 30 PNG states")
    result.add_argument(
        "--gif",
        nargs="?",
        const="auto",
        help="Also render an approximately six-second animated GIF",
    )
    result.add_argument("--duration", type=float, default=8.0)
    result.add_argument("--fps", type=int, default=12)
    result.add_argument("--gif-width", type=int, default=640)
    result.add_argument("--seed", type=int, default=8426)
    result.add_argument("--dry-run", action="store_true")
    result.add_argument("--keep-frames", action="store_true")
    result.add_argument("--blender", default=shutil.which("blender") or "blender")
    result.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg")
    result.add_argument("--blender-worker", action="store_true", help=argparse.SUPPRESS)
    result.add_argument("--frames-dir", type=Path, help=argparse.SUPPRESS)
    return result


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = parser().parse_args(argv)
    if args.duration <= 0:
        parser().error("--duration must be positive")
    if args.fps < 2 or args.fps > 30:
        parser().error("--fps must be between 2 and 30")
    if args.gif_width < 240 or args.gif_width > 960:
        parser().error("--gif-width must be between 240 and 960")
    return args


def png_path(args: argparse.Namespace, period: str, fire_level: int) -> Path:
    if args.output and not args.all:
        return args.output.expanduser().resolve()
    return DEFAULT_OUT / f"campfire-{period}-fire-{fire_level}.png"


def gif_path(args: argparse.Namespace) -> Path | None:
    if args.gif is None:
        return None
    if args.gif == "auto":
        return png_path(args, args.period, args.fire_level).with_suffix(".gif")
    return Path(args.gif).expanduser().resolve()


def worker_command(
    args: argparse.Namespace,
    period: str,
    fire_level: int,
    output: Path,
    frames_dir: Path | None = None,
) -> list[str]:
    command = [
        str(args.blender),
        "--background",
        "--factory-startup",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        "--blender-worker",
        "--period",
        period,
        "--fire-level",
        str(fire_level),
        "--output",
        str(output),
        "--duration",
        str(args.duration),
        "--fps",
        str(args.fps),
        "--seed",
        str(args.seed),
    ]
    if frames_dir:
        command.extend(["--frames-dir", str(frames_dir)])
    return command


def gif_command(args: argparse.Namespace, frames_dir: Path, output: Path) -> list[str]:
    # split+palettegen/paletteuse produces much smaller, cleaner Discord previews.
    filter_graph = (
        f"fps={args.fps},scale={args.gif_width}:-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=max_colors=96:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle"
    )
    return [
        str(args.ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-framerate",
        str(args.fps),
        "-i",
        str(frames_dir / "frame-%04d.png"),
        "-filter_complex",
        filter_graph,
        "-loop",
        "0",
        str(output),
    ]


def render_plan(args: argparse.Namespace) -> dict[str, object]:
    states = (
        [(period, level) for period in PERIODS for level in range(1, 11)]
        if args.all
        else [(args.period, args.fire_level)]
    )
    plan: dict[str, object] = {
        "resolution": [960, 540],
        "states": [
            {
                "period": period,
                "fireLevel": level,
                "output": str(png_path(args, period, level)),
            }
            for period, level in states
        ],
        "assets": [
            "campfire_stones.glb",
            "campfire_logs.glb",
            "log_large.glb",
            "stump_roundDetailed.glb",
            "tent_detailedOpen.glb",
            "tree_pineRoundA.glb",
            "tree_pineRoundC.glb",
            "tree_default_dark.glb",
            "plant_bushDetailed.glb",
            "plant_bushLargeTriangle.glb",
        ],
        "anonymous": True,
    }
    if args.gif is not None:
        plan["animation"] = {
            "durationSeconds": args.duration,
            "fps": args.fps,
            "frames": round(args.duration * args.fps),
            "width": args.gif_width,
            "output": str(gif_path(args)),
        }
    return plan


def orchestrate(args: argparse.Namespace) -> int:
    plan = render_plan(args)
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    if args.dry_run:
        first = plan["states"][0]
        print("\nBlender command:")
        print(
            subprocess.list2cmdline(
                worker_command(
                    args,
                    str(first["period"]),
                    int(first["fireLevel"]),
                    Path(str(first["output"])),
                )
            )
        )
        return 0

    if not Path(args.blender).exists() and not shutil.which(str(args.blender)):
        raise SystemExit(f"Blender not found: {args.blender}")

    states = (
        [(period, level) for period in PERIODS for level in range(1, 11)]
        if args.all
        else [(args.period, args.fire_level)]
    )
    requested_gif = gif_path(args)
    if requested_gif and args.all:
        raise SystemExit("--gif cannot be combined with --all")

    temp_context = None
    frames_dir = None
    if requested_gif:
        if args.keep_frames:
            frames_dir = requested_gif.parent / f"{requested_gif.stem}-frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
        else:
            temp_context = tempfile.TemporaryDirectory(prefix="focus-grove-campfire-")
            frames_dir = Path(temp_context.name)

    for period, fire_level in states:
        output = png_path(args, period, fire_level)
        output.parent.mkdir(parents=True, exist_ok=True)
        command = worker_command(
            args,
            period,
            fire_level,
            output,
            frames_dir if requested_gif else None,
        )
        subprocess.run(command, check=True)
        print(f"PNG {output} ({output.stat().st_size:,} bytes)")

    if requested_gif and frames_dir:
        requested_gif.parent.mkdir(parents=True, exist_ok=True)
        if not Path(args.ffmpeg).exists() and not shutil.which(str(args.ffmpeg)):
            raise SystemExit(f"ffmpeg not found: {args.ffmpeg}")
        subprocess.run(gif_command(args, frames_dir, requested_gif), check=True)
        print(f"GIF {requested_gif} ({requested_gif.stat().st_size:,} bytes)")
    if temp_context:
        temp_context.cleanup()
    return 0


def build_scene(args: argparse.Namespace) -> None:
    import bpy
    from mathutils import Vector

    random.seed(args.seed)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in bpy.data.materials:
        bpy.data.materials.remove(block)

    def material(name: str, color: tuple[float, float, float], roughness: float = 0.9):
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*color, 1.0)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
        return mat

    def emission(name: str, color: tuple[float, float, float], strength: float):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        nodes.clear()
        output = nodes.new("ShaderNodeOutputMaterial")
        emit = nodes.new("ShaderNodeEmission")
        emit.inputs["Color"].default_value = (*color, 1.0)
        emit.inputs["Strength"].default_value = strength
        mat.node_tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
        return mat

    def smoke_material():
        mat = material("Soft smoke", (0.34, 0.38, 0.37), 1.0)
        mat.diffuse_color = (0.28, 0.33, 0.34, 0.14)
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Alpha"].default_value = 0.14
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "DITHERED"
        return mat

    def cube(name, location, scale, mat, bevel=0.0):
        bpy.ops.mesh.primitive_cube_add(location=location)
        obj = bpy.context.object
        obj.name = name
        obj.scale = scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(mat)
        if bevel:
            modifier = obj.modifiers.new("Soft edges", "BEVEL")
            modifier.width = bevel
            modifier.segments = 2
        return obj

    def ico(name, location, scale, mat, subdivisions=1):
        bpy.ops.mesh.primitive_ico_sphere_add(
            subdivisions=subdivisions, radius=1.0, location=location
        )
        obj = bpy.context.object
        obj.name = name
        obj.scale = scale
        obj.data.materials.append(mat)
        return obj

    def flame_mesh(name, location, radius, height, mat, lean=0.0):
        segments = 8
        rings = (
            (0.00, radius * 0.55, 0.00),
            (0.24, radius, 0.00),
            (0.53, radius * 0.66, lean * 0.25),
            (0.76, radius * 0.34, lean * 0.58),
        )
        vertices = []
        for z_factor, ring_radius, x_offset in rings:
            for index in range(segments):
                angle = math.tau * index / segments
                vertices.append(
                    (
                        x_offset + math.cos(angle) * ring_radius,
                        math.sin(angle) * ring_radius * 0.78,
                        z_factor * height,
                    )
                )
        vertices.append((lean, 0.0, height))
        faces = []
        for ring_index in range(len(rings) - 1):
            for index in range(segments):
                next_index = (index + 1) % segments
                a = ring_index * segments + index
                b = ring_index * segments + next_index
                c = (ring_index + 1) * segments + next_index
                d = (ring_index + 1) * segments + index
                faces.append((a, b, c, d))
        tip = len(vertices) - 1
        last_ring = (len(rings) - 1) * segments
        for index in range(segments):
            faces.append((last_ring + index, last_ring + (index + 1) % segments, tip))
        mesh = bpy.data.meshes.new(f"{name} mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        obj.location = location
        obj.data.materials.append(mat)
        return obj

    def star_mesh(name, location, mat):
        vertices = [(0.0, 0.0, 0.0)]
        for index in range(8):
            angle = math.tau * index / 8
            radius = 1.0 if index % 2 == 0 else 0.34
            vertices.append((math.cos(angle) * radius, 0.0, math.sin(angle) * radius))
        faces = [(0, index + 1, (index + 1) % 8 + 1) for index in range(8)]
        mesh = bpy.data.meshes.new(f"{name} mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        obj.location = location
        obj.data.materials.append(mat)
        return obj

    def import_asset(filename, name, location, scale=1.0, rotation=0.0):
        path = SOURCE / filename
        if not path.exists():
            raise FileNotFoundError(path)
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(path))
        added = [obj for obj in bpy.context.scene.objects if obj not in before]
        roots = [obj for obj in added if obj.parent not in added]
        parent = bpy.data.objects.new(name, None)
        bpy.context.collection.objects.link(parent)
        for obj in roots:
            obj.parent = parent
        parent.location = location
        parent.scale = (scale,) * 3
        parent.rotation_euler[2] = rotation
        return parent

    def look_at(obj, point):
        obj.rotation_euler = (
            (Vector(point) - obj.location).to_track_quat("-Z", "Y").to_euler()
        )

    palette = {
        "grass": material("Camp grass", (0.27, 0.48, 0.30)),
        "earth": material("Camp earth", (0.16, 0.12, 0.09)),
        "path": material("Clearing", (0.35, 0.28, 0.18)),
        "fire_outer": emission("Amber flame", (1.0, 0.035, 0.002), 0.55),
        "fire_mid": emission("Gold flame", (1.0, 0.25, 0.008), 0.85),
        "fire_core": emission("Ivory flame", (1.0, 0.66, 0.08), 1.25),
        "embers": emission("Floating embers", (1.0, 0.29, 0.02), 6.0),
        "stars": emission("Quiet stars", (0.58, 0.76, 1.0), 3.5),
        "smoke": smoke_material(),
    }

    # A compact clearing framed for a 16:9 Discord embed.
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=48, radius=10.5, depth=0.48, location=(0, 2.4, 0.0)
    )
    ground = bpy.context.object
    ground.name = "Floating camp clearing"
    ground.scale.y = 0.62
    ground.data.materials.append(palette["earth"])
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=48, radius=10.35, depth=0.16, location=(0, 2.4, 0.30)
    )
    turf = bpy.context.object
    turf.name = "Camp turf"
    turf.scale.y = 0.615
    turf.data.materials.append(palette["grass"])
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=40, radius=4.15, depth=0.06, location=(0, 0.55, 0.42)
    )
    clearing = bpy.context.object
    clearing.name = "Fire circle clearing"
    clearing.scale.y = 0.58
    clearing.data.materials.append(palette["path"])

    # Kenney CC0 props keep the renderer aligned with the interactive grove.
    import_asset("campfire_stones.glb", "Campfire stone ring", (0, 0, 0.47), 1.15)
    import_asset("campfire_logs.glb", "Campfire logs", (0, 0, 0.50), 1.15)
    import_asset("tent_detailedOpen.glb", "Open tent", (-4.15, 1.85, 0.43), 1.82, 0.32)
    import_asset("log_large.glb", "Log seat west", (-2.85, 0.70, 0.45), 1.32, 0.10)
    import_asset("log_large.glb", "Log seat east", (2.85, 0.70, 0.45), 1.32, -0.10)
    import_asset(
        "log_large.glb", "Log seat front west", (-2.25, -1.52, 0.45), 1.22, -0.28
    )
    import_asset(
        "log_large.glb", "Log seat front east", (2.25, -1.52, 0.45), 1.22, 0.28
    )
    import_asset(
        "stump_roundDetailed.glb", "Spare stump seat", (4.35, 1.85, 0.43), 0.88, -0.30
    )

    tree_assets = (
        "tree_pineRoundA.glb",
        "tree_pineRoundC.glb",
        "tree_default_dark.glb",
    )
    tree_positions = (
        (-7.2, 3.5, 1.34),
        (-5.8, 4.5, 1.48),
        (-4.2, 5.0, 1.28),
        (-2.6, 5.4, 1.42),
        (-0.9, 5.5, 1.26),
        (0.9, 5.5, 1.38),
        (2.7, 5.3, 1.30),
        (4.4, 4.9, 1.46),
        (5.9, 4.3, 1.32),
        (7.2, 3.3, 1.45),
        (-6.8, 1.7, 1.24),
        (6.8, 1.9, 1.28),
    )
    for index, (x, y, scale) in enumerate(tree_positions):
        import_asset(
            tree_assets[index % len(tree_assets)],
            f"Forest tree {index:02d}",
            (x, y, 0.43),
            scale,
            random.uniform(-math.pi, math.pi),
        )
    for index, (x, y, scale) in enumerate(
        (
            (-4.5, 2.0, 0.8),
            (5.4, 1.5, 0.9),
            (-3.9, -2.2, 1.05),
            (4.6, -2.7, 1.1),
            (-5.7, -1.35, 1.1),
            (5.8, -1.2, 1.2),
        )
    ):
        import_asset(
            "plant_bushDetailed.glb",
            f"Forest bush {index:02d}",
            (x, y, 0.43),
            scale,
            random.uniform(-math.pi, math.pi),
        )
    for index, (x, y, scale) in enumerate(
        ((-6.5, -2.1, 1.55), (-5.3, -3.2, 1.35), (5.4, -3.1, 1.45), (6.6, -1.9, 1.6))
    ):
        import_asset(
            "plant_bushLargeTriangle.glb",
            f"Foreground foliage {index:02d}",
            (x, y, 0.43),
            scale,
            random.uniform(-0.4, 0.4),
        )

    # Fire level changes both silhouette and emitted light without exposing users.
    level = args.fire_level
    intensity = (level - 1) / 9
    fire_height = 0.28 + 1.86 * math.pow(intensity, 0.72)
    fire_width = 0.18 + 0.63 * math.pow(intensity, 0.75)
    flame_specs = (
        (
            "outer",
            (0, 0, 0.67),
            fire_width * 1.12,
            fire_height,
            palette["fire_outer"],
            0.18,
        ),
        (
            "mid",
            (-0.13, -0.34, 0.68),
            fire_width * 0.72,
            fire_height * 0.76,
            palette["fire_mid"],
            -0.13,
        ),
        (
            "core",
            (0.11, -0.58, 0.68),
            fire_width * 0.43,
            fire_height * 0.52,
            palette["fire_core"],
            0.06,
        ),
    )
    flames = []
    for name, location, radius, height, mat, lean in flame_specs:
        flame = flame_mesh(f"Flame {name}", location, radius, height, mat, lean)
        flames.append(flame)

    frames = max(2, round(args.duration * args.fps))
    for flame_index, flame in enumerate(flames):
        base_scale = flame.scale.copy()
        for frame in range(1, frames + 1):
            progress = (frame - 1) / frames
            phase = progress * math.tau + flame_index * 1.9
            flame.scale = (
                base_scale.x * (1.0 + 0.08 * math.sin(phase * 3)),
                base_scale.y * (1.0 + 0.06 * math.cos(phase * 4)),
                base_scale.z * (1.0 + 0.12 * math.sin(phase * 5)),
            )
            flame.rotation_euler[2] = 0.07 * math.sin(phase * 3)
            flame.keyframe_insert(data_path="scale", frame=frame)
            flame.keyframe_insert(data_path="rotation_euler", frame=frame)

    smoke_count = 2 + math.ceil(level / 2)
    for index in range(smoke_count):
        angle = index * 2.17
        smoke = ico(
            f"Smoke {index:02d}",
            (0.12 * math.cos(angle), 0.12 * math.sin(angle), 1.35 + index * 0.18),
            (0.13, 0.11, 0.16),
            palette["smoke"],
            2,
        )
        for frame in range(1, frames + 1):
            progress = ((frame - 1) / frames + index / smoke_count) % 1.0
            smoke.location = (
                0.18 * math.sin(math.tau * progress + angle),
                0.10 * math.cos(math.tau * progress + angle),
                1.28 + progress * (1.55 + level * 0.06),
            )
            fade = math.sin(math.pi * progress) ** 2
            size = (0.04 + progress * 0.29) * fade
            smoke.scale = (size, size * 0.85, size * 1.18)
            smoke.keyframe_insert(data_path="location", frame=frame)
            smoke.keyframe_insert(data_path="scale", frame=frame)

    ember_count = 1 + level
    for index in range(ember_count):
        angle = index * 2.4
        ember = ico(
            f"Ember {index:02d}",
            (0.18 * math.cos(angle), 0.18 * math.sin(angle), 1.15),
            (0.025, 0.025, 0.04),
            palette["embers"],
            1,
        )
        for frame in range(1, frames + 1):
            progress = ((frame - 1) / frames + index / ember_count) % 1.0
            ember.location = (
                math.sin(angle + progress * 2.4) * (0.18 + progress * 0.42),
                math.cos(angle + progress * 1.6) * (0.10 + progress * 0.20),
                1.12 + progress * (1.18 + (index % 4) * 0.16),
            )
            fade = math.sin(math.pi * progress) ** 2
            ember.scale = (0.025 * fade, 0.025 * fade, 0.04 * fade)
            ember.keyframe_insert(data_path="location", frame=frame)
            ember.keyframe_insert(data_path="scale", frame=frame)

    bpy.ops.object.light_add(type="POINT", location=(0, 0, 1.35))
    fire_light = bpy.context.object
    fire_light.name = "Campfire glow"
    fire_light.data.color = (1.0, 0.22, 0.025)
    max_fire_energy = 960
    fire_energy = 70 + (max_fire_energy - 70) * math.pow(intensity, 0.75)
    fire_light.data.energy = fire_energy
    fire_light.data.shadow_soft_size = 2.1
    for frame in range(1, frames + 1):
        progress = (frame - 1) / frames
        fire_light.data.energy = fire_energy * (
            0.90 + 0.10 * math.sin(progress * math.tau * 4)
        )
        fire_light.data.keyframe_insert(data_path="energy", frame=frame)

    lighting = {
        "morning": {
            "world": (0.12, 0.22, 0.31, 1.0),
            "strength": 0.46,
            "key": (1.0, 0.48, 0.22),
            "energy": 850,
        },
        "day": {
            "world": (0.22, 0.42, 0.58, 1.0),
            "strength": 0.50,
            "key": (1.0, 0.86, 0.63),
            "energy": 1200,
        },
        "night": {
            "world": (0.025, 0.055, 0.13, 1.0),
            "strength": 0.38,
            "key": (0.31, 0.48, 0.86),
            "energy": 900,
        },
    }[args.period]
    world = bpy.data.worlds.new("Camp sky")
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = lighting["world"]
    background.inputs["Strength"].default_value = lighting["strength"]
    bpy.context.scene.world = world

    if args.period == "night":
        star_positions = (
            (-7.2, -5.0, 4.8, 0.075),
            (-6.2, -5.0, 5.7, 0.110),
            (-5.1, -5.0, 4.6, 0.085),
            (-4.0, -5.0, 5.3, 0.070),
            (-2.9, -5.0, 4.9, 0.100),
            (-1.7, -5.0, 5.9, 0.080),
            (-0.6, -5.0, 5.1, 0.072),
            (0.8, -5.0, 5.6, 0.105),
            (2.0, -5.0, 4.7, 0.075),
            (3.1, -5.0, 5.8, 0.090),
            (4.3, -5.0, 5.0, 0.070),
            (5.4, -5.0, 5.5, 0.115),
            (6.4, -5.0, 4.6, 0.082),
            (7.2, -5.0, 5.7, 0.068),
        )
        for index, (x, y, z, size) in enumerate(star_positions):
            star = star_mesh(
                f"Night star {index:02d}",
                (x, y, z),
                palette["stars"],
            )
            for frame in range(1, frames + 1):
                progress = (frame - 1) / frames
                twinkle = 0.82 + 0.18 * math.sin(
                    progress * math.tau * (1 + index % 2) + index * 0.73
                )
                star.scale = (size * twinkle,) * 3
                star.keyframe_insert(data_path="scale", frame=frame)

    bpy.ops.object.light_add(type="AREA", location=(-6.5, -7.5, 12))
    key = bpy.context.object
    key.name = f"{args.period.title()} softbox"
    key.data.color = lighting["key"]
    key.data.energy = lighting["energy"]
    key.data.shape = "DISK"
    key.data.size = 7.5
    look_at(key, (0, 0.8, 0))

    bpy.ops.object.light_add(type="AREA", location=(7.5, 3.5, 8.5))
    fill = bpy.context.object
    fill.name = "Forest rim light"
    fill.data.color = (
        (0.30, 0.54, 0.68) if args.period == "night" else (0.65, 0.82, 0.72)
    )
    fill.data.energy = 720 if args.period == "night" else 480
    fill.data.size = 8.0
    look_at(fill, (1.0, 1.4, 0.6))

    bpy.ops.object.camera_add(location=(0, -18.5, 5.8))
    camera = bpy.context.object
    camera.name = "Discord embed camera"
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 10.8
    look_at(camera, (0, 1.5, 2.15))
    bpy.context.scene.camera = camera

    scene = bpy.context.scene
    # Blender's public enum remains BLENDER_EEVEE in the current 5.2 LTS build.
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = False
    scene.render.filepath = str(args.output)
    scene.render.fps = args.fps
    scene.frame_start = 1
    scene.frame_end = frames
    scene.render.image_settings.compression = 55
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.3 if args.period == "night" else 0.0
    scene.render.resolution_percentage = 100

    args.output.parent.mkdir(parents=True, exist_ok=True)
    scene.frame_set(max(1, frames // 3))
    bpy.ops.render.render(write_still=True)
    if args.frames_dir:
        args.frames_dir.mkdir(parents=True, exist_ok=True)
        scene.render.filepath = str(args.frames_dir / "frame-")
        bpy.ops.render.render(animation=True)
    print(
        json.dumps(
            {
                "output": str(args.output),
                "period": args.period,
                "fireLevel": args.fire_level,
                "frames": frames if args.frames_dir else 0,
            }
        )
    )


def main() -> int:
    args = parse_args()
    if args.blender_worker:
        build_scene(args)
        return 0
    return orchestrate(args)


if __name__ == "__main__":
    raise SystemExit(main())
