#!/usr/bin/env python3

"""Fast NatureManufacture person-target dataset collector.

This wrapper is closer to the YOPOv1 data collection workflow than the balanced
quota collector: one Unity launch, direct random sampling, one pointcloud export,
and no candidate-batch filtering. In this Flightmare_ws build, the Python
flightgym binding exposes savePointCloud() but not YOPOv1's
spawnTreesAndSavePointcloud(), so it cannot truly respawn random tree geometry
per scene without rebuilding the C++ binding.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        default="flightrl/examples/generated/person_naturemanufacture_v1style_fast_10k_seed20260610",
    )
    parser.add_argument("--seed", type=int, default=20260610)
    parser.add_argument("--total_images", type=int, default=10000)
    parser.add_argument("--frames_per_sequence", type=int, default=10)
    parser.add_argument("--num_scenes", type=int, default=20)
    parser.add_argument("--width", type=int, default=160)
    parser.add_argument("--height", type=int, default=90)
    parser.add_argument("--negative_sequence_ratio", type=float, default=0.20)
    parser.add_argument("--front_yaw_offset_deg", type=float, default=90.0)
    parser.add_argument("--target_yaw_jitter_deg", type=float, default=8.0)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def resolve_under_flightmare(flightmare_path, path_arg):
    path = Path(path_arg)
    return path if path.is_absolute() else flightmare_path / path


def build_command(args, output):
    flightmare_path = Path(os.environ["FLIGHTMARE_PATH"])
    candidates = [
        flightmare_path / "flightrl/examples/collect_yopov2_dreamforest_smoke.py",
        flightmare_path / "flightrl/examples/generated/data_generate/collect_yopov2_dreamforest_smoke.py",
    ]
    script = next((path for path in candidates if path.exists()), candidates[0])
    return [
        sys.executable,
        str(script),
        "--output",
        str(output),
        "--scene_id",
        "2",
        "--num_scenes",
        str(args.num_scenes),
        "--total_images",
        str(args.total_images),
        "--frames_per_sequence",
        str(args.frames_per_sequence),
        "--seed",
        str(args.seed),
        "--terrain_heightmap",
        "flightrl/examples/generated/map_param/naturemanufacture_heightmap.csv",
        "--width",
        str(args.width),
        "--height",
        str(args.height),
        "--horizontal_fov_deg",
        "90.0",
        "--warmup_frames",
        "6",
        "--target_prefab_id",
        "person_real_obj",
        "--target_visual_size",
        "1.25",
        "--target_root_z",
        "0.12",
        "--target_ground_clearance",
        "0.12",
        "--target_point_offset",
        "0.0",
        "0.0",
        "1.35",
        "--min_label_target_height",
        "0.90",
        "--target_face_camera",
        "--target_face_camera_yaw_offset_deg",
        str(args.front_yaw_offset_deg),
        "--target_yaw_jitter_deg",
        str(args.target_yaw_jitter_deg),
        "--collector_visual_size",
        "0.0",
        "--collector_base",
        "80.0",
        "80.0",
        "2.2",
        "--collector_xy_jitter",
        "18.0",
        "--collector_z_jitter",
        "0.45",
        "--collector_ground_clearance",
        "1.45",
        "--collector_speed_min",
        "0.05",
        "--collector_speed_max",
        "0.65",
        "--yaw_random_deg",
        "360.0",
        "--roll_pitch_random_deg",
        "8.0",
        "--roll_pitch_sigma_deg",
        "3.0",
        "--target_forward_min",
        "2.0",
        "--target_forward_max",
        "5.5",
        "--target_forward_mean",
        "3.6",
        "--target_forward_sigma",
        "0.9",
        "--target_lateral_span",
        "2.4",
        "--target_forward_drift",
        "0.25",
        "--negative_sequence_ratio",
        str(args.negative_sequence_ratio),
        "--min_visible_positive_frames",
        str(args.frames_per_sequence),
        "--max_sequence_attempts",
        "500",
        "--raycast_depth_margin",
        "0.30",
        "--raycast_background_margin",
        "0.80",
        "--raycast_pixel_radius",
        "1",
        "--raycast_min_clear_points",
        "3",
        "--min_visible_target_fraction",
        "0.40",
        "--require_label_depth_safe",
        "--label_from_image_diff",
        "--image_diff_threshold",
        "18",
        "--image_diff_min_area",
        "8",
        "--image_diff_min_aspect",
        "1.2",
        "--image_diff_label_y_fraction",
        "0.38",
        "--image_diff_label_center_band",
        "0.38",
        "--max_label_model_radius",
        "0.55",
        "--max_label_model_height",
        "1.85",
        "--max_label_world_error",
        "0.20",
        "--min_target_pixel_height",
        "5.0",
        "--min_target_pixel_width",
        "1.0",
        "--allow_water_targets",
        "--tile_collectors_from_heightmap",
        "--heightmap_tile_margin",
        "10.0",
        "--sequence_modes",
        "center",
        "edge",
        "grid_pos",
        "high_low",
        "side_fly",
        "near",
        "far",
        "hard_negative",
        "negative",
        "--no_save_overlay",
        "--no_save_depth_png",
        "--save_pointcloud",
        "--pointcloud_range",
        "80.0",
        "80.0",
        "16.0",
        "--pointcloud_resolution",
        "0.8",
        "--pointcloud_timeout",
        "120.0",
    ]


def copy_pointcloud_for_temporal_scenes(dataset_root, num_scenes):
    src = dataset_root / "pointcloud-0.ply"
    if not src.exists():
        raise FileNotFoundError(src)
    for scene_id in range(1, int(num_scenes)):
        dst = dataset_root / f"pointcloud-{scene_id}.ply"
        if not dst.exists():
            shutil.copy2(src, dst)


def patch_metadata(dataset_root, args):
    metadata_path = dataset_root / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    metadata.update(
        {
            "dataset_kind": "person_naturemanufacture_v1style_fast",
            "collector_wrapper": Path(__file__).name,
            "geometry_random_forest": False,
            "geometry_random_forest_note": (
                "This Flightmare_ws flightgym binding lacks YOPOv1 "
                "spawnTreesAndSavePointcloud(); collection uses fixed "
                "NatureManufacture geometry plus randomized target/camera/light."
            ),
            "unity_scene_id": 2,
            "unity_scene_name": "NatureManufacture",
            "scene_map": [
                {
                    "output_scene_id": scene_id,
                    "unity_scene_id": 2,
                    "unity_scene_name": "NatureManufacture",
                }
                for scene_id in range(int(args.num_scenes))
            ],
        }
    )
    metadata_path.write_text(json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8")


def main():
    args = parse_args()
    flightmare_path = Path(os.environ["FLIGHTMARE_PATH"]).resolve()
    os.environ.setdefault(
        "FLIGHTMARE_PERSON_OBJSET",
        str(
            flightmare_path.parent.parent
            / "person_assets/renderpeople/rp_posed_00178_29_OBJ"
        ),
    )
    dataset_root = resolve_under_flightmare(flightmare_path, args.output)

    if args.overwrite and dataset_root.exists():
        shutil.rmtree(dataset_root)
    if dataset_root.exists() and any(dataset_root.iterdir()) and not args.overwrite:
        raise FileExistsError(f"{dataset_root} exists; pass --overwrite")

    cmd = build_command(args, args.output)
    print(" ".join(cmd), flush=True)
    if args.dry_run:
        print(f"dataset_root={dataset_root}")
        return

    subprocess.run(cmd, check=True)
    copy_pointcloud_for_temporal_scenes(dataset_root, args.num_scenes)
    patch_metadata(dataset_root, args)
    print(f"dataset_root={dataset_root}")


if __name__ == "__main__":
    main()
