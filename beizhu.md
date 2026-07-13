source /home/zml/anaconda3/etc/profile.d/conda.sh
  conda activate ENVNAME
  export FLIGHTMARE_PATH=/mnt/nvme0n1p5/Flightmare_ws/src/flightmare
  export MPLCONFIGDIR=/tmp/mplconfig
  export MPLBACKEND=Agg
  python run_drone_control.py --train 0 --render 1

编译
env PATH=/usr/bin:/bin:/usr/sbin:/sbin:$PATH \
  PYTHONPATH=/usr/lib/python3/dist-packages \
  catkin build --workspace /tmp/flightmare_catkin_ws flightros --no-status \
    --cmake-args -DPYTHON_EXECUTABLE=/usr/bin/python3 -DBUILD_SAMPLES=ON



    场景不要只有一种样子

你的 DreamForestTree 是单个 300m × 300m 左右的森林场景，初训可以，但容易过拟合。采集时最好随机：

无人机起点、高度、朝向；
目标人物位置；
飞行速度和轨迹；
光照、天空盒、雾效；
树木密度、障碍物位置。
必须确认碰撞体 / 深度图是对的

YOPOv2 如果训练避障或 safety cost，需要场景几何可靠。要检查：

树有没有 Collider；
地形有没有 Collider；
深度图里树干、地面、人都能正常出现；
pointcloud-0.ply 能保存出来；
点云和 Unity 视觉场景一致。
如果树只是贴图或纯视觉模型，没有碰撞/深度几何，训练避障会被误导。

人物模型要真实参与标签生成

如果你做的是“无人机跟踪人物 / 目标导航”，人物不能只是视觉装饰。需要采集这些真实标签：

RGB 图；
depth 图；
人物在图像里的像素位置 target_pixels；
人物相对无人机的位置，比如 rendered_relative_positions_body；
可选的 target_world，如果你的训练代码用世界系监督。
这些不能随便随机写，必须和 Unity 里实际渲染出来的人物位置一致。

单场景训练/验证划分要小心

如果你只有这一个森林场景，YOPOv2 默认按 scene 划分训练/验证时，可能会出现验证集不合理。之前类似情况里，单场景数据更适合：

temporal_split_by_scene = False
然后按序列或时间划分 train/val。

世界系监督可以用，但要保证坐标链一致

仿真里 Unity 世界坐标通常是干净的，所以 train_world_frame_loss 可以考虑保留。但前提是：

无人机位姿；
相机外参；
人物世界坐标；
body/camera/world 坐标转换；
全部一致。
如果后面你混入真实 bag 数据，世界系漂移明显时，就应该关掉 train_world_frame_loss，保留相对几何监督。

采集轨迹要覆盖 YOPOv2 真正会遇到的情况

不要只采“平稳正对人物”的画面。要有：

人物在画面中心、边缘、短暂丢失；
树木遮挡人物；
近距离、远距离；
高低起伏；
转弯、侧飞、后退；
无目标负样本。


FLIGHTMARE_PATH=/mnt/nvme0n1p5/Flightmare_ws/src/flightmare \
/home/zml/anaconda3/envs/ENVNAME/bin/python \
src/flightmare/flightrl/examples/collect_yopov2_dreamforest_smoke.py \
--output flightrl/examples/generated/yopov2_naturemanufacture_test \
--num_scenes 10 \
--num_sequences 10 \
--frames_per_sequence 10 \
--scene_id 2



