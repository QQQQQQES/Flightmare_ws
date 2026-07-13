#include "flightlib/envs/vec_env.hpp"

namespace flightlib {

template<typename EnvBase>
VecEnv<EnvBase>::VecEnv()
  : VecEnv(getenv("FLIGHTMARE_PATH") +
           std::string("/flightlib/configs/vec_env.yaml")) {}

template<typename EnvBase>
VecEnv<EnvBase>::VecEnv(const YAML::Node& cfg_node) : cfg_(cfg_node) {
  // initialization
  init();
}

template<typename EnvBase>
VecEnv<EnvBase>::VecEnv(const std::string& cfgs, const bool from_file) {
  // load environment configuration
  if (from_file) {
    // load directly from a yaml file
    cfg_ = YAML::LoadFile(cfgs);
  } else {
    // load from a string or dictionary
    cfg_ = YAML::Load(cfgs);
  }
  // initialization
  init();
}

template<typename EnvBase>
void VecEnv<EnvBase>::init(void) {
  //
  unity_render_ = cfg_["env"]["render"].as<bool>();
  seed_ = cfg_["env"]["seed"].as<int>();
  num_envs_ = cfg_["env"]["num_envs"].as<int>();
  scene_id_ = cfg_["env"]["scene_id"].as<SceneID>();

  // set threads
  omp_set_num_threads(cfg_["env"]["num_threads"].as<int>());

  // create & setup environments
  std::vector<int> camera_env_ids;
  if (cfg_["env"]["camera_env_ids"]) {
    camera_env_ids = cfg_["env"]["camera_env_ids"].as<std::vector<int>>();
  }
  for (int i = 0; i < num_envs_; i++) {
    if (!camera_env_ids.empty() &&
        std::find(camera_env_ids.begin(), camera_env_ids.end(), i) == camera_env_ids.end()) {
      YAML::Node env_cfg = YAML::Clone(cfg_);
      env_cfg["quadrotor_env"]["add_camera"] = false;
      envs_.push_back(std::make_unique<EnvBase>(env_cfg));
    } else {
      envs_.push_back(std::make_unique<EnvBase>());
    }
  }

  if (cfg_["env"]["target_object_env_ids"]) {
    const std::vector<int> target_object_env_ids =
      cfg_["env"]["target_object_env_ids"].as<std::vector<int>>();
    const std::string prefab_id = cfg_["env"]["target_object_prefab_id"]
      ? cfg_["env"]["target_object_prefab_id"].as<std::string>()
      : "objects/cube";
    for (const int env_id : target_object_env_ids) {
      if (env_id >= 0 && env_id < num_envs_) {
        envs_[env_id]->enableVisualObject(prefab_id);
      }
    }
  }

  // set Unity
  setUnity(unity_render_);

  obs_dim_ = envs_[0]->getObsDim();
  act_dim_ = envs_[0]->getActDim();
  img_width_ = envs_[0]->getImgWidth();
  img_height_ = envs_[0]->getImgHeight();

  // generate reward names
  // compute it once to get reward names. actual value is not used
  envs_[0]->updateExtraInfo();
  for (auto& re : envs_[0]->extra_info_) {
    extra_info_names_.push_back(re.first);
  }
}

template<typename EnvBase>
VecEnv<EnvBase>::~VecEnv() {}

template<typename EnvBase>
bool VecEnv<EnvBase>::reset(Ref<MatrixRowMajor<>> obs) {
  if (obs.rows() != num_envs_ || obs.cols() != obs_dim_) {
    logger_.error(
      "Input matrix dimensions do not match with that of the environment.");
    return false;
  }

  receive_id_ = 0;
  for (int i = 0; i < num_envs_; i++) {
    envs_[i]->reset(obs.row(i));
  }
  return true;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::setState(ConstRef<MatrixRowMajor<>> state) {
  if (state.rows() != num_envs_ || state.cols() != 13) {
    logger_.error("Input state dimensions do not match the expected 13D state.");
    return false;
  }
  for (int i = 0; i < num_envs_; i++) {
    envs_[i]->setState(state.row(i));
  }
  return true;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::step(Ref<MatrixRowMajor<>> act, Ref<MatrixRowMajor<>> obs,
                           Ref<Vector<>> reward, Ref<BoolVector<>> done,
                           Ref<MatrixRowMajor<>> extra_info) {
  if (act.rows() != num_envs_ || act.cols() != act_dim_ ||
      obs.rows() != num_envs_ || obs.cols() != obs_dim_ ||
      reward.rows() != num_envs_ || reward.cols() != 1 ||
      done.rows() != num_envs_ || done.cols() != 1 ||
      extra_info.rows() != num_envs_ ||
      extra_info.cols() != extra_info_names_.size()) {
    logger_.error(
      "Input matrix dimensions do not match with that of the environment.");
    return false;
  }

#pragma omp parallel for schedule(dynamic)
  for (int i = 0; i < num_envs_; i++) {
    perAgentStep(i, act, obs, reward, done, extra_info);
  }

  if (unity_render_ && unity_ready_) {
    unity_bridge_ptr_->getRender(0);
    unity_bridge_ptr_->handleOutput();
  }
  return true;
}

template<typename EnvBase>
void VecEnv<EnvBase>::testStep(Ref<MatrixRowMajor<>> act,
                               Ref<MatrixRowMajor<>> obs, Ref<Vector<>> reward,
                               Ref<BoolVector<>> done,
                               Ref<MatrixRowMajor<>> extra_info) {
  perAgentStep(0, act, obs, reward, done, extra_info);
  envs_[0]->getObs(obs.row(0));
}

template<typename EnvBase>
void VecEnv<EnvBase>::close() {
  for (int i = 0; i < num_envs_; i++) {
    envs_[i]->close();
  }
}

template<typename EnvBase>
void VecEnv<EnvBase>::setSeed(const int seed) {
  int seed_inc = seed;
  for (int i = 0; i < num_envs_; i++) envs_[i]->setSeed(seed_inc++);
}

template<typename EnvBase>
void VecEnv<EnvBase>::getObs(Ref<MatrixRowMajor<>> obs) {
  for (int i = 0; i < num_envs_; i++) envs_[i]->getObs(obs.row(i));
}

template<typename EnvBase>
bool VecEnv<EnvBase>::setVisualSize(int env_id, ConstRef<Vector<3>> size) {
  if (env_id < 0 || env_id >= num_envs_) {
    logger_.error("Input env_id is out of range.");
    return false;
  }
  envs_[env_id]->setVisualSize(size);
  return true;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::getRGBImage(Ref<ImgMatrixRowMajor<>> img,
                                  const bool rgb_image) {
  if (img.rows() != num_envs_) {
    logger_.error("Input image matrix row count does not match num_envs.");
    return false;
  }
  bool valid_img = true;
  for (int i = 0; i < num_envs_; i++) {
    valid_img &= envs_[i]->getRGBImage(img.row(i), rgb_image);
  }
  return valid_img;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::getDepthImage(Ref<DepthImgMatrixRowMajor<>> img) {
  if (img.rows() != num_envs_) {
    logger_.error("Input depth matrix row count does not match num_envs.");
    return false;
  }
  bool valid_img = true;
  for (int i = 0; i < num_envs_; i++) {
    valid_img &= envs_[i]->getDepthImage(img.row(i));
  }
  return valid_img;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::savePointCloud(const std::string& path,
                                     const std::string& file_name,
                                     const std::vector<Scalar>& range,
                                     const std::vector<Scalar>& origin,
                                     Scalar resolution,
                                     Scalar timeout) {
  if (unity_bridge_ptr_ == nullptr) return false;
  if (range.size() != 3 || origin.size() != 3) {
    logger_.error("Pointcloud range and origin must contain exactly 3 values.");
    return false;
  }

  PointCloudMessage_t pointcloud_msg;
  pointcloud_msg.path = path;
  pointcloud_msg.file_name = file_name;
  pointcloud_msg.range = range;
  pointcloud_msg.origin = origin;
  pointcloud_msg.resolution = resolution;
  return unity_bridge_ptr_->getPointCloud(pointcloud_msg, timeout);
}


template<typename EnvBase>
size_t VecEnv<EnvBase>::getEpisodeLength(void) {
  if (envs_.size() <= 0) {
    return 0;
  } else {
    return (size_t)envs_[0]->getMaxT() / envs_[0]->getSimTimeStep();
  }
}

template<typename EnvBase>
void VecEnv<EnvBase>::perAgentStep(int agent_id, Ref<MatrixRowMajor<>> act,
                                   Ref<MatrixRowMajor<>> obs,
                                   Ref<Vector<>> reward, Ref<BoolVector<>> done,
                                   Ref<MatrixRowMajor<>> extra_info) {
  reward(agent_id) =
    envs_[agent_id]->step(act.row(agent_id), obs.row(agent_id));

  Scalar terminal_reward = 0;
  done(agent_id) = envs_[agent_id]->isTerminalState(terminal_reward);

  envs_[agent_id]->updateExtraInfo();
  for (int j = 0; j < extra_info.cols(); j++)
    extra_info(agent_id, j) =
      envs_[agent_id]->extra_info_[extra_info_names_[j]];

  if (done[agent_id]) {
    envs_[agent_id]->reset(obs.row(agent_id));
    reward(agent_id) += terminal_reward;
  }
}

template<typename EnvBase>
bool VecEnv<EnvBase>::setUnity(bool render) {
  unity_render_ = render;
  if (unity_render_ && unity_bridge_ptr_ == nullptr) {
    // create unity bridge
    unity_bridge_ptr_ = UnityBridge::getInstance();
    // add objects to Unity
    for (int i = 0; i < num_envs_; i++) {
      envs_[i]->addObjectsToUnity(unity_bridge_ptr_);
    }
    logger_.info("Flightmare Bridge is created.");
  }
  return true;
}

template<typename EnvBase>
bool VecEnv<EnvBase>::connectUnity(void) {
  if (unity_bridge_ptr_ == nullptr) return false;
  unity_ready_ = unity_bridge_ptr_->connectUnity(scene_id_);
  return unity_ready_;
}

template<typename EnvBase>
void VecEnv<EnvBase>::render(void) {
  if (unity_render_ && unity_ready_) {
    receive_id_++;
    unity_bridge_ptr_->getRender(receive_id_);
    unity_bridge_ptr_->handleOutput();
  }
}

template<typename EnvBase>
void VecEnv<EnvBase>::isTerminalState(Ref<BoolVector<>> terminal_state) {}

template<typename EnvBase>
void VecEnv<EnvBase>::disconnectUnity(void) {
  if (unity_bridge_ptr_ != nullptr) {
    unity_bridge_ptr_->disconnectUnity();
    unity_ready_ = false;
  } else {
    logger_.warn("Flightmare Unity Bridge is not initialized.");
  }
}

template<typename EnvBase>
void VecEnv<EnvBase>::curriculumUpdate(void) {
  for (int i = 0; i < num_envs_; i++) envs_[i]->curriculumUpdate();
}

// template<typename EnvBase>
// std::ostream& operator<<(std::ostream& os, const VecEnv<EnvBase>& env) {
//   os.precision(3);
//   os << "Vectorized Environment:\n"
//      << "obs dim =            [" << env.obs_dim_ << "]\n"
//      << "act dim =            [" << env.act_dim_ << "]\n"
//      << "num_envs =           [" << env.num_envs_ << "]\n"
//      << "seed =               [" << env.seed_ << "]\n"
//      << "scene_id =           [" << env.scene_id_ << std::endl;
//   os.precision();
//   return os;
// }

// IMPORTANT. Otherwise:
// Segmentation fault (core dumped)
template class VecEnv<QuadrotorEnv>;

}  // namespace flightlib
