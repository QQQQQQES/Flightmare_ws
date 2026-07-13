#include "flightlib/envs/quadrotor_env/quadrotor_env.hpp"

#include <opencv2/imgproc.hpp>

namespace flightlib {

QuadrotorEnv::QuadrotorEnv()
  : QuadrotorEnv(getenv("FLIGHTMARE_PATH") +
                 std::string("/flightlib/configs/quadrotor_env.yaml")) {}

QuadrotorEnv::QuadrotorEnv(const std::string &cfg_path)
  : EnvBase(),
    pos_coeff_(0.0),
    ori_coeff_(0.0),
    lin_vel_coeff_(0.0),
    ang_vel_coeff_(0.0),
    act_coeff_(0.0),
    goal_state_((Vector<quadenv::kNObs>() << 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 0.0,
	                 0.0, 0.0, 0.0, 0.0, 0.0)
	                  .finished()) {
  // load configuration file
  YAML::Node cfg_ = YAML::LoadFile(cfg_path);
  initFromConfig(cfg_);
}

QuadrotorEnv::QuadrotorEnv(const YAML::Node &cfg)
  : EnvBase(),
    pos_coeff_(0.0),
    ori_coeff_(0.0),
    lin_vel_coeff_(0.0),
    ang_vel_coeff_(0.0),
    act_coeff_(0.0),
    goal_state_((Vector<quadenv::kNObs>() << 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 0.0,
	                 0.0, 0.0, 0.0, 0.0, 0.0)
	                  .finished()) {
  initFromConfig(cfg);
}

void QuadrotorEnv::initFromConfig(const YAML::Node& cfg_) {
  quadrotor_ptr_ = std::make_shared<Quadrotor>();
  // update dynamics
  QuadrotorDynamics dynamics;
  dynamics.updateParams(cfg_);
  quadrotor_ptr_->updateDynamics(dynamics);

  // define a bounding box
  world_box_ << -20, 20, -20, 20, 0, 20;
  if (!quadrotor_ptr_->setWorldBox(world_box_)) {
    logger_.error("cannot set wolrd box");
  };

  // define input and output dimension for the environment
  obs_dim_ = quadenv::kNObs;
  act_dim_ = quadenv::kNAct;

  Scalar mass = quadrotor_ptr_->getMass();
  act_mean_ = Vector<quadenv::kNAct>::Ones() * (-mass * Gz) / 4;
  act_std_ = Vector<quadenv::kNAct>::Ones() * (-mass * 2 * Gz) / 4;

  // load parameters
  loadParam(cfg_);
  if (!configCamera(cfg_)) {
    logger_.warn("RGB camera is not configured. Visual dataset capture will be unavailable.");
  }
}

QuadrotorEnv::~QuadrotorEnv() {}

void QuadrotorEnv::enableVisualObject(const std::string& prefab_id) {
  visual_object_enabled_ = true;
  visual_object_ptr_ = std::make_shared<StaticObject>(
    "target_object_" + std::to_string(reinterpret_cast<std::uintptr_t>(this)),
    prefab_id);
  Vector<3> quad_size(0.01, 0.01, 0.01);
  quadrotor_ptr_->setSize(quad_size);
}

void QuadrotorEnv::setVisualSize(ConstRef<Vector<3>> size) {
  const Vector<3> size_copy = size;
  if (visual_object_enabled_ && visual_object_ptr_ != nullptr) {
    visual_object_ptr_->setSize(size_copy);
    Vector<3> quad_size(0.01, 0.01, 0.01);
    quadrotor_ptr_->setSize(quad_size);
    return;
  }
  quadrotor_ptr_->setSize(size_copy);
}

void QuadrotorEnv::syncVisualObject() {
  if (!visual_object_enabled_ || visual_object_ptr_ == nullptr) {
    return;
  }
  visual_object_ptr_->setPosition(quad_state_.p);
  visual_object_ptr_->setQuaternion(quad_state_.q());
}

bool QuadrotorEnv::reset(Ref<Vector<>> obs, const bool random) {
  quad_state_.setZero();
  quad_act_.setZero();

  if (random) {
    // randomly reset the quadrotor state
    // reset position
    quad_state_.x(QS::POSX) = uniform_dist_(random_gen_);
    quad_state_.x(QS::POSY) = uniform_dist_(random_gen_);
    quad_state_.x(QS::POSZ) = uniform_dist_(random_gen_) + 5;
    if (quad_state_.x(QS::POSZ) < -0.0)
      quad_state_.x(QS::POSZ) = -quad_state_.x(QS::POSZ);
    // reset linear velocity
    quad_state_.x(QS::VELX) = uniform_dist_(random_gen_);
    quad_state_.x(QS::VELY) = uniform_dist_(random_gen_);
    quad_state_.x(QS::VELZ) = uniform_dist_(random_gen_);
    // reset orientation
    quad_state_.x(QS::ATTW) = uniform_dist_(random_gen_);
    quad_state_.x(QS::ATTX) = uniform_dist_(random_gen_);
    quad_state_.x(QS::ATTY) = uniform_dist_(random_gen_);
    quad_state_.x(QS::ATTZ) = uniform_dist_(random_gen_);
    quad_state_.qx /= quad_state_.qx.norm();
  }
  // reset quadrotor with random states
  quadrotor_ptr_->reset(quad_state_);
  syncVisualObject();

  // reset control command
  cmd_.t = 0.0;
  cmd_.thrusts.setZero();

  // obtain observations
  getObs(obs);
  return true;
}

void QuadrotorEnv::setState(ConstRef<Vector<>> state) {
  if (state.rows() != 13) {
    logger_.error("State must be 13D: [pos(3), vel(3), acc(3), quat_wxyz(4)]");
    return;
  }
  quad_state_.setZero();
  quad_state_.x(QS::POSX) = state(0);
  quad_state_.x(QS::POSY) = state(1);
  quad_state_.x(QS::POSZ) = state(2);
  quad_state_.x(QS::VELX) = state(3);
  quad_state_.x(QS::VELY) = state(4);
  quad_state_.x(QS::VELZ) = state(5);
  quad_state_.x(QS::ACCX) = state(6);
  quad_state_.x(QS::ACCY) = state(7);
  quad_state_.x(QS::ACCZ) = state(8);
  quad_state_.x(QS::ATTW) = state(9);
  quad_state_.x(QS::ATTX) = state(10);
  quad_state_.x(QS::ATTY) = state(11);
  quad_state_.x(QS::ATTZ) = state(12);
  quadrotor_ptr_->reset(quad_state_);
  syncVisualObject();
}

bool QuadrotorEnv::getObs(Ref<Vector<>> obs) {
  quadrotor_ptr_->getState(&quad_state_);

  // convert quaternion to euler angle
  Vector<3> euler_zyx = quad_state_.q().toRotationMatrix().eulerAngles(2, 1, 0);
  // quaternionToEuler(quad_state_.q(), euler);
  quad_obs_ << quad_state_.p, euler_zyx, quad_state_.v, quad_state_.w;

  obs.segment<quadenv::kNObs>(quadenv::kObs) = quad_obs_;
  return true;
}

Scalar QuadrotorEnv::step(const Ref<Vector<>> act, Ref<Vector<>> obs) {
  quad_act_ = act.cwiseProduct(act_std_) + act_mean_;
  cmd_.t += sim_dt_;
  cmd_.thrusts = quad_act_;

  // simulate quadrotor
  quadrotor_ptr_->run(cmd_, sim_dt_);

  // update observations
  getObs(obs);

  Matrix<3, 3> rot = quad_state_.q().toRotationMatrix();

  // ---------------------- reward function design
  // - position tracking
  Scalar pos_reward =
    pos_coeff_ * (quad_obs_.segment<quadenv::kNPos>(quadenv::kPos) -
                  goal_state_.segment<quadenv::kNPos>(quadenv::kPos))
                   .squaredNorm();
  // - orientation tracking
  Scalar ori_reward =
    ori_coeff_ * (quad_obs_.segment<quadenv::kNOri>(quadenv::kOri) -
                  goal_state_.segment<quadenv::kNOri>(quadenv::kOri))
                   .squaredNorm();
  // - linear velocity tracking
  Scalar lin_vel_reward =
    lin_vel_coeff_ * (quad_obs_.segment<quadenv::kNLinVel>(quadenv::kLinVel) -
                      goal_state_.segment<quadenv::kNLinVel>(quadenv::kLinVel))
                       .squaredNorm();
  // - angular velocity tracking
  Scalar ang_vel_reward =
    ang_vel_coeff_ * (quad_obs_.segment<quadenv::kNAngVel>(quadenv::kAngVel) -
                      goal_state_.segment<quadenv::kNAngVel>(quadenv::kAngVel))
                       .squaredNorm();

  // - control action penalty
  Scalar act_reward = act_coeff_ * act.cast<Scalar>().norm();

  Scalar total_reward =
    pos_reward + ori_reward + lin_vel_reward + ang_vel_reward + act_reward;

  // survival reward
  total_reward += 0.1;

  return total_reward;
}

bool QuadrotorEnv::isTerminalState(Scalar &reward) {
  if (quad_state_.x(QS::POSZ) <= 0.02) {
    reward = -0.02;
    return true;
  }
  reward = 0.0;
  return false;
}

bool QuadrotorEnv::loadParam(const YAML::Node &cfg) {
  if (cfg["quadrotor_env"]) {
    sim_dt_ = cfg["quadrotor_env"]["sim_dt"].as<Scalar>();
    max_t_ = cfg["quadrotor_env"]["max_t"].as<Scalar>();
    if (cfg["quadrotor_env"]["add_camera"]) {
      const bool add_camera = cfg["quadrotor_env"]["add_camera"].as<bool>();
      if (!add_camera) {
        width_ = 0;
        height_ = 0;
        img_width_ = 0;
        img_height_ = 0;
      }
    }
  } else {
    return false;
  }

  if (cfg["rl"]) {
    // load reinforcement learning related parameters
    pos_coeff_ = cfg["rl"]["pos_coeff"].as<Scalar>();
    ori_coeff_ = cfg["rl"]["ori_coeff"].as<Scalar>();
    lin_vel_coeff_ = cfg["rl"]["lin_vel_coeff"].as<Scalar>();
    ang_vel_coeff_ = cfg["rl"]["ang_vel_coeff"].as<Scalar>();
    act_coeff_ = cfg["rl"]["act_coeff"].as<Scalar>();
  } else {
    return false;
  }
  return true;
}

bool QuadrotorEnv::configCamera(const YAML::Node& cfg) {
  if (!cfg["quadrotor_env"] || !cfg["quadrotor_env"]["add_camera"] ||
      !cfg["quadrotor_env"]["add_camera"].as<bool>()) {
    return false;
  }

  if (rgb_camera_left_ != nullptr) {
    logger_.warn("RGB camera already exists. Skipping duplicate camera configuration.");
    return false;
  }

  rgb_camera_left_ = std::make_shared<RGBCamera>();

  width_ = cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["width"]
             ? cfg["rgb_camera_left"]["width"].as<int>()
             : 160;
  height_ = cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["height"]
              ? cfg["rgb_camera_left"]["height"].as<int>()
              : 90;
  fov_ = cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["fov"]
           ? cfg["rgb_camera_left"]["fov"].as<Scalar>()
           : 90.0f;

  std::vector<Scalar> t_BC_vec{0.0f, 0.0f, 0.1f};
  std::vector<Scalar> r_BC_vec{0.0f, 0.0f, -90.0f};
  if (cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["t_BC"]) {
    t_BC_vec = cfg["rgb_camera_left"]["t_BC"].as<std::vector<Scalar>>();
  }
  if (cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["r_BC"]) {
    r_BC_vec = cfg["rgb_camera_left"]["r_BC"].as<std::vector<Scalar>>();
  }

  Vector<3> t_BC(t_BC_vec.data());
  Matrix<3, 3> r_BC =
    (AngleAxis(r_BC_vec[2] * M_PI / 180.0f, Vector<3>::UnitZ()) *
     AngleAxis(r_BC_vec[1] * M_PI / 180.0f, Vector<3>::UnitY()) *
     AngleAxis(r_BC_vec[0] * M_PI / 180.0f, Vector<3>::UnitX()))
      .toRotationMatrix();

  const double hor_fov_radians = M_PI * (static_cast<double>(fov_) / 180.0);
  const double flightmare_fov =
    2.0 * std::atan(std::tan(hor_fov_radians / 2.0) *
                    static_cast<double>(height_) / static_cast<double>(width_)) *
    180.0 / M_PI;

  rgb_camera_left_->setFOV(static_cast<Scalar>(flightmare_fov));
  rgb_camera_left_->setWidth(width_);
  rgb_camera_left_->setHeight(height_);
  rgb_camera_left_->setRelPose(t_BC, r_BC);

  const bool enable_depth =
    cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["enable_depth"]
      ? cfg["rgb_camera_left"]["enable_depth"].as<bool>()
      : false;
  const bool enable_segmentation =
    cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["enable_segmentation"]
      ? cfg["rgb_camera_left"]["enable_segmentation"].as<bool>()
      : false;
  const bool enable_opticalflow =
    cfg["rgb_camera_left"] && cfg["rgb_camera_left"]["enable_opticalflow"]
      ? cfg["rgb_camera_left"]["enable_opticalflow"].as<bool>()
      : false;

  rgb_camera_left_->enableDepth(enable_depth);
  rgb_camera_left_->enableSegmentation(enable_segmentation);
  rgb_camera_left_->enableOpticalFlow(enable_opticalflow);

  quadrotor_ptr_->addRGBCamera(rgb_camera_left_);

  img_width_ = rgb_camera_left_->getWidth();
  img_height_ = rgb_camera_left_->getHeight();
  rgb_img_ = cv::Mat::zeros(
    img_height_, img_width_,
    CV_MAKETYPE(CV_8U, rgb_camera_left_->getChannels()));
  gray_img_ = cv::Mat::zeros(img_height_, img_width_, CV_8UC1);
  depth_img_ = cv::Mat::zeros(img_height_, img_width_, CV_32FC1);
  return true;
}

bool QuadrotorEnv::getAct(Ref<Vector<>> act) const {
  if (cmd_.t >= 0.0 && quad_act_.allFinite()) {
    act = quad_act_;
    return true;
  }
  return false;
}

bool QuadrotorEnv::getAct(Command *const cmd) const {
  if (!cmd_.valid()) return false;
  *cmd = cmd_;
  return true;
}

bool QuadrotorEnv::getRGBImage(Ref<ImgVector<>> img, const bool rgb) {
  if (!rgb_camera_left_) {
    logger_.error("No RGB camera configured. Cannot retrieve images.");
    return false;
  }

  if (!rgb_camera_left_->getRGBImage(rgb_img_)) {
    logger_.error("RGB camera queue is empty.");
    return false;
  }

  if (rgb_img_.rows != img_height_ || rgb_img_.cols != img_width_) {
    logger_.error("Image resolution mismatch. rows=%d cols=%d expected_rows=%d expected_cols=%d",
                  rgb_img_.rows, rgb_img_.cols, img_height_, img_width_);
    return false;
  }

  if (!rgb) {
    cv::cvtColor(rgb_img_, gray_img_, cv::COLOR_RGB2GRAY);
    img = Map<ImgVector<>>(gray_img_.data, gray_img_.rows * gray_img_.cols);
    return true;
  }

  img = Map<ImgVector<>>(
    rgb_img_.data,
    rgb_img_.rows * rgb_img_.cols * rgb_camera_left_->getChannels());
  return true;
}

bool QuadrotorEnv::getDepthImage(Ref<DepthImgVector<>> img) {
  if (!rgb_camera_left_) {
    logger_.error("No RGB camera configured. Cannot retrieve depth.");
    return false;
  }

  if (!rgb_camera_left_->getDepthMap(depth_img_)) {
    logger_.error("Depth camera queue is empty.");
    return false;
  }

  if (depth_img_.rows != img_height_ || depth_img_.cols != img_width_) {
    logger_.error("Depth resolution mismatch. rows=%d cols=%d expected_rows=%d expected_cols=%d",
                  depth_img_.rows, depth_img_.cols, img_height_, img_width_);
    return false;
  }

  img = Map<DepthImgVector<>>(reinterpret_cast<float*>(depth_img_.data),
                              depth_img_.rows * depth_img_.cols);
  return true;
}

void QuadrotorEnv::addObjectsToUnity(std::shared_ptr<UnityBridge> bridge) {
  bridge->addQuadrotor(quadrotor_ptr_);
  if (visual_object_enabled_ && visual_object_ptr_ != nullptr) {
    bridge->addStaticObject(visual_object_ptr_);
  }
}

std::ostream &operator<<(std::ostream &os, const QuadrotorEnv &quad_env) {
  os.precision(3);
  os << "Quadrotor Environment:\n"
     << "obs dim =            [" << quad_env.obs_dim_ << "]\n"
     << "act dim =            [" << quad_env.act_dim_ << "]\n"
     << "sim dt =             [" << quad_env.sim_dt_ << "]\n"
     << "max_t =              [" << quad_env.max_t_ << "]\n"
     << "act_mean =           [" << quad_env.act_mean_.transpose() << "]\n"
     << "act_std =            [" << quad_env.act_std_.transpose() << "]\n"
     << "obs_mean =           [" << quad_env.obs_mean_.transpose() << "]\n"
     << "obs_std =            [" << quad_env.obs_std_.transpose() << std::endl;
  os.precision();
  return os;
}

}  // namespace flightlib
