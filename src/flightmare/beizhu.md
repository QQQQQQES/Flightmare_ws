它不是靠 ROS/C++ 直接渲染场景，真正渲染在 Unity 端。

  流程是：

  1. C++/Python 端启动 UnityBridge
  2. 通过 ZMQ 给 Unity 发 JSON
  3. JSON 里包含：
      - scene_id：加载哪个 Unity 场景，比如 warehouse、garage、natureforest
      - vehicles：无人机位置、姿态、相机参数
      - objects：静态物体的 prefabID、位置、姿态、缩放

  4. Unity 根据这些信息实例化已有 prefab，然后渲染 RGB / depth / segmentation / optical flow，再把图像传回仿真端

  关键代码在：

  - /mnt/nvme0n1p5/flightmare/flightlib/src/bridges/unity_bridge.cpp:37：连接 Unity 并发送初始设置
  - /mnt/nvme0n1p5/flightmare/flightlib/src/bridges/unity_bridge.cpp:107：每帧发送无人机和物体位姿
  - /mnt/nvme0n1p5/flightmare/flightlib/include/flightlib/bridges/unity_message_types.hpp:86：Object_t 里有 prefab_ID
  - /mnt/nvme0n1p5/flightmare/flightlib/include/flightlib/objects/static_object.hpp:8：C++ 侧只保存 prefab_id、位置、姿态、大小

  所以，“导入一个模型”是可以的，但不是把 .fbx/.obj 随便丢到这个 C++ 工程里就行。要导入到 Unity 项目里：

  Unity 项目:
  Assets/Resources/<你的prefab_id>

  然后 C++ 端这样引用它：

  auto human = std::make_shared<flightlib::StaticObject>(
      "human_0",
      "human_model_prefab_id"
  );
  human->setPosition(Eigen::Vector3f(0, 5, 0));
  human->setSize(Eigen::Vector3f(1, 1, 1));
  unity_bridge_ptr->addStaticObject(human);

  但当前这个 checkout 有个问题：/mnt/nvme0n1p5/flightmare/flightrender 里面没有完整 Unity 工程资源，基本是空壳。所以现在这个目录里不能直接完成“导入人物模型并重新打包 Unity
  standalone”。你需要有对应的 Unity 项目源码，或者用另一个已经带 Unity 资源的人物目标工程。

  如果只是“场景里站一个静态人”，导入 prefab + StaticObject 就够了。
  如果要“人会走路、有动画、按键控制、作为目标移动”，还需要 Unity prefab 带 Animator，或者在桥接消息里继续扩展动画状态。


  cd /mnt/nvme0n1p5/flightmare/flightrl/examples
  FLIGHTMARE_PATH=/mnt/nvme0n1p5/flightmare python3 run_drone_control.py --train 0 --render 1

  可以
  export FLIGHTMARE_PATH=/mnt/nvme0n1p5/flightmare


   export FLIGHTMARE_PATH=/mnt/nvme0n1p5/Flightmare_forest/YOPO-main
  export PYTHONPYCACHEPREFIX=/tmp
  /usr/bin/python3 /mnt/nvme0n1p5/Flightmare_forest/YOPO-main/run/collect_two_drone_target_dataset.py \
    --count 1 \
    --scene_id 3 \
    --output /run/human_target_smoke_scene3/ \
    --target_prefab_id human_targets/person_standing/meshes/standing \
    --target_visual_size 1.0