#!/usr/bin/env python3

import argparse
import sys
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Train YOPO2.0_newest on the Flightmare NatureManufacture temporal dataset."
    )
    parser.add_argument(
        "--yopo-root",
        default="/mnt/nvme0n1p5/YOPO2.0_newest/YOPO/YOPO",
        help="Path to the YOPO python package root that contains train_yopo.py.",
    )
    parser.add_argument(
        "--dataset",
        default="/mnt/nvme0n1p5/Flightmare_ws/src/flightmare/flightrl/examples/generated/yopov2_naturemanufacture_100k_fast_pcd_160x90",
        help="Temporal dataset root containing scene_*/seq_*/label.npz.",
    )
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=1.5e-4)
    parser.add_argument("--save-interval", type=int, default=5)
    parser.add_argument("--image-width", type=int, default=160)
    parser.add_argument("--image-height", type=int, default=90)
    parser.add_argument("--image-channels", type=int, default=4)
    return parser.parse_args()


def main():
    args = parse_args()
    yopo_root = Path(args.yopo_root).resolve()
    if not yopo_root.is_dir():
        raise FileNotFoundError(yopo_root)
    dataset = Path(args.dataset).resolve()
    if not dataset.is_dir():
        raise FileNotFoundError(dataset)

    sys.path.insert(0, str(yopo_root))
    from config.config import cfg
    from policy.yopo_trainer import YopoTrainer

    cfg["dataset_path"] = str(dataset)
    cfg["image_width"] = int(args.image_width)
    cfg["image_height"] = int(args.image_height)
    cfg["image_channels"] = int(args.image_channels)
    cfg["task"] = "tracking"
    cfg["output_dim"] = 14

    trainer = YopoTrainer(
        learning_rate=args.learning_rate,
        batch_size=args.batch_size,
        loss_weight=[1.0, 1.0],
        tensorboard_path=str(yopo_root / "saved"),
        checkpoint_path="",
        save_on_exit=True,
    )
    trainer.train(epoch=args.epochs, save_interval=args.save_interval)
    print("Run YOPO Flightmare NatureManufacture training finish.")


if __name__ == "__main__":
    main()
