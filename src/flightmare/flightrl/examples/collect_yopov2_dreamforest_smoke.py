#!/usr/bin/env python3

import argparse
import json
import os
import signal
import shutil
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path

import cv2
import numpy as np

try:
    import yaml

    def yaml_load(text):
        return yaml.safe_load(text)

    def yaml_dump(data):
        return yaml.safe_dump(data, sort_keys=False)

except ModuleNotFoundError:
    from ruamel.yaml import YAML

    _yaml = YAML(typ="safe")

    def yaml_load(text):
        return _yaml.load(text)

    def yaml_dump(data):
        buffer = StringIO()
        _yaml.dump(data, buffer)
        return buffer.getvalue()


repo_root = Path(__file__).resolve().parents[2]
flightlib_root = repo_root / "flightlib"
sys.path.insert(0, str(flightlib_root))
sys.path.insert(0, str(flightlib_root / "build"))
from flightgym import QuadrotorEnv_v1


NATURE_MANUFACTURE_WATER_CENTERS_XY = np.asarray(
    [
        [66.5085, 135.11551],
        [48.04213, 136.79979],
        [49.9454, 119.71128],
        [101.51482, 190.54752],
        [63.78991, 145.93973],
        [68.11628, 59.470997],
        [69.95184, 124.54615],
        [61.11613, 112.26652],
    ],
    dtype=np.float32,
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Collect a YOPOv2-style person-target dataset in a Flightmare forest scene."
    )
    parser.add_argument("--output", default="flightrl/examples/generated/yopov2_100k")
    parser.add_argument("--scene_id", type=int, default=2)
    parser.add_argument("--fast_yopo_mode", action="store_true")
    parser.add_argument("--num_scenes", type=int, default=10)
    parser.add_argument("--total_images", type=int, default=100000)
    parser.add_argument("--num_sequences", type=int, default=None)
    parser.add_argument("--frames_per_sequence", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--width", type=int, default=160)
    parser.add_argument("--height", type=int, default=90)
    parser.add_argument("--horizontal_fov_deg", type=float, default=90.0)
    parser.add_argument("--warmup_frames", type=int, default=6)#预热帧数，开始记录前的稳定帧数
    parser.add_argument("--target_prefab_id", default="person_real") #目标预制件ID，使用Flightmare中预设的真实人类模型
    parser.add_argument("--target_visual_size", type=float, default=1.0) #目标视觉大小，控制目标在图像中的相对大小，默认为1.0表示正常大小，可以根据需要调整以增加或减少目标的视觉占比
    parser.add_argument("--collector_visual_size", type=float, default=0.0) #采集器视觉大小；采数据时默认隐藏，避免相机拍到自身模型。
    parser.add_argument("--target_root_z", type=float, default=2.0)
    parser.add_argument("--target_ground_clearance", type=float, default=0.05)
    parser.add_argument("--collector_ground_clearance", type=float, default=2.0)
    parser.add_argument(
        "--terrain_heightmap",
        default="flightrl/examples/generated/naturemanufacture_heightmap.csv",
    )
    parser.add_argument("--target_point_offset", type=float, nargs=3, default=[0.0, 0.0, 1.1]) #目标点偏移，默认标到人物上半身/头胸附近，减少落到腰腹或腿部
    parser.add_argument("--min_label_target_height", type=float, default=0.75)
    parser.add_argument(
        "--max_label_world_error",
        type=float,
        default=0.45,
        help="Reject positive labels whose depth back-projection is too far from the selected target point.",
    )
    parser.add_argument(
        "--target_face_camera",
        action="store_true",
        default=True,
        help="Orient positive person targets to face the collector/camera.",
    )
    parser.add_argument(
        "--random_target_yaw",
        action="store_false",
        dest="target_face_camera",
        help="Use random target yaw instead of facing the camera.",
    )
    parser.add_argument(
        "--target_face_camera_yaw_offset_deg",
        type=float,
        default=0.0,
        help="Extra yaw offset for prefab forward-axis calibration when facing the camera.",
    )
    parser.add_argument(
        "--target_yaw_jitter_deg",
        type=float,
        default=10.0,
        help="Random yaw jitter around the face-camera direction.",
    )
    parser.add_argument("--collector_base", type=float, nargs=3, default=[80.0, 80.0, 2.0])
    parser.add_argument("--tile_collectors_from_heightmap", action="store_true")
    parser.add_argument("--heightmap_tile_margin", type=float, default=8.0)
    parser.add_argument("--collector_xy_jitter", type=float, default=35.0) #采集器XY抖动，定义了采集器在XY平面上的随机抖动范围，默认为35.0表示采集器在XY平面上可以随机偏移最多35米，以增加数据集的多样性和挑战性
    parser.add_argument("--collector_z_jitter", type=float, default=1.0)
    parser.add_argument("--collector_motion_per_frame", type=float, nargs=3, default=[0.12, 0.03, 0.0])
    parser.add_argument("--collector_speed_min", type=float, default=0.05)
    parser.add_argument("--collector_speed_max", type=float, default=0.40)
    parser.add_argument("--yaw_random_deg", type=float, default=360.0)
    parser.add_argument("--roll_pitch_random_deg", type=float, default=15.0)
    parser.add_argument("--roll_pitch_sigma_deg", type=float, default=5.0)
    parser.add_argument("--target_forward_min", type=float, default=2.0) #目标前向最小距离，定义了目标在采集器前方的最小距离，默认为4.0表示目标至少在采集器前方4米处，可以根据需要调整以控制目标与采集器之间的近距离交互场景的数量
    parser.add_argument("--target_forward_max", type=float, default=6.0)
    parser.add_argument("--target_forward_mean", type=float, default=4.0)
    parser.add_argument("--target_forward_sigma", type=float, default=2.0 / 3.0)
    parser.add_argument("--target_lateral_span", type=float, default=6.0)#目标横向跨度，定义了目标在采集器前方的横向分布范围，默认为6.0表示目标在采集器前方的横向分布范围为6米，可以根据需要调整以增加或减少目标在采集器前方的横向多样性
    parser.add_argument("--target_forward_drift", type=float, default=1.0)#目标前向漂移，定义了目标在采集器前方的前向漂移范围，默认为1.0表示目标在采集器前方的前向漂移范围为1米，可以根据需要调整以增加或减少目标在采集器前方的动态变化
    parser.add_argument("--negative_sequence_ratio", type=float, default=0.1)#负序列比例，定义了数据集中负序列（没有目标的序列）的比例，默认为0.1表示数据集中约10%的序列将是负序列，可以根据需要调整以增加或减少负样本的数量，从而影响模型对无目标场景的鲁棒性
    parser.add_argument("--exact_negative_sequences", action="store_true", default=True)
    parser.add_argument("--random_negative_sequences", action="store_false", dest="exact_negative_sequences")
    parser.add_argument("--require_positive_visible", action="store_true", default=True)#要求正样本可见，控制是否要求正样本序列中至少有一定数量的帧中目标是可见的，默认为True表示要求正样本序列中至少有一定数量的帧中目标是可见的，可以根据需要调整以增加或减少数据集中目标被遮挡的情况，从而影响模型在遮挡场景下的性能
    parser.add_argument("--allow_occluded_positive", action="store_false", dest="require_positive_visible")#允许遮挡正样本，控制是否允许正样本序列中目标被完全遮挡，默认为False表示不允许正样本序列中目标被完全遮挡，可以根据需要调整以增加或减少数据集中目标被完全遮挡的情况，从而影响模型在极端遮挡场景下的性能
    parser.add_argument("--min_visible_positive_frames", type=int, default=1)#最小可见正样本帧数，定义了正样本序列中目标至少需要在多少帧中是可见的，默认为1表示正样本序列中至少需要有1帧目标是可见的，可以根据需要调整以增加或减少数据集中目标完全不可见的情况，从而影响模型在目标完全不可见场景下的性能
    parser.add_argument("--require_all_positive_frames_visible", action="store_true", default=True)
    parser.add_argument(
        "--allow_partial_positive_sequences",
        action="store_false",
        dest="require_all_positive_frames_visible",
    )
    parser.add_argument("--max_sequence_attempts", type=int, default=40)#最大序列尝试次数，定义了在收集一个满足要求的序列时允许的最大尝试次数，默认为40表示在收集一个满足要求的序列时最多允许尝试40次，如果在40次尝试后仍未成功收集到满足要求的序列，则会抛出错误，可以根据需要调整以增加或减少收集过程中的容错性和效率
    parser.add_argument("--enable_target_raycast", action="store_true", default=True)
    parser.add_argument("--disable_target_raycast", action="store_false", dest="enable_target_raycast")
    parser.add_argument("--raycast_depth_margin", type=float, default=0.30)
    parser.add_argument("--raycast_background_margin", type=float, default=0.80)
    parser.add_argument("--raycast_pixel_radius", type=int, default=1)
    parser.add_argument("--raycast_min_clear_points", type=int, default=3)
    parser.add_argument("--min_visible_target_fraction", type=float, default=0.5)
    parser.add_argument(
        "--require_label_depth_safe",
        action="store_true",
        help="Reject positive frames unless the selected label point has valid target-depth support.",
    )
    parser.add_argument("--label_visible_target_region", action="store_true", default=True)
    parser.add_argument(
        "--label_nominal_target_point",
        action="store_false",
        dest="label_visible_target_region",
    )
    parser.add_argument(
        "--label_from_image_diff",
        action="store_true",
        help="Render the same frame without the target and label the real target mask from RGB/depth difference.",
    )
    parser.add_argument("--image_diff_threshold", type=int, default=18)
    parser.add_argument("--image_diff_min_area", type=int, default=8)
    parser.add_argument("--image_diff_min_aspect", type=float, default=1.2)
    parser.add_argument("--image_diff_label_y_fraction", type=float, default=0.38)
    parser.add_argument("--image_diff_label_center_band", type=float, default=0.38)
    parser.add_argument("--max_label_model_radius", type=float, default=0.55)
    parser.add_argument("--max_label_model_height", type=float, default=1.85)
    parser.add_argument("--avoid_water", action="store_true", default=True)
    parser.add_argument("--allow_water_targets", action="store_false", dest="avoid_water")
    parser.add_argument("--water_exclusion_radius", type=float, default=25.0)
    parser.add_argument("--water_line_samples", type=int, default=9)
    parser.add_argument("--min_target_pixel_height", type=float, default=10.0)
    parser.add_argument("--min_target_pixel_width", type=float, default=2.0)
    parser.add_argument(
        "--sequence_modes",
        nargs="+",
        default=[
            "center",
            "edge",
            "grid_pos",
            "near",
            "far",
            "high_low",
            "side_fly",
            "backward",
            "occlusion",
            "hard_negative",
            "negative",
        ],
        choices=[
            "center",
            "edge",
            "grid_pos",
            "near",
            "far",
            "high_low",
            "side_fly",
            "backward",
            "lost",
            "occlusion",
            "hard_negative",
            "negative",
        ],
    )#序列模式，默认用于检测训练，正样本每帧应有可见目标区域；lost 可手动加入给时序/跟踪任务使用
    parser.add_argument("--save_pointcloud", action="store_true", default=True)
    parser.add_argument("--no_save_pointcloud", action="store_false", dest="save_pointcloud")#不保存点云，控制是否保存点云数据，默认为True表示保存点云数据，可以根据需要调整以节省存储空间或加快数据处理速度，但会失去点云相关的信息
    parser.add_argument("--save_overlay", action="store_true", default=True)
    parser.add_argument("--no_save_overlay", action="store_false", dest="save_overlay")
    parser.add_argument("--save_depth_png", action="store_true", default=True)
    parser.add_argument("--no_save_depth_png", action="store_false", dest="save_depth_png")
    parser.add_argument("--pointcloud_origin", type=float, nargs=3, default=None)#点云原点，定义了点云数据的原点位置，默认为None表示点云数据的原点将与采集器的位置相同，可以根据需要调整以改变点云数据的坐标系，从而影响模型对空间关系的理解
    parser.add_argument("--pointcloud_range", type=float, nargs=3, default=[80.0, 80.0, 16.0])
    parser.add_argument("--pointcloud_resolution", type=float, default=0.8)
    parser.add_argument("--pointcloud_timeout", type=float, default=60.0)
    parser.add_argument("--reuse_pointcloud", default="")
    parser.add_argument("--enable_domain_randomization", action="store_true", default=True)
    parser.add_argument("--disable_domain_randomization", action="store_false", dest="enable_domain_randomization")
    parser.add_argument("--domain_randomization_file", default="/tmp/flightmare_yopo_domain_randomization.json")
    parser.add_argument(
        "--unity_executable",
        default="",
        help="Path to RPG_Flightmare.x86_64. Empty means use FLIGHTMARE_PATH/flightrender/RPG_Flightmare/RPG_Flightmare.x86_64.",
    )
    parser.add_argument("--use_running_unity", action="store_true")
    parser.add_argument("--unity_launch_wait", type=float, default=8.0)
    args = parser.parse_args()
    if args.fast_yopo_mode:
        args.save_overlay = False
        args.warmup_frames = min(args.warmup_frames, 1)
        args.require_all_positive_frames_visible = True
        args.sequence_modes = [
            mode
            for mode in args.sequence_modes
            if mode not in ("lost", "occlusion")
        ]
        if "negative" not in args.sequence_modes:
            args.sequence_modes.append("negative")
    return args


def resolve_under_flightmare(flightmare_path, path_arg):
    path = Path(path_arg)
    if path.is_absolute():
        return path
    return flightmare_path / path


def launch_unity(flightmare_path, executable_arg, wait_sec):
    if executable_arg:
        executable = Path(executable_arg).expanduser().resolve()
    else:
        executable = flightmare_path / "flightrender/RPG_Flightmare/RPG_Flightmare.x86_64"
    if not executable.exists():
        raise FileNotFoundError(f"Unity executable not found: {executable}")

    log_path = Path("/tmp/flightmare_yopov2_dreamforest_smoke.log")
    cmd = [
        str(executable),
        "-screen-width",
        "1280",
        "-screen-height",
        "720",
        "-logFile",
        str(log_path),
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(executable.parent),
        start_new_session=True,
    )
    time.sleep(wait_sec)
    return proc, log_path


def stop_unity(proc):
    if proc is None or proc.poll() is not None:
        return
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)


def write_runtime_camera_config(flightmare_path, width, height, horizontal_fov_deg):
    cfg_path = flightmare_path / "flightlib/configs/quadrotor_env.yaml"
    original_text = cfg_path.read_text(encoding="utf-8")
    cfg = yaml_load(original_text)
    cfg["quadrotor_env"]["add_camera"] = True
    cfg["rgb_camera_left"] = cfg.get("rgb_camera_left", {})
    cfg["rgb_camera_left"]["width"] = int(width)
    cfg["rgb_camera_left"]["height"] = int(height)
    cfg["rgb_camera_left"]["fov"] = float(horizontal_fov_deg)
    cfg["rgb_camera_left"]["enable_depth"] = True
    cfg["rgb_camera_left"]["enable_segmentation"] = False
    cfg["rgb_camera_left"]["enable_opticalflow"] = False
    cfg["rgb_camera_left"]["t_BC"] = [0.0, 0.0, 0.1]
    cfg["rgb_camera_left"]["r_BC"] = [0.0, 0.0, -90.0]
    cfg_path.write_text(yaml_dump(cfg), encoding="utf-8")
    return cfg_path, original_text


def restore_runtime_camera_config(cfg_path, original_text):
    if cfg_path is not None and original_text is not None:
        cfg_path.write_text(original_text, encoding="utf-8")


def render_and_get_latest(env, rgb_buffer, depth_buffer, warmup_frames):
    rgb = None
    depth = None
    for _ in range(max(int(warmup_frames), 1)):
        env.render()
        if env.getRGBImage(rgb_buffer, True) and env.getDepthImage(depth_buffer):
            rgb = rgb_buffer.copy()
            depth = depth_buffer.copy()
    if rgb is None or depth is None:
        raise RuntimeError("Failed to retrieve rendered RGB/depth images.")
    return rgb, depth


def compute_vertical_fov_deg(horizontal_fov_deg, width, height):
    hor = np.deg2rad(horizontal_fov_deg)
    ver = 2.0 * np.arctan(np.tan(hor * 0.5) * (height / float(width)))
    return float(np.rad2deg(ver))


def camera_intrinsics_from_fov(width, height, horizontal_fov_deg, vertical_fov_deg):
    fx = width / (2.0 * np.tan(np.deg2rad(horizontal_fov_deg) * 0.5))
    fy = height / (2.0 * np.tan(np.deg2rad(vertical_fov_deg) * 0.5))
    return (
        np.asarray(fx, dtype=np.float32),
        np.asarray(fy, dtype=np.float32),
        np.asarray((width - 1) * 0.5, dtype=np.float32),
        np.asarray((height - 1) * 0.5, dtype=np.float32),
    )


def yaw_to_quat_wxyz(yaw_rad):
    return np.array(
        [np.cos(0.5 * yaw_rad), 0.0, 0.0, np.sin(0.5 * yaw_rad)],
        dtype=np.float32,
    )


def rpy_to_quat_wxyz(roll_rad, pitch_rad, yaw_rad):
    cr = np.cos(0.5 * roll_rad)
    sr = np.sin(0.5 * roll_rad)
    cp = np.cos(0.5 * pitch_rad)
    sp = np.sin(0.5 * pitch_rad)
    cy = np.cos(0.5 * yaw_rad)
    sy = np.sin(0.5 * yaw_rad)
    return np.array(
        [
            cr * cp * cy + sr * sp * sy,
            sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
        ],
        dtype=np.float32,
    )


def quat_conjugate_wxyz(quat):
    quat = np.asarray(quat, dtype=np.float32)
    return np.array([quat[0], -quat[1], -quat[2], -quat[3]], dtype=np.float32)


def quat_rotate_wxyz(quat, vec):
    quat = np.asarray(quat, dtype=np.float32)
    vec = np.asarray(vec, dtype=np.float32)
    w, x, y, z = quat
    q_vec = np.array([x, y, z], dtype=np.float32)
    uv = np.cross(q_vec, vec)
    uuv = np.cross(q_vec, uv)
    return vec + 2.0 * (w * uv + uuv)


def rotate_body_to_world_quat(vec_body, quat_wxyz):
    return quat_rotate_wxyz(quat_wxyz, vec_body)


def rotate_world_to_body_quat(vec_world, quat_wxyz):
    return quat_rotate_wxyz(quat_conjugate_wxyz(quat_wxyz), vec_world)


def yopo_state_body_from_positions(positions, quaternions, dt):
    positions = np.asarray(positions, dtype=np.float32)
    quaternions = np.asarray(quaternions, dtype=np.float32)
    if positions.shape[0] <= 1:
        return np.zeros((positions.shape[0], 6), dtype=np.float32)
    vel_world = np.gradient(positions, float(dt), axis=0).astype(np.float32)
    acc_world = np.gradient(vel_world, float(dt), axis=0).astype(np.float32)
    state_body = np.zeros((positions.shape[0], 6), dtype=np.float32)
    for idx, quat in enumerate(quaternions):
        state_body[idx, 0:3] = rotate_world_to_body_quat(vel_world[idx], quat)
        state_body[idx, 3:6] = rotate_world_to_body_quat(acc_world[idx], quat)
    return state_body


def rotate_body_to_world(vec_body, yaw_rad):
    c = np.cos(yaw_rad)
    s = np.sin(yaw_rad)
    vec_world = np.array(vec_body, dtype=np.float32).copy()
    x = vec_world[0]
    y = vec_world[1]
    vec_world[0] = c * x - s * y
    vec_world[1] = s * x + c * y
    return vec_world


def sample_domain_randomization(rng):
    fog_density = float(rng.choice([0.0, rng.uniform(0.002, 0.018)]))
    fog_gray = float(rng.uniform(0.45, 0.72))
    density_mode = str(rng.choice(["sparse", "normal", "dense"]))
    if density_mode == "sparse":
        tree_distance = float(rng.uniform(45.0, 90.0))
        detail_distance = float(rng.uniform(20.0, 45.0))
        detail_density = float(rng.uniform(0.25, 0.55))
    elif density_mode == "dense":
        tree_distance = float(rng.uniform(260.0, 1200.0))
        detail_distance = float(rng.uniform(70.0, 140.0))
        detail_density = float(rng.uniform(0.8, 1.0))
    else:
        tree_distance = float(rng.uniform(120.0, 260.0))
        detail_distance = float(rng.uniform(45.0, 80.0))
        detail_density = float(rng.uniform(0.55, 0.85))

    return {
        "lightIntensity": float(rng.uniform(0.45, 1.45)),
        "lightYawDeg": float(rng.uniform(0.0, 360.0)),
        "lightPitchDeg": float(rng.uniform(22.0, 72.0)),
        "ambientIntensity": float(rng.uniform(0.55, 1.35)),
        "fogDensity": fog_density,
        "fogR": fog_gray,
        "fogG": float(np.clip(fog_gray + rng.uniform(-0.04, 0.05), 0.0, 1.0)),
        "fogB": float(np.clip(fog_gray + rng.uniform(-0.02, 0.08), 0.0, 1.0)),
        "skyExposure": float(rng.uniform(0.55, 1.35)),
        "treeDistance": tree_distance,
        "treeBillboardDistance": float(max(30.0, min(tree_distance, rng.uniform(45.0, 160.0)))),
        "detailObjectDistance": detail_distance,
        "detailObjectDensity": detail_density,
        "treeDensityMode": density_mode,
    }


def write_domain_randomization(path, config):
    Path(path).write_text(json.dumps(config, indent=2, sort_keys=True), encoding="utf-8")


def rotate_world_to_body(vec_world, yaw_rad):
    c = np.cos(yaw_rad)
    s = np.sin(yaw_rad)
    vec_body = np.array(vec_world, dtype=np.float32).copy()
    x = vec_body[0]
    y = vec_body[1]
    vec_body[0] = c * x + s * y
    vec_body[1] = -s * x + c * y
    return vec_body


class TerrainHeightMap:
    def __init__(self, path):
        self.path = Path(path)
        header = self.path.read_text(encoding="utf-8").splitlines()[0]
        parts = {}
        for item in header.lstrip("#").strip().split():
            if "=" in item:
                key, value = item.split("=", 1)
                parts[key] = value
        self.x_min = float(parts["x_min"])
        self.y_min = float(parts["y_min"])
        self.step = float(parts["step"])
        self.width = int(parts["width"])
        self.height = int(parts["height"])
        self.values = np.loadtxt(self.path, delimiter=",", comments="#").astype(np.float32)
        if self.values.shape != (self.height, self.width):
            raise ValueError(
                f"Heightmap shape mismatch: expected {(self.height, self.width)}, got {self.values.shape}"
            )

    def sample(self, x, y):
        fx = (float(x) - self.x_min) / self.step
        fy = (float(y) - self.y_min) / self.step
        fx = float(np.clip(fx, 0.0, self.width - 1.0))
        fy = float(np.clip(fy, 0.0, self.height - 1.0))
        x0 = int(np.floor(fx))
        y0 = int(np.floor(fy))
        x1 = min(x0 + 1, self.width - 1)
        y1 = min(y0 + 1, self.height - 1)
        tx = fx - x0
        ty = fy - y0
        h00 = self.values[y0, x0]
        h10 = self.values[y0, x1]
        h01 = self.values[y1, x0]
        h11 = self.values[y1, x1]
        return float(
            (1.0 - tx) * (1.0 - ty) * h00
            + tx * (1.0 - ty) * h10
            + (1.0 - tx) * ty * h01
            + tx * ty * h11
        )

    def finite_bounds(self):
        finite = np.isfinite(self.values)
        if not np.any(finite):
            raise ValueError(f"Heightmap has no finite cells: {self.path}")
        ys, xs = np.nonzero(finite)
        x_min = self.x_min + float(xs.min()) * self.step
        x_max = self.x_min + float(xs.max()) * self.step
        y_min = self.y_min + float(ys.min()) * self.step
        y_max = self.y_min + float(ys.max()) * self.step
        return x_min, x_max, y_min, y_max


def heightmap_tile_centers(heightmap, num_tiles, margin):
    x_min, x_max, y_min, y_max = heightmap.finite_bounds()
    margin = max(float(margin), 0.0)
    if x_max - x_min > 2.0 * margin:
        x_min += margin
        x_max -= margin
    if y_max - y_min > 2.0 * margin:
        y_min += margin
        y_max -= margin

    cols = int(np.ceil(np.sqrt(float(num_tiles))))
    rows = int(np.ceil(float(num_tiles) / float(cols)))
    if (x_max - x_min) < (y_max - y_min):
        rows, cols = cols, rows

    centers = []
    for row in range(rows):
        for col in range(cols):
            if len(centers) >= num_tiles:
                break
            x0 = x_min + (x_max - x_min) * col / float(cols)
            x1 = x_min + (x_max - x_min) * (col + 1) / float(cols)
            y0 = y_min + (y_max - y_min) * row / float(rows)
            y1 = y_min + (y_max - y_min) * (row + 1) / float(rows)
            centers.append(np.array([(x0 + x1) * 0.5, (y0 + y1) * 0.5], dtype=np.float32))
    return centers


def project_body_point(rel_body, width, height, horizontal_fov_deg, vertical_fov_deg):
    if rel_body[0] <= 0.0:
        return None
    tan_h = np.tan(np.deg2rad(horizontal_fov_deg) * 0.5)
    tan_v = np.tan(np.deg2rad(vertical_fov_deg) * 0.5)
    u = -(rel_body[1] / rel_body[0]) / tan_h * (width * 0.5) + (width - 1) * 0.5
    v = -(rel_body[2] / rel_body[0]) / tan_v * (height * 0.5) + (height - 1) * 0.5
    if u < 0 or u >= width or v < 0 or v >= height:
        return None
    return np.array([u, v], dtype=np.float32)


def backproject_pixel_to_body(pixel, depth_value, width, height, horizontal_fov_deg, vertical_fov_deg):
    if pixel[0] < 0.0 or pixel[1] < 0.0 or not np.isfinite(depth_value) or depth_value <= 0.0:
        return None
    tan_h = np.tan(np.deg2rad(horizontal_fov_deg) * 0.5)
    tan_v = np.tan(np.deg2rad(vertical_fov_deg) * 0.5)
    x = float(depth_value)
    y = -((float(pixel[0]) - (width - 1) * 0.5) / (width * 0.5)) * tan_h * x
    z = -((float(pixel[1]) - (height - 1) * 0.5) / (height * 0.5)) * tan_v * x
    return np.array([x, y, z], dtype=np.float32)


def backproject_pixel_to_world(
    pixel,
    depth_value,
    collector_pos_world,
    quat_wxyz,
    width,
    height,
    horizontal_fov_deg,
    vertical_fov_deg,
):
    body = backproject_pixel_to_body(
        pixel, depth_value, width, height, horizontal_fov_deg, vertical_fov_deg
    )
    if body is None:
        return None
    return np.asarray(collector_pos_world, dtype=np.float32) + rotate_body_to_world_quat(
        body, quat_wxyz
    )


def sample_forward_distance(args, rng, min_value=None, max_value=None, mean=None):
    lo = args.target_forward_min if min_value is None else min_value
    hi = args.target_forward_max if max_value is None else max_value
    center = args.target_forward_mean if mean is None else mean
    value = rng.normal(center, args.target_forward_sigma)
    return float(np.clip(value, lo, hi))


def randomize_motion_speed(motion, args, rng):
    motion = np.asarray(motion, dtype=np.float32).copy()
    speed = float(rng.uniform(args.collector_speed_min, args.collector_speed_max))
    norm = float(np.linalg.norm(motion[0:2]))
    if norm <= 1e-6:
        motion[0] = speed
        motion[1] = 0.0
    else:
        motion[0:2] *= speed / norm
    return motion, speed


def resolve_total_sequences(args):
    if args.num_sequences is not None:
        return int(args.num_sequences)
    return int(np.ceil(args.total_images / float(args.frames_per_sequence)))


def dataset_indices(global_seq_idx, total_sequences, num_scenes):
    num_scenes = max(int(num_scenes), 1)
    sequences_per_scene = int(np.ceil(total_sequences / float(num_scenes)))
    scene_idx = min(global_seq_idx // sequences_per_scene, num_scenes - 1)
    seq_idx_in_scene = global_seq_idx - scene_idx * sequences_per_scene
    return scene_idx, seq_idx_in_scene


def choose_sequence_mode(global_seq_idx, args, rng):
    positive_modes = [mode for mode in args.sequence_modes if mode != "negative"]
    if not positive_modes:
        positive_modes = ["center"]

    if args.exact_negative_sequences and args.negative_sequence_ratio > 0.0:
        negative_period = max(int(round(1.0 / args.negative_sequence_ratio)), 1)
        if (global_seq_idx + 1) % negative_period == 0:
            return "negative"
        positive_idx = global_seq_idx - (global_seq_idx // negative_period)
        return positive_modes[positive_idx % len(positive_modes)]

    sequence_mode = args.sequence_modes[global_seq_idx % len(args.sequence_modes)]
    if sequence_mode != "negative" and rng.random() < args.negative_sequence_ratio:
        sequence_mode = "negative"
    return sequence_mode


def sequence_mode_occurrence_index(global_seq_idx, mode, args):
    positive_modes = [item for item in args.sequence_modes if item != "negative"]
    if not positive_modes:
        return int(global_seq_idx)

    if args.exact_negative_sequences and args.negative_sequence_ratio > 0.0:
        negative_period = max(int(round(1.0 / args.negative_sequence_ratio)), 1)
        positive_idx = global_seq_idx - (global_seq_idx // negative_period)
        if mode in positive_modes:
            mode_offset = positive_modes.index(mode)
            return max(0, int((positive_idx - mode_offset) // len(positive_modes)))
        return int(global_seq_idx // negative_period)

    if mode in args.sequence_modes:
        mode_offset = args.sequence_modes.index(mode)
        return max(0, int((global_seq_idx - mode_offset) // len(args.sequence_modes)))
    return int(global_seq_idx)


def sequence_parameters(mode, args, rng, frames_per_sequence, sequence_index=0):
    base_motion = np.array(args.collector_motion_per_frame, dtype=np.float32)
    forward = sample_forward_distance(args, rng)
    lateral_span = float(args.target_lateral_span)
    lateral_center = rng.uniform(-0.5 * lateral_span, 0.5 * lateral_span)
    forward_drift = rng.uniform(-args.target_forward_drift, args.target_forward_drift)
    z_offsets = np.zeros(frames_per_sequence, dtype=np.float32)
    keep_target_stationary = False
    grid_cell = np.asarray([-1, -1], dtype=np.int32)
    target_is_hard_negative = False

    if mode == "center":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.uniform(-0.35, 0.35) * args.target_lateral_span
        lateral_span = min(1.2, args.target_lateral_span)
    elif mode == "edge":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.choice([-1.0, 1.0]) * rng.uniform(0.55, 0.8) * forward
        lateral_span = min(1.4, args.target_lateral_span)
    elif mode == "grid_pos":
        cell_x = int(sequence_index % 5)
        cell_y = int((sequence_index // 5) % 3)
        grid_cell = np.asarray([cell_x, cell_y], dtype=np.int32)
        forward = sample_forward_distance(
            args,
            rng,
            args.target_forward_min,
            args.target_forward_max,
            args.target_forward_mean,
        )
        u = (cell_x + float(rng.uniform(0.35, 0.65))) * args.width / 5.0
        tan_h = np.tan(np.deg2rad(args.horizontal_fov_deg) * 0.5)
        lateral_center = -(
            (u - (args.width - 1) * 0.5) / (args.width * 0.5)
        ) * tan_h * forward
        lateral_span = min(0.45, args.target_lateral_span)
        z_center = [-0.75, -0.05, 0.50][cell_y]
        z_offsets = np.full(frames_per_sequence, z_center, dtype=np.float32)
        if frames_per_sequence > 1:
            z_offsets += np.linspace(-0.08, 0.08, frames_per_sequence, dtype=np.float32)
    elif mode == "near":
        forward = sample_forward_distance(args, rng, args.target_forward_min, min(args.target_forward_max, 3.2), args.target_forward_min + 0.5)
        lateral_center = rng.uniform(-0.35, 0.35) * args.target_lateral_span
        lateral_span = min(1.2, args.target_lateral_span)
    elif mode == "far":
        forward = sample_forward_distance(args, rng, max(args.target_forward_min, args.target_forward_max - 1.0), args.target_forward_max, args.target_forward_max - 0.4)
        lateral_center = rng.uniform(-0.45, 0.45) * args.target_lateral_span
        lateral_span = min(1.6, args.target_lateral_span)
    elif mode == "high_low":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.uniform(-0.35, 0.35) * args.target_lateral_span
        lateral_span = min(1.4, args.target_lateral_span)
        z_offsets = np.linspace(-0.35, 0.45, frames_per_sequence, dtype=np.float32)
    elif mode == "side_fly":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.uniform(-0.4, 0.4) * args.target_lateral_span
        lateral_span = min(1.6, args.target_lateral_span)
        base_motion = np.array([0.0, rng.choice([-1.0, 1.0]) * 0.25, 0.0], dtype=np.float32)
        keep_target_stationary = True
    elif mode == "backward":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.uniform(-0.35, 0.35) * args.target_lateral_span
        lateral_span = min(1.4, args.target_lateral_span)
        base_motion = np.array([-0.20, 0.0, 0.0], dtype=np.float32)
        keep_target_stationary = True
    elif mode == "lost":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.choice([-1.0, 1.0]) * 0.85 * forward
        lateral_span = 1.0 * forward
    elif mode == "occlusion":
        forward = sample_forward_distance(args, rng, args.target_forward_min, args.target_forward_max, args.target_forward_mean)
        lateral_center = rng.uniform(-0.5, 0.5) * args.target_lateral_span
        lateral_span = min(2.2, args.target_lateral_span * 1.2)
        keep_target_stationary = True
    elif mode == "hard_negative":
        target_is_hard_negative = True
        variant = int(rng.integers(0, 3))
        if variant == 0:
            forward = sample_forward_distance(
                args,
                rng,
                max(args.target_forward_min, 2.4),
                min(max(args.target_forward_max, 4.0), 5.5),
                args.target_forward_mean,
            )
            lateral_center = rng.choice([-1.0, 1.0]) * rng.uniform(0.92, 1.25) * forward
            lateral_span = min(0.6, args.target_lateral_span)
        elif variant == 1:
            forward = float(rng.uniform(max(args.target_forward_max + 0.8, 6.4), max(args.target_forward_max + 2.8, 8.4)))
            lateral_center = rng.uniform(-0.25, 0.25) * args.target_lateral_span
            lateral_span = min(0.6, args.target_lateral_span)
        else:
            forward = sample_forward_distance(
                args,
                rng,
                max(args.target_forward_min, 2.2),
                min(max(args.target_forward_max, 4.0), 5.2),
                args.target_forward_mean,
            )
            lateral_center = rng.choice([-1.0, 1.0]) * rng.uniform(0.78, 1.02) * forward
            lateral_span = min(1.0, args.target_lateral_span)
        keep_target_stationary = True

    lateral_offsets = np.linspace(
        -0.5 * lateral_span,
        0.5 * lateral_span,
        frames_per_sequence,
        dtype=np.float32,
    )
    base_motion, collector_speed = randomize_motion_speed(base_motion, args, rng)
    return {
        "motion": base_motion,
        "collector_speed_per_frame": collector_speed,
        "forward": float(forward),
        "lateral_center": float(lateral_center),
        "lateral_offsets": lateral_offsets,
        "forward_drift": float(forward_drift),
        "z_offsets": z_offsets,
        "keep_target_stationary": keep_target_stationary,
        "grid_cell": grid_cell,
        "target_is_hard_negative": target_is_hard_negative,
    }


def draw_marker(image, pixel):
    overlay = image.copy()
    if pixel[0] < 0 or pixel[1] < 0:
        return overlay
    center = (int(round(pixel[0])), int(round(pixel[1])))
    size = max(3, min(image.shape[0], image.shape[1]) // 60)
    cv2.line(overlay, (center[0] - size, center[1]), (center[0] + size, center[1]), (0, 0, 255), 1)
    cv2.line(overlay, (center[0], center[1] - size), (center[0], center[1] + size), (0, 0, 255), 1)
    return overlay


def image_diff_target_region(
    rgb,
    background_rgb,
    depth,
    background_depth,
    nominal_pixel,
    threshold,
    min_area,
    min_aspect,
    label_y_fraction,
    label_center_band,
):
    diff = cv2.absdiff(rgb, background_rgb)
    rgb_changed = np.max(diff, axis=2) >= int(threshold)
    depth = np.asarray(depth, dtype=np.float32)
    background_depth = np.asarray(background_depth, dtype=np.float32)
    target_is_closer = (
        np.isfinite(depth)
        & np.isfinite(background_depth)
        & (depth > 0.0)
        & (background_depth > depth + 0.08)
    )
    mask = (rgb_changed & target_is_closer).astype(np.uint8) * 255
    kernel = np.ones((3, 3), dtype=np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    candidates = []
    for idx in range(1, num_labels):
        area = int(stats[idx, cv2.CC_STAT_AREA])
        if area < int(min_area):
            continue
        x = int(stats[idx, cv2.CC_STAT_LEFT])
        y = int(stats[idx, cv2.CC_STAT_TOP])
        w = int(stats[idx, cv2.CC_STAT_WIDTH])
        h = int(stats[idx, cv2.CC_STAT_HEIGHT])
        if w <= 0 or h <= 0 or float(h) / float(w) < float(min_aspect):
            continue
        bbox_center = np.asarray(centroids[idx], dtype=np.float32)
        component_mask = labels == idx
        center_band = float(np.clip(label_center_band, 0.1, 1.0))
        band_half_width = max(1.0, 0.5 * center_band * float(w))
        band_x0 = max(x, int(round(x + 0.5 * w - band_half_width)))
        band_x1 = min(x + w, int(round(x + 0.5 * w + band_half_width)) + 1)
        band_y0 = max(y, int(round(y + 0.12 * h)))
        band_y1 = min(y + h, int(round(y + 0.68 * h)) + 1)
        # y is image-down. This aims at upper torso/head center and avoids T-pose arms.
        desired = np.asarray(
            [x + 0.5 * float(w), y + float(np.clip(label_y_fraction, 0.1, 0.8)) * float(h)],
            dtype=np.float32,
        )
        ys, xs = np.nonzero(component_mask)
        central = (
            (xs >= band_x0)
            & (xs < band_x1)
            & (ys >= band_y0)
            & (ys < band_y1)
        )
        if np.any(central):
            candidate_pixels = np.stack([xs[central], ys[central]], axis=1).astype(np.float32)
        else:
            candidate_pixels = np.stack([xs, ys], axis=1).astype(np.float32)
        distances = np.linalg.norm(candidate_pixels - desired[None, :], axis=1)
        center = candidate_pixels[int(np.argmin(distances))]
        if nominal_pixel[0] >= 0.0 and nominal_pixel[1] >= 0.0:
            distance = float(np.linalg.norm(bbox_center - nominal_pixel.astype(np.float32)))
        else:
            distance = 0.0
        candidates.append((distance, -area, center, w, h, area))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, _, center, width, height, area = candidates[0]
    return {
        "pixel": center.astype(np.float32),
        "width": float(width),
        "height": float(height),
        "area": int(area),
    }


def sample_depth_at_pixel(depth, pixel, radius=1):
    if pixel[0] < 0 or pixel[1] < 0:
        return np.nan
    x = int(round(float(pixel[0])))
    y = int(round(float(pixel[1])))
    if x < 0 or x >= depth.shape[1] or y < 0 or y >= depth.shape[0]:
        return np.nan
    x0 = max(0, x - radius)
    x1 = min(depth.shape[1], x + radius + 1)
    y0 = max(0, y - radius)
    y1 = min(depth.shape[0], y + radius + 1)
    patch = depth[y0:y1, x0:x1]
    finite = patch[np.isfinite(patch) & (patch > 0.0)]
    if finite.size == 0:
        return np.nan
    return float(np.median(finite))


def target_raycast_offsets_world():
    offsets = []
    for z in [0.95, 1.15, 1.35, 1.55, 1.70]:
        half_width = 0.12 if z >= 1.55 else 0.18
        for y in [-half_width, 0.0, half_width]:
            offsets.append([0.0, y, z])
    return np.asarray(offsets, dtype=np.float32)


def target_raycast_point_count():
    return int(target_raycast_offsets_world().shape[0])


def target_raycast_points_body(target_pos_world, collector_pos_world, quat_wxyz):
    world_offsets = target_raycast_offsets_world()
    target_points_world = np.asarray(target_pos_world, dtype=np.float32)[None, :] + world_offsets
    return np.asarray(
        [
            rotate_world_to_body_quat(point - collector_pos_world, quat_wxyz)
            for point in target_points_world
        ],
        dtype=np.float32,
    )


def target_raycast_points_world(target_pos_world):
    world_offsets = target_raycast_offsets_world()
    return np.asarray(target_pos_world, dtype=np.float32)[None, :] + world_offsets


def depth_raycast_visibility(
    depth,
    rel_body_points,
    width,
    height,
    horizontal_fov_deg,
    vertical_fov_deg,
    depth_margin,
    background_margin,
    pixel_radius,
):
    clear_count = 0
    blocked_count = 0
    projected_count = 0
    sampled_depths = []
    sampled_pixels = []
    clear_mask = []
    depth_safe_mask = []

    for rel_body in rel_body_points:
        pixel = project_body_point(
            rel_body,
            width,
            height,
            horizontal_fov_deg,
            vertical_fov_deg,
        )
        if pixel is None:
            sampled_pixels.append([-1.0, -1.0])
            sampled_depths.append(np.nan)
            clear_mask.append(False)
            depth_safe_mask.append(False)
            continue

        projected_count += 1
        depth_at_pixel = sample_depth_at_pixel(depth, pixel, radius=pixel_radius)
        target_depth = float(rel_body[0])
        sampled_pixels.append([float(pixel[0]), float(pixel[1])])
        sampled_depths.append(depth_at_pixel)
        depth_is_clear = (
            np.isfinite(depth_at_pixel)
            and depth_at_pixel + depth_margin >= target_depth
        )
        depth_is_safe = (
            depth_is_clear
            and depth_at_pixel <= target_depth + background_margin
        )
        if depth_is_clear:
            clear_count += 1
            clear_mask.append(True)
        else:
            blocked_count += 1
            clear_mask.append(False)
        depth_safe_mask.append(bool(depth_is_safe))

    return {
        "clear": blocked_count == 0 and projected_count > 0,
        "clear_count": clear_count,
        "blocked_count": blocked_count,
        "projected_count": projected_count,
        "visible_fraction": (
            float(clear_count) / float(projected_count) if projected_count > 0 else 0.0
        ),
        "sampled_pixels": np.asarray(sampled_pixels, dtype=np.float32),
        "sampled_depths": np.asarray(sampled_depths, dtype=np.float32),
        "clear_mask": np.asarray(clear_mask, dtype=np.bool_),
        "depth_safe_mask": np.asarray(depth_safe_mask, dtype=np.bool_),
    }


def choose_visible_target_point(raycast_result):
    clear_indices = np.flatnonzero(raycast_result["clear_mask"])
    if clear_indices.size == 0:
        return -1
    preferred_order = [1, 2, 3, 4, 0]
    for index in preferred_order:
        if index in clear_indices:
            return int(index)
    return int(clear_indices[0])


def visible_target_region(
    raycast_result,
    target_root_world,
    target_body_points,
    target_world_points,
    desired_height,
    min_label_height,
):
    sampled_pixels = np.asarray(raycast_result["sampled_pixels"], dtype=np.float32)
    clear_mask = np.asarray(raycast_result["clear_mask"], dtype=np.bool_)
    depth_safe_mask = np.asarray(raycast_result["depth_safe_mask"], dtype=np.bool_)
    all_world_points = np.asarray(target_world_points, dtype=np.float32)
    all_heights = all_world_points[:, 2] - float(np.asarray(target_root_world, dtype=np.float32)[2])
    in_frame = sampled_pixels[:, 0] >= 0.0
    visible_mask = clear_mask & in_frame
    high_enough_mask = all_heights >= float(min_label_height)
    visible_label_mask = visible_mask & high_enough_mask
    label_mask = visible_label_mask & depth_safe_mask
    label_depth_safe = bool(np.any(label_mask))
    label_indices = np.flatnonzero(label_mask if label_depth_safe else visible_label_mask)
    if label_indices.size == 0:
        return None

    visible_pixels = sampled_pixels[label_indices]
    visible_body_points = np.asarray(target_body_points, dtype=np.float32)[label_indices]
    visible_world_points = all_world_points[label_indices]
    visible_offsets = visible_world_points - np.asarray(target_root_world, dtype=np.float32)[None, :]
    visible_heights = visible_world_points[:, 2] - float(target_root_world[2])
    centerline_distance = np.abs(visible_offsets[:, 1])
    height_error = np.abs(visible_heights - float(desired_height))
    selection_cost = height_error + 4.0 * centerline_distance
    selected_local_index = int(np.argmin(selection_cost))
    pixel = visible_pixels[selected_local_index].astype(np.float32)
    rel_body = visible_body_points[selected_local_index].astype(np.float32)
    target_world = visible_world_points[selected_local_index].astype(np.float32)
    min_xy = np.min(visible_pixels, axis=0)
    max_xy = np.max(visible_pixels, axis=0)
    return {
        "pixel": pixel,
        "rel_body": rel_body,
        "target_world": target_world,
        "width": float(max_xy[0] - min_xy[0]),
        "height": float(max_xy[1] - min_xy[1]),
        "indices": label_indices.astype(np.int32),
        "selected_index": int(label_indices[selected_local_index]),
        "label_depth_safe": label_depth_safe,
    }


def pixel_extent(sampled_pixels):
    sampled_pixels = np.asarray(sampled_pixels, dtype=np.float32)
    valid = sampled_pixels[:, 0] >= 0.0
    if not np.any(valid):
        return 0.0, 0.0
    points = sampled_pixels[valid]
    width = float(np.max(points[:, 0]) - np.min(points[:, 0]))
    height = float(np.max(points[:, 1]) - np.min(points[:, 1]))
    return width, height


def projected_body_point_pixels(
    rel_body_points,
    width,
    height,
    horizontal_fov_deg,
    vertical_fov_deg,
):
    pixels = []
    for rel_body in rel_body_points:
        pixel = project_body_point(
            rel_body,
            width,
            height,
            horizontal_fov_deg,
            vertical_fov_deg,
        )
        if pixel is None:
            pixels.append([-1.0, -1.0])
        else:
            pixels.append([float(pixel[0]), float(pixel[1])])
    return np.asarray(pixels, dtype=np.float32)


def point_near_water(point_xy, centers_xy, radius):
    point_xy = np.asarray(point_xy, dtype=np.float32)
    return bool(np.min(np.linalg.norm(centers_xy - point_xy[None, :], axis=1)) < radius)


def segment_near_water(start_xy, end_xy, centers_xy, radius, samples):
    sample_count = max(int(samples), 2)
    points = np.linspace(
        np.asarray(start_xy, dtype=np.float32),
        np.asarray(end_xy, dtype=np.float32),
        sample_count,
        dtype=np.float32,
    )
    distances = np.linalg.norm(centers_xy[:, None, :] - points[None, :, :], axis=2)
    return bool(np.min(distances) < radius)


def build_vec_config(flightmare_path, args):
    vec_cfg = yaml_load((flightmare_path / "flightlib/configs/vec_env.yaml").read_text(encoding="utf-8"))
    vec_cfg["env"]["seed"] = int(args.seed)
    vec_cfg["env"]["scene_id"] = int(args.scene_id)
    vec_cfg["env"]["num_envs"] = 2
    vec_cfg["env"]["num_threads"] = 2
    vec_cfg["env"]["render"] = True
    vec_cfg["env"]["camera_env_ids"] = [0]
    vec_cfg["env"]["target_object_env_ids"] = [1]
    vec_cfg["env"]["target_object_prefab_id"] = args.target_prefab_id
    return vec_cfg


def save_depth(depth_path, depth_png_path, depth):
    np.save(depth_path, depth.astype(np.float32))
    finite = np.nan_to_num(depth, nan=0.0, posinf=0.0, neginf=0.0)
    depth_mm = np.clip(finite * 1000.0, 0, np.iinfo(np.uint16).max).astype(np.uint16)
    cv2.imwrite(str(depth_png_path), depth_mm)


def read_ply_vertex_count(pointcloud_file):
    with open(pointcloud_file, "rb") as f:
        for raw_line in f:
            line = raw_line.decode("ascii", errors="ignore").strip()
            if line.startswith("element vertex "):
                return int(line.split()[-1])
            if line == "end_header":
                break
    return 0


def main():
    args = parse_args()
    rng = np.random.default_rng(args.seed)

    flightmare_path = Path(os.environ["FLIGHTMARE_PATH"]).resolve()
    dataset_root = resolve_under_flightmare(flightmare_path, args.output)
    dataset_root.mkdir(parents=True, exist_ok=True)
    terrain_heightmap_path = resolve_under_flightmare(flightmare_path, args.terrain_heightmap)
    terrain_heightmap = None
    if terrain_heightmap_path.exists():
        terrain_heightmap = TerrainHeightMap(terrain_heightmap_path)
    total_sequences = resolve_total_sequences(args)
    total_images = total_sequences * args.frames_per_sequence

    camera_cfg_path = None
    camera_cfg_backup = None
    unity_proc = None
    unity_log = None
    env = None

    metadata = {
        "scene_id": args.scene_id,
        "scene_name": "NatureManufacture",
        "num_scenes": args.num_scenes,
        "fast_yopo_mode": args.fast_yopo_mode,
        "target_prefab_id": args.target_prefab_id,
        "width": args.width,
        "height": args.height,
        "horizontal_fov_deg": args.horizontal_fov_deg,
        "camera_t_BC": [0.0, 0.0, 0.1],
        "camera_r_BC_deg": [0.0, 0.0, -90.0],
        "num_sequences": total_sequences,
        "requested_total_images": args.total_images,
        "actual_total_images": total_images,
        "frames_per_sequence": args.frames_per_sequence,
        "collector_base": args.collector_base,
        "collector_xy_jitter": args.collector_xy_jitter,
        "collector_z_jitter": args.collector_z_jitter,
        "collector_motion_per_frame": args.collector_motion_per_frame,
        "collector_speed_min": args.collector_speed_min,
        "collector_speed_max": args.collector_speed_max,
        "yaw_random_deg": args.yaw_random_deg,
        "roll_pitch_random_deg": args.roll_pitch_random_deg,
        "roll_pitch_sigma_deg": args.roll_pitch_sigma_deg,
        "target_forward_min": args.target_forward_min,
        "target_forward_max": args.target_forward_max,
        "target_forward_mean": args.target_forward_mean,
        "target_forward_sigma": args.target_forward_sigma,
        "target_lateral_span": args.target_lateral_span,
        "target_forward_drift": args.target_forward_drift,
        "negative_sequence_ratio": args.negative_sequence_ratio,
        "exact_negative_sequences": args.exact_negative_sequences,
        "require_positive_visible": args.require_positive_visible,
        "min_visible_positive_frames": args.min_visible_positive_frames,
        "require_all_positive_frames_visible": args.require_all_positive_frames_visible,
        "max_sequence_attempts": args.max_sequence_attempts,
        "enable_target_raycast": args.enable_target_raycast,
        "raycast_depth_margin": args.raycast_depth_margin,
        "raycast_background_margin": args.raycast_background_margin,
        "raycast_pixel_radius": args.raycast_pixel_radius,
        "raycast_min_clear_points": args.raycast_min_clear_points,
        "min_visible_target_fraction": args.min_visible_target_fraction,
        "require_label_depth_safe": args.require_label_depth_safe,
        "label_visible_target_region": args.label_visible_target_region,
        "label_from_image_diff": args.label_from_image_diff,
        "image_diff_threshold": args.image_diff_threshold,
        "image_diff_min_area": args.image_diff_min_area,
        "image_diff_min_aspect": args.image_diff_min_aspect,
        "image_diff_label_y_fraction": args.image_diff_label_y_fraction,
        "image_diff_label_center_band": args.image_diff_label_center_band,
        "max_label_model_radius": args.max_label_model_radius,
        "max_label_model_height": args.max_label_model_height,
        "avoid_water": args.avoid_water,
        "water_exclusion_radius": args.water_exclusion_radius,
        "water_line_samples": args.water_line_samples,
        "water_centers_xy": NATURE_MANUFACTURE_WATER_CENTERS_XY.tolist(),
        "min_target_pixel_height": args.min_target_pixel_height,
        "min_target_pixel_width": args.min_target_pixel_width,
        "sequence_modes": args.sequence_modes,
        "save_pointcloud": args.save_pointcloud,
        "save_overlay": args.save_overlay,
        "save_depth_png": args.save_depth_png,
        "enable_domain_randomization": args.enable_domain_randomization,
        "domain_randomization_file": args.domain_randomization_file,
        "target_root_z": args.target_root_z,
        "target_ground_clearance": args.target_ground_clearance,
        "collector_ground_clearance": args.collector_ground_clearance,
        "terrain_heightmap": str(terrain_heightmap_path) if terrain_heightmap is not None else "",
        "target_point_offset": args.target_point_offset,
        "min_label_target_height": args.min_label_target_height,
        "max_label_world_error": args.max_label_world_error,
        "target_face_camera": args.target_face_camera,
        "target_face_camera_yaw_offset_deg": args.target_face_camera_yaw_offset_deg,
        "target_yaw_jitter_deg": args.target_yaw_jitter_deg,
        "pointcloud_origin": args.pointcloud_origin,
        "pointcloud_range": args.pointcloud_range,
        "pointcloud_resolution": args.pointcloud_resolution,
        "reuse_pointcloud": args.reuse_pointcloud,
        "notes": "YOPOv2-style temporal dataset: positive target sequences plus optional no-target negative sequences.",
    }

    try:
        if args.enable_domain_randomization:
            os.environ["FLIGHTMARE_DOMAIN_RANDOMIZATION_FILE"] = args.domain_randomization_file
            write_domain_randomization(
                args.domain_randomization_file, sample_domain_randomization(rng)
            )
        camera_cfg_path, camera_cfg_backup = write_runtime_camera_config(
            flightmare_path, args.width, args.height, args.horizontal_fov_deg
        )
        if not args.use_running_unity:
            unity_proc, unity_log = launch_unity(
                flightmare_path, args.unity_executable, args.unity_launch_wait
            )

        env = QuadrotorEnv_v1(yaml_dump(build_vec_config(flightmare_path, args)), False)
        env.setSeed(args.seed)
        if not env.connectUnity():
            raise RuntimeError("Flightmare Unity did not reach ready state.")

        width = int(env.getImgWidth())
        height = int(env.getImgHeight())
        vertical_fov_deg = compute_vertical_fov_deg(args.horizontal_fov_deg, width, height)
        metadata["actual_width"] = width
        metadata["actual_height"] = height
        metadata["vertical_fov_deg"] = vertical_fov_deg

        rgb_buffer = np.zeros((2, width * height * 3), dtype=np.uint8)
        depth_buffer = np.zeros((2, width * height), dtype=np.float32)
        state = np.zeros((2, 13), dtype=np.float32)
        env.setState(state)
        env.setVisualSize(0, np.zeros(3, dtype=np.float32))
        env.setVisualSize(1, np.zeros(3, dtype=np.float32))
        try:
            render_and_get_latest(env, rgb_buffer, depth_buffer, max(args.warmup_frames, 8))
        except RuntimeError:
            pass
        quat_wxyz = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        target_point_offset = np.array(args.target_point_offset, dtype=np.float32)
        collector_base = np.array(args.collector_base, dtype=np.float32)
        tile_centers = None
        if args.tile_collectors_from_heightmap:
            if terrain_heightmap is None:
                raise ValueError("--tile_collectors_from_heightmap requires --terrain_heightmap")
            tile_centers = heightmap_tile_centers(
                terrain_heightmap, args.num_scenes, args.heightmap_tile_margin
            )
            metadata["heightmap_tile_margin"] = args.heightmap_tile_margin
            metadata["heightmap_tile_centers_xy"] = [
                [float(center[0]), float(center[1])] for center in tile_centers
            ]

        seq_idx = 0
        attempts_for_current_sequence = 0
        while seq_idx < total_sequences:
            attempts_for_current_sequence += 1
            if attempts_for_current_sequence > args.max_sequence_attempts:
                raise RuntimeError(
                    f"Could not collect enough visible positives for seq_{seq_idx:03d} "
                    f"after {args.max_sequence_attempts} attempts. Consider relaxing "
                    "--min_visible_positive_frames or disabling heavy occlusion modes."
                )
            scene_dir_idx, seq_idx_in_scene = dataset_indices(
                seq_idx, total_sequences, args.num_scenes
            )
            seq_dir = (
                dataset_root
                / f"scene_{scene_dir_idx:03d}"
                / f"seq_{seq_idx_in_scene:06d}"
            )
            rgb_dir = seq_dir / "rgb"
            depth_dir = seq_dir / "depth"
            overlay_dir = seq_dir / "overlay"
            shutil.rmtree(seq_dir, ignore_errors=True)
            rgb_dir.mkdir(parents=True, exist_ok=True)
            depth_dir.mkdir(parents=True, exist_ok=True)
            if args.save_overlay:
                overlay_dir.mkdir(parents=True, exist_ok=True)

            sequence_mode = choose_sequence_mode(seq_idx, args, rng)
            sequence_is_hard_negative = sequence_mode == "hard_negative"
            sequence_has_target = sequence_mode not in ("negative", "hard_negative")
            sequence_render_target = sequence_has_target or sequence_is_hard_negative
            sequence_mode_index = sequence_mode_occurrence_index(
                seq_idx, sequence_mode, args
            )
            params = sequence_parameters(
                sequence_mode, args, rng, args.frames_per_sequence, sequence_mode_index
            )
            domain_randomization = (
                sample_domain_randomization(rng)
                if args.enable_domain_randomization
                else {}
            )
            if args.enable_domain_randomization:
                write_domain_randomization(args.domain_randomization_file, domain_randomization)

            collector_start = collector_base.copy()
            if tile_centers is not None:
                collector_start[0:2] = tile_centers[scene_dir_idx]
            collector_start[0:2] += rng.uniform(
                -args.collector_xy_jitter, args.collector_xy_jitter, size=2
            )
            if terrain_heightmap is not None:
                collector_ground_z = terrain_heightmap.sample(
                    collector_start[0], collector_start[1]
                )
                if not np.isfinite(collector_ground_z):
                    shutil.rmtree(seq_dir, ignore_errors=True)
                    print(f"retry seq_{seq_idx:03d}: invalid collector terrain height")
                    continue
                collector_start[2] = (
                    collector_ground_z
                    + args.collector_ground_clearance
                    + rng.uniform(-args.collector_z_jitter, args.collector_z_jitter)
                )
            else:
                collector_ground_z = np.nan
                collector_start[2] += rng.uniform(
                    -args.collector_z_jitter, args.collector_z_jitter
                )

            yaw_rad = np.deg2rad(rng.uniform(0.0, args.yaw_random_deg))
            roll_rad = np.deg2rad(
                np.clip(
                    rng.normal(0.0, args.roll_pitch_sigma_deg),
                    -args.roll_pitch_random_deg,
                    args.roll_pitch_random_deg,
                )
            )
            pitch_rad = np.deg2rad(
                np.clip(
                    rng.normal(0.0, args.roll_pitch_sigma_deg),
                    -args.roll_pitch_random_deg,
                    args.roll_pitch_random_deg,
                )
            )
            quat_wxyz = rpy_to_quat_wxyz(roll_rad, pitch_rad, yaw_rad)
            stationary_target_root_world = None
            if sequence_render_target and params["keep_target_stationary"]:
                initial_target_root_body = np.array(
                    [
                        params["forward"],
                        params["lateral_center"] + params["lateral_offsets"][0],
                        0.0,
                    ],
                    dtype=np.float32,
                )
                stationary_target_root_world = collector_start + rotate_body_to_world(
                    initial_target_root_body, yaw_rad
                )
                if terrain_heightmap is not None:
                    stationary_target_ground_z = terrain_heightmap.sample(
                        stationary_target_root_world[0],
                        stationary_target_root_world[1],
                    )
                    if not np.isfinite(stationary_target_ground_z):
                        shutil.rmtree(seq_dir, ignore_errors=True)
                        print(f"retry seq_{seq_idx:03d}: invalid stationary target terrain height")
                        continue
                    stationary_target_root_world[2] = (
                        stationary_target_ground_z + args.target_ground_clearance
                    )
                else:
                    stationary_target_root_world[2] = args.target_root_z

            image_files = []
            depth_files = []
            depth_png_files = []
            overlay_files = []
            target_pixels = []
            rendered_relative_positions_body = []
            target_world = []
            target_quaternions = []
            drone_positions = []
            drone_quaternions = []
            drone_rolls = []
            drone_pitches = []
            drone_yaws = []
            has_target_frames = []
            target_exists_world = []
            terrain_height_at_drone = []
            terrain_height_at_target = []
            valid_visible = []
            target_depths = []
            depth_at_target_pixels = []
            occluded_by_depth = []
            raycast_clear = []
            raycast_clear_points = []
            raycast_blocked_points = []
            raycast_projected_points = []
            raycast_visible_fractions = []
            raycast_sampled_pixels = []
            raycast_sampled_depths = []
            raycast_depth_safe_masks = []
            raycast_fully_clear = []
            selected_visible_target_point_indices = []
            label_depth_safe = []
            label_world_backprojected = []
            label_world_errors = []
            partially_occluded_by_depth = []
            target_pixel_widths = []
            target_pixel_heights = []
            image_diff_pixels = []
            image_diff_widths = []
            image_diff_heights = []
            image_diff_areas = []
            target_too_small = []
            water_rejected = []
            sequence_water_rejected = False
            sequence_fast_rejected = False

            for frame_idx in range(args.frames_per_sequence):
                collector_offset_body = params["motion"] * float(frame_idx)
                collector_pos = collector_start + rotate_body_to_world(
                    collector_offset_body, yaw_rad
                )
                collector_pos[2] += params["z_offsets"][frame_idx]
                if terrain_heightmap is not None:
                    drone_ground_z = terrain_heightmap.sample(
                        collector_pos[0], collector_pos[1]
                    )
                    if not np.isfinite(drone_ground_z):
                        sequence_fast_rejected = True
                        break
                    collector_pos[2] = (
                        drone_ground_z
                        + args.collector_ground_clearance
                        + params["z_offsets"][frame_idx]
                    )
                else:
                    drone_ground_z = np.nan

                target_exists = sequence_render_target
                if target_exists and stationary_target_root_world is not None:
                    target_pos = stationary_target_root_world.copy()
                    target_ground_z = (
                        terrain_heightmap.sample(target_pos[0], target_pos[1])
                        if terrain_heightmap is not None
                        else np.nan
                    )
                    if terrain_heightmap is not None and not np.isfinite(target_ground_z):
                        sequence_fast_rejected = True
                        break
                    target_point_world = target_pos + target_point_offset
                    target_root_body = rotate_world_to_body_quat(
                        target_pos - collector_pos, quat_wxyz
                    )
                    target_point_body = rotate_world_to_body_quat(
                        target_point_world - collector_pos, quat_wxyz
                    )
                else:
                    target_horizontal_body = np.array(
                        [
                            params["forward"]
                            + params["forward_drift"]
                            * frame_idx
                            / max(args.frames_per_sequence - 1, 1),
                            params["lateral_center"] + params["lateral_offsets"][frame_idx],
                            0.0,
                        ],
                        dtype=np.float32,
                    )
                    target_horizontal_world = collector_pos + rotate_body_to_world(
                        target_horizontal_body, yaw_rad
                    )
                    if terrain_heightmap is not None:
                        target_ground_z = terrain_heightmap.sample(
                            target_horizontal_world[0], target_horizontal_world[1]
                        )
                        if not np.isfinite(target_ground_z):
                            sequence_fast_rejected = True
                            break
                        target_root_z = target_ground_z + args.target_ground_clearance
                    else:
                        target_ground_z = np.nan
                        target_root_z = args.target_root_z
                    target_pos = np.array(
                        [
                            target_horizontal_world[0],
                            target_horizontal_world[1],
                            target_root_z,
                        ],
                        dtype=np.float32,
                    )
                    target_point_world = target_pos + target_point_offset
                    target_root_body = rotate_world_to_body_quat(
                        target_pos - collector_pos, quat_wxyz
                    )
                    target_point_body = rotate_world_to_body_quat(
                        target_point_world - collector_pos, quat_wxyz
                    )

                if target_exists:
                    rel_body = target_point_body
                    pixel = project_body_point(
                        rel_body,
                        width,
                        height,
                        args.horizontal_fov_deg,
                        vertical_fov_deg,
                    )
                    if pixel is None:
                        pixel = np.array([-1.0, -1.0], dtype=np.float32)
                        frame_has_target = False
                    else:
                        frame_has_target = not sequence_is_hard_negative
                    target_visual_size = args.target_visual_size
                else:
                    rel_body = np.array([-8.0, 0.0, 0.0], dtype=np.float32)
                    pixel = np.array([-1.0, -1.0], dtype=np.float32)
                    target_root_body = rel_body
                    target_point_body = rel_body
                    target_pos = collector_pos + rotate_body_to_world_quat(
                        target_root_body, quat_wxyz
                    )
                    target_point_world = target_pos.copy()
                    target_ground_z = np.nan
                    target_visual_size = 0.0
                    frame_has_target = False

                if target_exists:
                    if args.target_face_camera:
                        target_yaw_rad = np.arctan2(
                            collector_pos[1] - target_pos[1],
                            collector_pos[0] - target_pos[0],
                        )
                        target_yaw_rad += np.deg2rad(args.target_face_camera_yaw_offset_deg)
                        if args.target_yaw_jitter_deg > 0.0:
                            target_yaw_rad += np.deg2rad(
                                rng.uniform(
                                    -args.target_yaw_jitter_deg,
                                    args.target_yaw_jitter_deg,
                                )
                            )
                    else:
                        target_yaw_rad = rng.uniform(-np.pi, np.pi)
                    target_quat_wxyz = yaw_to_quat_wxyz(target_yaw_rad)
                else:
                    target_quat_wxyz = quat_wxyz.copy()

                frame_water_rejected = False
                if args.avoid_water and target_exists:
                    frame_water_rejected = (
                        point_near_water(
                            collector_pos[0:2],
                            NATURE_MANUFACTURE_WATER_CENTERS_XY,
                            args.water_exclusion_radius,
                        )
                        or point_near_water(
                            target_pos[0:2],
                            NATURE_MANUFACTURE_WATER_CENTERS_XY,
                            args.water_exclusion_radius,
                        )
                        or segment_near_water(
                            collector_pos[0:2],
                            target_pos[0:2],
                            NATURE_MANUFACTURE_WATER_CENTERS_XY,
                            args.water_exclusion_radius,
                            args.water_line_samples,
                        )
                    )
                    sequence_water_rejected = sequence_water_rejected or frame_water_rejected

                if args.fast_yopo_mode and target_exists:
                    if frame_water_rejected:
                        sequence_fast_rejected = True
                        break
                    precheck_body_points = target_raycast_points_body(
                        target_pos, collector_pos, quat_wxyz
                    )
                    precheck_pixels = projected_body_point_pixels(
                        precheck_body_points,
                        width,
                        height,
                        args.horizontal_fov_deg,
                        vertical_fov_deg,
                    )
                    precheck_projected = int(np.count_nonzero(precheck_pixels[:, 0] >= 0.0))
                    precheck_width, precheck_height = pixel_extent(precheck_pixels)
                    if (
                        precheck_projected < args.raycast_min_clear_points
                        or precheck_height < args.min_target_pixel_height
                        or precheck_width < args.min_target_pixel_width
                    ):
                        sequence_fast_rejected = True
                        break

                state[:, :] = 0.0
                state[0, 0:3] = collector_pos
                state[0, 9:13] = quat_wxyz
                state[1, 0:3] = target_pos
                state[1, 9:13] = target_quat_wxyz

                env.setState(state)
                env.setVisualSize(0, np.array([args.collector_visual_size] * 3, dtype=np.float32))
                env.setVisualSize(
                    1,
                    np.array([target_visual_size] * 3, dtype=np.float32),
                )
                rgb_latest, depth_latest = render_and_get_latest(
                    env, rgb_buffer, depth_buffer, args.warmup_frames
                )

                rgb = rgb_latest[0].reshape(height, width, 3).copy()
                depth = depth_latest[0].reshape(height, width).copy()
                if rgb.max() == 0:
                    raise RuntimeError("Rendered RGB frame is fully black.")
                if not np.isfinite(depth).any() or float(np.nanmax(depth)) <= 0.0:
                    raise RuntimeError("Depth frame is empty or invalid.")
                background_rgb = None
                background_depth = None
                if (
                    args.label_from_image_diff
                    and target_exists
                    and not sequence_is_hard_negative
                ):
                    env.setVisualSize(1, np.zeros(3, dtype=np.float32))
                    background_rgb_latest, background_depth_latest = render_and_get_latest(
                        env, rgb_buffer, depth_buffer, args.warmup_frames
                    )
                    background_rgb = background_rgb_latest[0].reshape(height, width, 3).copy()
                    background_depth = background_depth_latest[0].reshape(height, width).copy()

                target_depth = (
                    float(rel_body[0])
                    if target_exists and float(rel_body[0]) > 0.0
                    else np.nan
                )
                depth_at_target = sample_depth_at_pixel(depth, pixel)
                is_occluded = False
                frame_label_depth_safe = False
                if frame_has_target and np.isfinite(depth_at_target):
                    is_occluded = depth_at_target + args.raycast_depth_margin < target_depth
                raycast_result = {
                    "clear": False,
                    "clear_count": 0,
                    "blocked_count": 0,
                    "projected_count": 0,
                    "visible_fraction": 0.0,
                    "sampled_pixels": np.full(
                        (target_raycast_point_count(), 2), -1.0, dtype=np.float32
                    ),
                    "sampled_depths": np.full(
                        (target_raycast_point_count(),), np.nan, dtype=np.float32
                    ),
                    "clear_mask": np.zeros(
                        (target_raycast_point_count(),), dtype=np.bool_
                    ),
                    "depth_safe_mask": np.zeros(
                        (target_raycast_point_count(),), dtype=np.bool_
                    ),
                }
                target_body_points_for_raycast = np.full(
                    (target_raycast_point_count(), 3), np.nan, dtype=np.float32
                )
                target_world_points_for_raycast = np.full(
                    (target_raycast_point_count(), 3), np.nan, dtype=np.float32
                )
                selected_visible_target_point_index = -1
                visible_region = None
                if args.enable_target_raycast and target_exists:
                    target_body_points_for_raycast = target_raycast_points_body(
                        target_pos, collector_pos, quat_wxyz
                    )
                    target_world_points_for_raycast = target_raycast_points_world(target_pos)
                    raycast_result = depth_raycast_visibility(
                        depth,
                        target_body_points_for_raycast,
                        width,
                        height,
                        args.horizontal_fov_deg,
                        vertical_fov_deg,
                        args.raycast_depth_margin,
                        args.raycast_background_margin,
                        args.raycast_pixel_radius,
                    )
                    raycast_has_enough_clear_points = (
                        raycast_result["clear_count"] >= args.raycast_min_clear_points
                        and raycast_result["visible_fraction"]
                        >= args.min_visible_target_fraction
                    )
                    selected_visible_target_point_index = choose_visible_target_point(
                        raycast_result
                    )
                    visible_region = visible_target_region(
                        raycast_result,
                        target_pos,
                        target_body_points_for_raycast,
                        target_world_points_for_raycast,
                        target_point_offset[2],
                        args.min_label_target_height,
                    )
                    if (
                        args.label_visible_target_region
                        and frame_has_target
                        and visible_region is not None
                    ):
                        selected_visible_target_point_index = visible_region["selected_index"]
                        pixel = visible_region["pixel"]
                        rel_body = visible_region["rel_body"]
                        target_point_body = rel_body
                        target_point_world = visible_region["target_world"]
                        target_depth = float(rel_body[0]) if float(rel_body[0]) > 0.0 else np.nan
                        depth_at_target = sample_depth_at_pixel(
                            depth, pixel, radius=args.raycast_pixel_radius
                        )
                        frame_label_depth_safe = bool(visible_region["label_depth_safe"])
                    if frame_has_target and not raycast_has_enough_clear_points:
                        is_occluded = True
                    elif frame_has_target:
                        is_occluded = False
                    if (
                        args.require_label_depth_safe
                        and frame_has_target
                        and (
                            visible_region is None
                            or not bool(visible_region["label_depth_safe"])
                        )
                    ):
                        is_occluded = True
                    frame_partially_occluded = (
                        raycast_result["clear_count"] > 0
                        and raycast_result["blocked_count"] > 0
                    )
                else:
                    frame_partially_occluded = False
                target_pixel_width, target_pixel_height = pixel_extent(
                    raycast_result["sampled_pixels"]
                )
                frame_target_too_small = (
                    frame_has_target
                    and (
                        target_pixel_height < args.min_target_pixel_height
                        or target_pixel_width < args.min_target_pixel_width
                    )
                )
                if frame_has_target and (frame_water_rejected or frame_target_too_small):
                    is_occluded = True
                if sequence_is_hard_negative:
                    frame_has_target = False
                    pixel = np.array([-1.0, -1.0], dtype=np.float32)
                    is_occluded = True
                    frame_label_depth_safe = False
                if (
                    args.label_from_image_diff
                    and target_exists
                    and not sequence_is_hard_negative
                    and background_rgb is not None
                    and background_depth is not None
                ):
                    diff_region = image_diff_target_region(
                        rgb,
                        background_rgb,
                        depth,
                        background_depth,
                        pixel,
                        args.image_diff_threshold,
                        args.image_diff_min_area,
                        args.image_diff_min_aspect,
                        args.image_diff_label_y_fraction,
                        args.image_diff_label_center_band,
                    )
                    if diff_region is None:
                        is_occluded = True
                        frame_has_target = False
                        pixel = np.array([-1.0, -1.0], dtype=np.float32)
                    else:
                        diff_width = diff_region["width"]
                        diff_height = diff_region["height"]
                        frame_target_too_small = (
                            diff_height < args.min_target_pixel_height
                            or diff_width < args.min_target_pixel_width
                        )
                        if frame_target_too_small:
                            is_occluded = True
                        can_use_diff_label = not (
                            frame_water_rejected or frame_target_too_small
                        )
                        if can_use_diff_label:
                            pixel = diff_region["pixel"].astype(np.float32)
                            depth_at_target = sample_depth_at_pixel(
                                depth, pixel, radius=args.raycast_pixel_radius
                            )
                            label_world_candidate = backproject_pixel_to_world(
                                pixel,
                                depth_at_target,
                                collector_pos,
                                quat_wxyz,
                                width,
                                height,
                                args.horizontal_fov_deg,
                                vertical_fov_deg,
                            )
                            if label_world_candidate is None:
                                is_occluded = True
                            else:
                                label_local = label_world_candidate - target_pos.astype(np.float32)
                                label_xy_radius = float(np.linalg.norm(label_local[:2]))
                                label_height = float(label_local[2])
                                if (
                                    label_xy_radius > args.max_label_model_radius
                                    or label_height < args.min_label_target_height
                                    or label_height > args.max_label_model_height
                                ):
                                    is_occluded = True
                                else:
                                    target_point_world = label_world_candidate.astype(np.float32)
                                    target_point_body = rotate_world_to_body_quat(
                                        target_point_world - collector_pos, quat_wxyz
                                    )
                                    rel_body = target_point_body.astype(np.float32)
                                    target_depth = (
                                        float(rel_body[0]) if float(rel_body[0]) > 0.0 else np.nan
                                    )
                                    frame_label_depth_safe = True
                                    is_occluded = False
                else:
                    diff_region = None
                if sequence_is_hard_negative:
                    frame_has_target = False
                    pixel = np.array([-1.0, -1.0], dtype=np.float32)
                    frame_label_depth_safe = False
                if args.require_positive_visible and is_occluded:
                    frame_has_target = False
                    pixel = np.array([-1.0, -1.0], dtype=np.float32)
                frame_visible = frame_has_target and not is_occluded
                label_world = np.full(3, np.nan, dtype=np.float32)
                label_world_error = np.nan
                if frame_visible:
                    label_world_candidate = backproject_pixel_to_world(
                        pixel,
                        depth_at_target,
                        collector_pos,
                        quat_wxyz,
                        width,
                        height,
                        args.horizontal_fov_deg,
                        vertical_fov_deg,
                    )
                    if label_world_candidate is None:
                        label_world_error = np.inf
                    else:
                        label_world = label_world_candidate.astype(np.float32)
                        label_world_error = float(
                            np.linalg.norm(label_world - target_point_world.astype(np.float32))
                        )
                    if (
                        not np.isfinite(label_world_error)
                        or label_world_error > args.max_label_world_error
                    ):
                        is_occluded = True
                        frame_has_target = False
                        frame_visible = False
                        pixel = np.array([-1.0, -1.0], dtype=np.float32)
                        frame_label_depth_safe = False
                    else:
                        frame_label_depth_safe = True

                image_rel = f"rgb/img_{frame_idx:03d}.png"
                depth_rel = f"depth/depth_{frame_idx:03d}.npy"
                depth_png_rel = f"depth/depth_{frame_idx:03d}.png"
                overlay_rel = (
                    f"overlay/img_{frame_idx:03d}_overlay.png"
                    if args.save_overlay
                    else ""
                )

                cv2.imwrite(str(seq_dir / image_rel), rgb)
                if args.save_depth_png:
                    save_depth(seq_dir / depth_rel, seq_dir / depth_png_rel, depth)
                else:
                    (seq_dir / depth_rel).parent.mkdir(parents=True, exist_ok=True)
                    np.save(seq_dir / depth_rel, depth.astype(np.float32))
                if args.save_overlay:
                    cv2.imwrite(str(seq_dir / overlay_rel), draw_marker(rgb, pixel))

                image_files.append(image_rel)
                depth_files.append(depth_rel)
                depth_png_files.append(depth_png_rel if args.save_depth_png else "")
                overlay_files.append(overlay_rel)
                target_pixels.append(pixel)
                rendered_relative_positions_body.append(rel_body.astype(np.float32))
                target_world.append(target_point_world.astype(np.float32))
                target_quaternions.append(target_quat_wxyz.astype(np.float32))
                drone_positions.append(collector_pos.astype(np.float32))
                drone_quaternions.append(quat_wxyz.astype(np.float32))
                drone_rolls.append(roll_rad)
                drone_pitches.append(pitch_rad)
                drone_yaws.append(yaw_rad)
                has_target_frames.append(frame_has_target)
                target_exists_world.append(target_exists)
                terrain_height_at_drone.append(drone_ground_z)
                terrain_height_at_target.append(target_ground_z)
                valid_visible.append(frame_visible)
                target_depths.append(target_depth)
                depth_at_target_pixels.append(depth_at_target)
                occluded_by_depth.append(is_occluded)
                raycast_clear.append(
                    bool(
                        raycast_result["clear_count"] >= args.raycast_min_clear_points
                        and raycast_result["visible_fraction"]
                        >= args.min_visible_target_fraction
                    )
                )
                raycast_clear_points.append(raycast_result["clear_count"])
                raycast_blocked_points.append(raycast_result["blocked_count"])
                raycast_projected_points.append(raycast_result["projected_count"])
                raycast_visible_fractions.append(raycast_result["visible_fraction"])
                raycast_sampled_pixels.append(raycast_result["sampled_pixels"])
                raycast_sampled_depths.append(raycast_result["sampled_depths"])
                raycast_depth_safe_masks.append(raycast_result["depth_safe_mask"])
                raycast_fully_clear.append(raycast_result["clear"])
                selected_visible_target_point_indices.append(
                    selected_visible_target_point_index
                )
                label_depth_safe.append(bool(frame_visible) and bool(frame_label_depth_safe))
                label_world_backprojected.append(label_world)
                label_world_errors.append(label_world_error)
                partially_occluded_by_depth.append(frame_partially_occluded)
                target_pixel_widths.append(target_pixel_width)
                target_pixel_heights.append(target_pixel_height)
                if diff_region is not None:
                    image_diff_pixels.append(diff_region["pixel"].astype(np.float32))
                    image_diff_widths.append(float(diff_region["width"]))
                    image_diff_heights.append(float(diff_region["height"]))
                    image_diff_areas.append(int(diff_region["area"]))
                else:
                    image_diff_pixels.append(np.array([-1.0, -1.0], dtype=np.float32))
                    image_diff_widths.append(0.0)
                    image_diff_heights.append(0.0)
                    image_diff_areas.append(0)
                target_too_small.append(frame_target_too_small)
                water_rejected.append(frame_water_rejected)

            if sequence_fast_rejected or len(image_files) != args.frames_per_sequence:
                shutil.rmtree(seq_dir, ignore_errors=True)
                print(f"retry seq_{seq_idx:03d}: fast geometry precheck rejected sequence")
                continue

            visible_positive_count = int(np.count_nonzero(has_target_frames))
            if args.avoid_water and sequence_has_target and sequence_water_rejected:
                shutil.rmtree(seq_dir, ignore_errors=True)
                print(f"retry seq_{seq_idx:03d}: target/drone path intersects water exclusion zone")
                continue
            if (
                args.require_all_positive_frames_visible
                and sequence_has_target
                and visible_positive_count != args.frames_per_sequence
            ):
                shutil.rmtree(seq_dir, ignore_errors=True)
                print(
                    f"retry seq_{seq_idx:03d}: all positive frames must be annotated, "
                    f"got {visible_positive_count}/{args.frames_per_sequence}"
                )
                continue
            if (
                args.require_positive_visible
                and sequence_has_target
                and visible_positive_count < args.min_visible_positive_frames
            ):
                shutil.rmtree(seq_dir, ignore_errors=True)
                print(
                    f"retry seq_{seq_idx:03d}: visible positives "
                    f"{visible_positive_count} < {args.min_visible_positive_frames}"
                )
                continue

            frame_dt = 0.1
            positions_np = np.asarray(drone_positions, dtype=np.float32)
            quaternions_np = np.asarray(drone_quaternions, dtype=np.float32)
            target_visible_np = np.asarray(valid_visible, dtype=np.bool_)
            relative_body_np = np.asarray(rendered_relative_positions_body, dtype=np.float32)
            target_camera_np = np.stack(
                [
                    relative_body_np[:, 0],
                    -relative_body_np[:, 1],
                    -relative_body_np[:, 2],
                ],
                axis=1,
            ).astype(np.float32)
            target_camera_np[~target_visible_np] = 0.0
            state_body_np = yopo_state_body_from_positions(
                positions_np, quaternions_np, frame_dt
            )
            fx, fy, cx, cy = camera_intrinsics_from_fov(
                width, height, args.horizontal_fov_deg, vertical_fov_deg
            )

            np.savez(
                seq_dir / "label.npz",
                image_files=np.asarray(image_files),
                depth_files=np.asarray(depth_files),
                depth_npy_files=np.asarray(depth_files),
                depth_png_files=np.asarray(depth_png_files),
                overlay_files=np.asarray(overlay_files),
                target_pixels=np.asarray(target_pixels, dtype=np.float32),
                rendered_relative_positions_body=relative_body_np,
                target_world=np.asarray(target_world, dtype=np.float32),
                target_quaternions=np.asarray(target_quaternions, dtype=np.float32),
                drone_positions=positions_np,
                drone_quaternions=quaternions_np,
                timestamps=np.arange(len(image_files), dtype=np.float32) * frame_dt,
                dt=np.asarray(frame_dt, dtype=np.float32),
                scene_id=np.asarray(scene_dir_idx, dtype=np.int32),
                positions=positions_np,
                quaternions=quaternions_np,
                state_body=state_body_np,
                target_visible=target_visible_np,
                target_camera=target_camera_np,
                image_width=np.asarray(width, dtype=np.int32),
                image_height=np.asarray(height, dtype=np.int32),
                fx=fx,
                fy=fy,
                cx=cx,
                cy=cy,
                state_frame=np.asarray(
                    "state_body=x_forward_y_left_z_up; state_camera=x_forward_y_right_z_down"
                ),
                drone_rolls=np.asarray(drone_rolls, dtype=np.float32),
                drone_pitches=np.asarray(drone_pitches, dtype=np.float32),
                drone_yaws=np.asarray(drone_yaws, dtype=np.float32),
                has_target=np.asarray(has_target_frames, dtype=np.bool_),
                target_exists_world=np.asarray(target_exists_world, dtype=np.bool_),
                terrain_height_at_drone=np.asarray(terrain_height_at_drone, dtype=np.float32),
                terrain_height_at_target=np.asarray(terrain_height_at_target, dtype=np.float32),
                valid_visible=np.asarray(valid_visible, dtype=np.bool_),
                target_depths=np.asarray(target_depths, dtype=np.float32),
                depth_at_target_pixels=np.asarray(depth_at_target_pixels, dtype=np.float32),
                occluded_by_depth=np.asarray(occluded_by_depth, dtype=np.bool_),
                raycast_clear=np.asarray(raycast_clear, dtype=np.bool_),
                raycast_clear_points=np.asarray(raycast_clear_points, dtype=np.int32),
                raycast_blocked_points=np.asarray(raycast_blocked_points, dtype=np.int32),
                raycast_projected_points=np.asarray(raycast_projected_points, dtype=np.int32),
                raycast_visible_fractions=np.asarray(
                    raycast_visible_fractions, dtype=np.float32
                ),
                raycast_sampled_pixels=np.asarray(raycast_sampled_pixels, dtype=np.float32),
                raycast_sampled_depths=np.asarray(raycast_sampled_depths, dtype=np.float32),
                raycast_depth_safe_masks=np.asarray(
                    raycast_depth_safe_masks, dtype=np.bool_
                ),
                raycast_fully_clear=np.asarray(raycast_fully_clear, dtype=np.bool_),
                selected_visible_target_point_indices=np.asarray(
                    selected_visible_target_point_indices, dtype=np.int32
                ),
                label_depth_safe=np.asarray(label_depth_safe, dtype=np.bool_),
                label_world_backprojected=np.asarray(
                    label_world_backprojected, dtype=np.float32
                ),
                label_world_errors=np.asarray(label_world_errors, dtype=np.float32),
                partially_occluded_by_depth=np.asarray(
                    partially_occluded_by_depth, dtype=np.bool_
                ),
                target_pixel_widths=np.asarray(target_pixel_widths, dtype=np.float32),
                target_pixel_heights=np.asarray(target_pixel_heights, dtype=np.float32),
                image_diff_pixels=np.asarray(image_diff_pixels, dtype=np.float32),
                image_diff_widths=np.asarray(image_diff_widths, dtype=np.float32),
                image_diff_heights=np.asarray(image_diff_heights, dtype=np.float32),
                image_diff_areas=np.asarray(image_diff_areas, dtype=np.int32),
                target_too_small=np.asarray(target_too_small, dtype=np.bool_),
                water_rejected=np.asarray(water_rejected, dtype=np.bool_),
                sequence_has_target=np.asarray(sequence_has_target, dtype=np.bool_),
                sequence_mode=np.asarray(sequence_mode),
                sequence_is_hard_negative=np.asarray(sequence_is_hard_negative, dtype=np.bool_),
                sequence_grid_cell=np.asarray(params["grid_cell"], dtype=np.int32),
                domain_randomization_json=np.asarray(json.dumps(domain_randomization, sort_keys=True)),
                collector_speed_per_frame=np.asarray(
                    params["collector_speed_per_frame"], dtype=np.float32
                ),
                collector_motion_per_frame_actual=np.asarray(params["motion"], dtype=np.float32),
                target_prefab_id=np.asarray(args.target_prefab_id),
                target_root_z=np.asarray(args.target_root_z, dtype=np.float32),
                target_point_offset=target_point_offset,
                min_label_target_height=np.asarray(args.min_label_target_height, dtype=np.float32),
                width=np.asarray(width, dtype=np.int32),
                height=np.asarray(height, dtype=np.int32),
                horizontal_fov_deg=np.asarray(args.horizontal_fov_deg, dtype=np.float32),
                vertical_fov_deg=np.asarray(vertical_fov_deg, dtype=np.float32),
            )
            print(f"saved seq_{seq_idx:03d}: {args.frames_per_sequence} frames")
            seq_idx += 1
            attempts_for_current_sequence = 0

        if args.reuse_pointcloud:
            reused_pointcloud = resolve_under_flightmare(
                flightmare_path, args.reuse_pointcloud
            )
            if not reused_pointcloud.exists():
                raise FileNotFoundError(reused_pointcloud)
            pointcloud_file = dataset_root / "pointcloud-0.ply"
            shutil.copy2(reused_pointcloud, pointcloud_file)
            vertex_count = read_ply_vertex_count(pointcloud_file)
            if vertex_count <= 0:
                raise RuntimeError(
                    f"Reused pointcloud has 0 vertices: {reused_pointcloud}"
                )
            metadata["pointcloud"] = "pointcloud-0.ply"
            metadata["pointcloud_reused_from"] = str(reused_pointcloud)
            metadata["pointcloud_vertex_count"] = vertex_count
        elif args.save_pointcloud:
            if args.pointcloud_origin is None:
                if terrain_heightmap is not None:
                    pointcloud_ground_z = terrain_heightmap.sample(
                        args.collector_base[0], args.collector_base[1]
                    )
                    pointcloud_origin_z = (
                        pointcloud_ground_z + 0.5 * float(args.pointcloud_range[2])
                    )
                else:
                    pointcloud_origin_z = max(float(args.collector_base[2]), 5.0)
                pointcloud_origin = [
                    float(args.collector_base[0]),
                    float(args.collector_base[1]),
                    float(pointcloud_origin_z),
                ]
            else:
                pointcloud_origin = [float(v) for v in args.pointcloud_origin]
            pointcloud_path = str(dataset_root) + "/"
            pointcloud_file = dataset_root / "pointcloud-0.ply"
            if pointcloud_file.exists():
                pointcloud_file.unlink()
            ok = env.savePointCloud(
                pointcloud_path,
                "pointcloud-0",
                [float(v) for v in args.pointcloud_range],
                pointcloud_origin,
                float(args.pointcloud_resolution),
                float(args.pointcloud_timeout),
            )
            if not ok:
                raise RuntimeError("Pointcloud export timed out or failed.")
            vertex_count = read_ply_vertex_count(pointcloud_file)
            if vertex_count <= 0:
                raise RuntimeError(
                    "Pointcloud export produced 0 vertices. Adjust --pointcloud_origin, "
                    "--pointcloud_range, or verify scene Colliders."
                )
            metadata["pointcloud"] = "pointcloud-0.ply"
            metadata["pointcloud_origin"] = pointcloud_origin
            metadata["pointcloud_vertex_count"] = vertex_count

        (dataset_root / "metadata.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"dataset_root={dataset_root}")
        if unity_log is not None:
            print(f"unity_log={unity_log}")

    finally:
        if env is not None:
            env.disconnectUnity()
        restore_runtime_camera_config(camera_cfg_path, camera_cfg_backup)
        stop_unity(unity_proc)


if __name__ == "__main__":
    main()
