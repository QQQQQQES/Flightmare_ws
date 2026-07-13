#pragma once

// std lib
#include <stdlib.h>
#include <cmath>
#include <iostream>
#include <memory>

// yaml cpp
#include <yaml-cpp/yaml.h>

// flightlib
#include <opencv2/core/core.hpp>
#include "flightlib/common/math.hpp"
#include "flightlib/bridges/unity_bridge.hpp"
#include "flightlib/common/command.hpp"
#include "flightlib/common/logger.hpp"
#include "flightlib/common/quad_state.hpp"
#include "flightlib/common/types.hpp"
#include "flightlib/envs/env_base.hpp"
#include "flightlib/objects/static_object.hpp"
#include "flightlib/objects/quadrotor.hpp"
#include "flightlib/sensors/rgb_camera.hpp"

namespace flightlib {

namespace quadenv {

enum Ctl : int {
  // observations
  kObs = 0,
  //
  kPos = 0,
  kNPos = 3,
  kOri = 3,
  kNOri = 3,
  kLinVel = 6,
  kNLinVel = 3,
  kAngVel = 9,
  kNAngVel = 3,
  kNObs = 12,
  // control actions
  kAct = 0,
  kNAct = 4,
};
};
class QuadrotorEnv final : public EnvBase {
 public:
  EIGEN_MAKE_ALIGNED_OPERATOR_NEW

  QuadrotorEnv();
  QuadrotorEnv(const std::string &cfg_path);
  QuadrotorEnv(const YAML::Node &cfg);
  ~QuadrotorEnv();

  // - public OpenAI-gym-style functions
  bool reset(Ref<Vector<>> obs, const bool random = true) override;
  Scalar step(const Ref<Vector<>> act, Ref<Vector<>> obs) override;

  // - public set functions
  bool loadParam(const YAML::Node &cfg);
  void setState(ConstRef<Vector<>> state);
  void setVisualSize(ConstRef<Vector<3>> size);
  void enableVisualObject(const std::string& prefab_id);

  // - public get functions
  bool getObs(Ref<Vector<>> obs) override;
  bool getAct(Ref<Vector<>> act) const;
  bool getAct(Command *const cmd) const;
  bool getRGBImage(Ref<ImgVector<>> img, const bool rgb);
  bool getDepthImage(Ref<DepthImgVector<>> img);
  inline int getImgWidth() const { return img_width_; }
  inline int getImgHeight() const { return img_height_; }

  // - auxiliar functions
  bool isTerminalState(Scalar &reward) override;
  void addObjectsToUnity(std::shared_ptr<UnityBridge> bridge);
  bool configCamera(const YAML::Node& cfg);
  void initFromConfig(const YAML::Node& cfg);

  friend std::ostream &operator<<(std::ostream &os,
                                  const QuadrotorEnv &quad_env);

 private:
  // quadrotor
  std::shared_ptr<Quadrotor> quadrotor_ptr_;
  std::shared_ptr<StaticObject> visual_object_ptr_;
  std::shared_ptr<RGBCamera> rgb_camera_left_;
  QuadState quad_state_;
  Command cmd_;
  Logger logger_{"QaudrotorEnv"};
  cv::Mat rgb_img_;
  cv::Mat gray_img_;
  cv::Mat depth_img_;

  // Define reward for training
  Scalar pos_coeff_, ori_coeff_, lin_vel_coeff_, ang_vel_coeff_, act_coeff_;

  // observations and actions (for RL)
  Vector<quadenv::kNObs> quad_obs_;
  Vector<quadenv::kNAct> quad_act_;

  // reward function design (for model-free reinforcement learning)
  Vector<quadenv::kNObs> goal_state_;

  // action and observation normalization (for learning)
  Vector<quadenv::kNAct> act_mean_;
  Vector<quadenv::kNAct> act_std_;
  Vector<quadenv::kNObs> obs_mean_ = Vector<quadenv::kNObs>::Zero();
  Vector<quadenv::kNObs> obs_std_ = Vector<quadenv::kNObs>::Ones();
  int width_{0};
  int height_{0};
  int img_width_{0};
  int img_height_{0};
  Scalar fov_{90.0};
  bool visual_object_enabled_{false};

  YAML::Node cfg_;
  Matrix<3, 2> world_box_;

  void syncVisualObject();
};

}  // namespace flightlib
