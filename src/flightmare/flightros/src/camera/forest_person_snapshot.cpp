// flightlib
#include "flightlib/bridges/unity_bridge.hpp"
#include "flightlib/bridges/unity_message_types.hpp"
#include "flightlib/common/quad_state.hpp"
#include "flightlib/common/types.hpp"
#include "flightlib/objects/quadrotor.hpp"
#include "flightlib/objects/static_object.hpp"
#include "flightlib/sensors/rgb_camera.hpp"

#include <opencv2/imgcodecs.hpp>
#include <ros/ros.h>

#include <cstdlib>
#include <algorithm>
#include <filesystem>
#include <iostream>
#include <sstream>
#include <string>

using namespace flightlib;

namespace {

struct Options {
  std::string output_path;
  std::string prefab_id{"person_real"};
  int scene_id{UnityScene::NATUREFOREST};
  int width{1280};
  int height{720};
  int warmup_frames{8};
  Scalar fov_deg{90.0};
  Vector<3> quad_position{0.0, 0.0, 1.6};
  Vector<3> quad_size{0.01, 0.01, 0.01};
  Vector<3> camera_position{0.0, 0.0, 0.1};
  Vector<3> person_position{8.0, 0.0, 0.0};
  Vector<3> person_size{1.0, 1.0, 1.0};
};

bool parseTriple(const char* text, Vector<3>& out) {
  std::stringstream ss(text);
  Scalar x, y, z;
  char comma1, comma2;
  if (!(ss >> x >> comma1 >> y >> comma2 >> z) || comma1 != ',' || comma2 != ',') {
    return false;
  }
  out << x, y, z;
  return true;
}

bool parseArgs(int argc, char** argv, Options& options) {
  for (int i = 1; i < argc; ++i) {
    std::string arg(argv[i]);
    auto require_value = [&](const std::string& name) -> const char* {
      if (i + 1 >= argc) {
        std::cerr << "Missing value for " << name << std::endl;
        std::exit(1);
      }
      return argv[++i];
    };

    if (arg == "--output") {
      options.output_path = require_value(arg);
    } else if (arg == "--prefab_id") {
      options.prefab_id = require_value(arg);
    } else if (arg == "--scene_id") {
      options.scene_id = std::stoi(require_value(arg));
    } else if (arg == "--width") {
      options.width = std::stoi(require_value(arg));
    } else if (arg == "--height") {
      options.height = std::stoi(require_value(arg));
    } else if (arg == "--warmup_frames") {
      options.warmup_frames = std::stoi(require_value(arg));
    } else if (arg == "--fov_deg") {
      options.fov_deg = std::stof(require_value(arg));
    } else if (arg == "--quad_position") {
      if (!parseTriple(require_value(arg), options.quad_position)) {
        std::cerr << "Invalid --quad_position, expected x,y,z" << std::endl;
        return false;
      }
    } else if (arg == "--quad_size") {
      if (!parseTriple(require_value(arg), options.quad_size)) {
        std::cerr << "Invalid --quad_size, expected x,y,z" << std::endl;
        return false;
      }
    } else if (arg == "--camera_position") {
      if (!parseTriple(require_value(arg), options.camera_position)) {
        std::cerr << "Invalid --camera_position, expected x,y,z" << std::endl;
        return false;
      }
    } else if (arg == "--person_position") {
      if (!parseTriple(require_value(arg), options.person_position)) {
        std::cerr << "Invalid --person_position, expected x,y,z" << std::endl;
        return false;
      }
    } else if (arg == "--person_size") {
      if (!parseTriple(require_value(arg), options.person_size)) {
        std::cerr << "Invalid --person_size, expected x,y,z" << std::endl;
        return false;
      }
    } else {
      std::cerr << "Unknown argument: " << arg << std::endl;
      return false;
    }
  }

  if (options.output_path.empty()) {
    const char* flightmare_path = std::getenv("FLIGHTMARE_PATH");
    if (flightmare_path == nullptr) {
      std::cerr << "FLIGHTMARE_PATH is not set and no --output was provided." << std::endl;
      return false;
    }
    options.output_path = std::string(flightmare_path) +
                          "/flightrl/examples/generated/forest_person_snapshot.png";
  }
  return true;
}

}  // namespace

int main(int argc, char* argv[]) {
  ros::init(argc, argv, "forest_person_snapshot");

  Options options;
  if (!parseArgs(argc, argv, options)) {
    return 1;
  }

  std::filesystem::path output_path(options.output_path);
  std::filesystem::create_directories(output_path.parent_path());

  std::shared_ptr<Quadrotor> quad_ptr = std::make_shared<Quadrotor>();
  quad_ptr->setSize(options.quad_size);

  QuadState quad_state;
  quad_state.setZero();
  quad_state.x[QS::POSX] = options.quad_position.x();
  quad_state.x[QS::POSY] = options.quad_position.y();
  quad_state.x[QS::POSZ] = options.quad_position.z();
  quad_ptr->setState(quad_state);

  std::shared_ptr<RGBCamera> rgb_camera = std::make_shared<RGBCamera>();
  Vector<3> B_r_BC = options.camera_position;
  Matrix<3, 3> R_BC =
    (AngleAxis(-90.0 * M_PI / 180.0, Vector<3>::UnitZ()) *
     AngleAxis(0.0, Vector<3>::UnitY()) *
     AngleAxis(0.0, Vector<3>::UnitX()))
      .toRotationMatrix();
  rgb_camera->setFOV(options.fov_deg);
  rgb_camera->setWidth(options.width);
  rgb_camera->setHeight(options.height);
  rgb_camera->setRelPose(B_r_BC, R_BC);
  quad_ptr->addRGBCamera(rgb_camera);

  std::shared_ptr<StaticObject> person =
    std::make_shared<StaticObject>("person_0", options.prefab_id);
  person->setPosition(options.person_position);
  person->setQuaternion(Quaternion(1.0, 0.0, 0.0, 0.0));
  person->setSize(options.person_size);

  std::shared_ptr<UnityBridge> unity_bridge_ptr = UnityBridge::getInstance();
  unity_bridge_ptr->addStaticObject(person);
  unity_bridge_ptr->addQuadrotor(quad_ptr);

  if (!unity_bridge_ptr->connectUnity(static_cast<SceneID>(options.scene_id))) {
    std::cerr << "Failed to connect Unity." << std::endl;
    return 2;
  }

  for (int frame_id = 0; frame_id < std::max(options.warmup_frames, 1); ++frame_id) {
    unity_bridge_ptr->getRender(frame_id);
    if (!unity_bridge_ptr->handleOutput()) {
      std::cerr << "Unity output handling failed at frame " << frame_id << std::endl;
      return 3;
    }
  }

  cv::Mat image;
  if (!rgb_camera->getRGBImage(image) || image.empty()) {
    std::cerr << "Failed to retrieve RGB image." << std::endl;
    return 4;
  }

  if (!cv::imwrite(output_path.string(), image)) {
    std::cerr << "Failed to save image to " << output_path << std::endl;
    return 5;
  }

  std::cout << "Saved snapshot to " << output_path << std::endl;
  return 0;
}
