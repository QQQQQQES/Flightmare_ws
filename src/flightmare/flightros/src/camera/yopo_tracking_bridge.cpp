// ros
#include <cv_bridge/cv_bridge.h>
#include <geometry_msgs/PoseStamped.h>
#include <geometry_msgs/Twist.h>
#include <nav_msgs/Odometry.h>
#include <ros/ros.h>
#include <sensor_msgs/Image.h>
#include <std_msgs/String.h>

// flightlib
#include "flightlib/bridges/unity_bridge.hpp"
#include "flightlib/bridges/unity_message_types.hpp"
#include "flightlib/common/quad_state.hpp"
#include "flightlib/common/types.hpp"
#include "flightlib/objects/quadrotor.hpp"
#include "flightlib/objects/static_object.hpp"
#include "flightlib/sensors/rgb_camera.hpp"

#include <cmath>
#include <algorithm>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>

using namespace flightlib;

namespace {

Vector<3> makeVector(const std::vector<double>& values, const Vector<3>& fallback) {
  if (values.size() != 3) {
    return fallback;
  }
  return Vector<3>(values[0], values[1], values[2]);
}

class YopoTrackingBridge {
 public:
  YopoTrackingBridge(const ros::NodeHandle& nh, const ros::NodeHandle& pnh)
      : nh_(nh),
        pnh_(pnh) {
    std::cerr << "YOPO bridge: constructor begin" << std::endl;
    ROS_INFO("YOPO Flightmare tracking bridge: loading params");
    loadParams();

    std::cerr << "YOPO bridge: registering ROS pubs/subs" << std::endl;
    rgb_pub_ = nh_.advertise<sensor_msgs::Image>(rgb_topic_, 1);
    depth_pub_ = nh_.advertise<sensor_msgs::Image>(depth_topic_, 1);
    target_pub_ = nh_.advertise<geometry_msgs::PoseStamped>(target_topic_, 1);
    debug_pub_ = nh_.advertise<std_msgs::String>(debug_topic_, 1);
    odom_sub_ = nh_.subscribe(odom_topic_, 1, &YopoTrackingBridge::odomCallback, this);
    if (target_manual_control_) {
      target_cmd_vel_sub_ = nh_.subscribe(
          target_cmd_vel_topic_, 1, &YopoTrackingBridge::targetCmdVelCallback, this);
      ROS_INFO("YOPO Flightmare tracking bridge: manual target control enabled on %s",
               target_cmd_vel_topic_.c_str());
    }

    std::cerr << "YOPO bridge: setting up Flightmare objects" << std::endl;
    ROS_INFO("YOPO Flightmare tracking bridge: setting up objects");
    setupObjects();

    std::cerr << "YOPO bridge: creating UnityBridge" << std::endl;
    ROS_INFO("YOPO Flightmare tracking bridge: creating UnityBridge");
    unity_bridge_ = UnityBridge::getInstance();
    unity_bridge_->addStaticObject(person_);
    unity_bridge_->addQuadrotor(quad_);
    std::cerr << "YOPO bridge: connecting Unity scene_id=" << scene_id_ << std::endl;
    ROS_INFO("YOPO Flightmare tracking bridge: connecting Unity scene_id=%d", scene_id_);
    unity_ready_ = unity_bridge_->connectUnity(static_cast<SceneID>(scene_id_));
    if (!unity_ready_) {
      ROS_ERROR("Failed to connect Flightmare Unity scene_id=%d", scene_id_);
    } else {
      ROS_INFO("YOPO Flightmare tracking bridge: connected");
    }
    start_time_ = ros::Time::now();
  }

  void spin() {
    ros::Rate rate(render_rate_);
    while (ros::ok() && unity_ready_) {
      ros::spinOnce();
      publishFrame();
      rate.sleep();
    }
  }

 private:
  void loadParams() {
    pnh_.param("odom_topic", odom_topic_, std::string("/yopo_runtime_test/sim/odom"));
    pnh_.param("rgb_topic", rgb_topic_, std::string("/flightmare/yopo/rgb"));
    pnh_.param("depth_topic", depth_topic_, std::string("/flightmare/yopo/depth"));
    pnh_.param("target_topic", target_topic_, std::string("/flightmare/yopo/target_world"));
    pnh_.param("debug_topic", debug_topic_, std::string("/flightmare/yopo/debug"));
    pnh_.param("prefab_id", prefab_id_, std::string("person_real"));
    pnh_.param("scene_id", scene_id_, static_cast<int>(UnityScene::NATURE_MANUFACTURE));
    pnh_.param("width", width_, 160);
    pnh_.param("height", height_, 90);
    pnh_.param("fov_deg", fov_deg_, 90.0);
    pnh_.param("render_rate", render_rate_, 30.0);
    pnh_.param("target_yaw_deg", target_yaw_deg_, 0.0);
    pnh_.param("target_size_scale", target_size_scale_, 1.0);
    pnh_.param("target_speed_x", target_speed_x_, 0.0);
    pnh_.param("target_lateral_amplitude", target_lateral_amplitude_, 0.8);
    pnh_.param("target_lateral_frequency", target_lateral_frequency_, 0.25);
    pnh_.param("target_vertical_amplitude", target_vertical_amplitude_, 0.0);
    pnh_.param("target_vertical_frequency", target_vertical_frequency_, 0.1);
    pnh_.param("target_manual_control", target_manual_control_, false);
    pnh_.param("target_cmd_vel_topic", target_cmd_vel_topic_,
               std::string("/flightmare/yopo/target_cmd_vel"));
    pnh_.param("target_cmd_timeout", target_cmd_timeout_, 0.5);

    std::vector<double> target_initial{4.0, 0.0, 0.9};
    std::vector<double> target_size{1.0, 1.0, 1.0};
    std::vector<double> quad_size{0.01, 0.01, 0.01};
    std::vector<double> camera_position{0.0, 0.0, 0.1};
    std::vector<double> scene_origin{0.0, 0.0, 0.0};
    pnh_.param("target_initial", target_initial, target_initial);
    pnh_.param("target_size", target_size, target_size);
    pnh_.param("quad_size", quad_size, quad_size);
    pnh_.param("camera_position", camera_position, camera_position);
    pnh_.param("scene_origin", scene_origin, scene_origin);
    target_initial_ = makeVector(target_initial, Vector<3>(4.0, 0.0, 0.9));
    double target_x = target_initial_.x();
    double target_y = target_initial_.y();
    double target_z = target_initial_.z();
    pnh_.param("target_x", target_x, target_x);
    pnh_.param("target_y", target_y, target_y);
    pnh_.param("target_z", target_z, target_z);
    target_initial_ = Vector<3>(target_x, target_y, target_z);
    target_size_ = makeVector(target_size, Vector<3>(1.0, 1.0, 1.0));
    target_size_ *= static_cast<Scalar>(target_size_scale_);
    quad_size_ = makeVector(quad_size, Vector<3>(0.01, 0.01, 0.01));
    camera_position_ = makeVector(camera_position, Vector<3>(0.0, 0.0, 0.1));
    scene_origin_ = makeVector(scene_origin, Vector<3>(0.0, 0.0, 0.0));
    double scene_origin_x = scene_origin_.x();
    double scene_origin_y = scene_origin_.y();
    double scene_origin_z = scene_origin_.z();
    pnh_.param("scene_origin_x", scene_origin_x, scene_origin_x);
    pnh_.param("scene_origin_y", scene_origin_y, scene_origin_y);
    pnh_.param("scene_origin_z", scene_origin_z, scene_origin_z);
    scene_origin_ = Vector<3>(scene_origin_x, scene_origin_y, scene_origin_z);
    target_manual_position_ = target_initial_;
  }

  void setupObjects() {
    quad_ = std::make_shared<Quadrotor>();
    quad_->setSize(quad_size_);
    quad_state_.setZero();
    quad_state_.x[QS::POSX] = scene_origin_.x();
    quad_state_.x[QS::POSY] = scene_origin_.y();
    quad_state_.x[QS::POSZ] = scene_origin_.z() + 2.0;
    quad_->setState(quad_state_);

    rgb_camera_ = std::make_shared<RGBCamera>();
    Matrix<3, 3> R_BC =
        (AngleAxis(-90.0 * M_PI / 180.0, Vector<3>::UnitZ()) *
         AngleAxis(0.0, Vector<3>::UnitY()) *
         AngleAxis(0.0, Vector<3>::UnitX()))
            .toRotationMatrix();
    rgb_camera_->setFOV(static_cast<Scalar>(fov_deg_));
    rgb_camera_->setWidth(width_);
    rgb_camera_->setHeight(height_);
    rgb_camera_->setRelPose(camera_position_, R_BC);
    rgb_camera_->setPostProcesscing(std::vector<bool>{true, false, false});
    quad_->addRGBCamera(rgb_camera_);

    person_ = std::make_shared<StaticObject>("yopo_target_person", prefab_id_);
    person_->setPosition(target_initial_ + scene_origin_);
    Quaternion target_q(AngleAxis(static_cast<Scalar>(target_yaw_deg_ * M_PI / 180.0),
                                  Vector<3>::UnitZ()));
    person_->setQuaternion(target_q);
    person_->setSize(target_size_);
  }

  void odomCallback(const nav_msgs::Odometry::ConstPtr& msg) {
    quad_state_.x[QS::POSX] = static_cast<Scalar>(msg->pose.pose.position.x) + scene_origin_.x();
    quad_state_.x[QS::POSY] = static_cast<Scalar>(msg->pose.pose.position.y) + scene_origin_.y();
    quad_state_.x[QS::POSZ] = static_cast<Scalar>(msg->pose.pose.position.z) + scene_origin_.z();
    quad_state_.x[QS::ATTW] = static_cast<Scalar>(msg->pose.pose.orientation.w);
    quad_state_.x[QS::ATTX] = static_cast<Scalar>(msg->pose.pose.orientation.x);
    quad_state_.x[QS::ATTY] = static_cast<Scalar>(msg->pose.pose.orientation.y);
    quad_state_.x[QS::ATTZ] = static_cast<Scalar>(msg->pose.pose.orientation.z);
    quad_->setState(quad_state_);
    odom_received_ = true;
  }

  void targetCmdVelCallback(const geometry_msgs::Twist::ConstPtr& msg) {
    target_cmd_vel_.x() = static_cast<Scalar>(msg->linear.x);
    target_cmd_vel_.y() = static_cast<Scalar>(msg->linear.y);
    target_cmd_vel_.z() = static_cast<Scalar>(msg->linear.z);
    last_target_cmd_time_ = ros::Time::now();
    target_cmd_received_ = true;
  }

  Vector<3> currentTargetLocal(const ros::Time& stamp) {
    if (target_manual_control_) {
      if (last_target_update_time_.isZero()) {
        last_target_update_time_ = stamp;
      }
      const double dt = std::max(0.0, (stamp - last_target_update_time_).toSec());
      last_target_update_time_ = stamp;
      const bool cmd_fresh =
          target_cmd_received_ &&
          ((stamp - last_target_cmd_time_).toSec() <= target_cmd_timeout_);
      if (cmd_fresh) {
        target_manual_position_ += target_cmd_vel_ * static_cast<Scalar>(dt);
      }
      return target_manual_position_;
    }

    const double t = (stamp - start_time_).toSec();
    Vector<3> target = target_initial_;
    target.x() += static_cast<Scalar>(target_speed_x_ * t);
    target.y() += static_cast<Scalar>(target_lateral_amplitude_ *
                                      std::sin(2.0 * M_PI * target_lateral_frequency_ * t));
    target.z() += static_cast<Scalar>(target_vertical_amplitude_ *
                                      std::sin(2.0 * M_PI * target_vertical_frequency_ * t));
    return target;
  }

  void publishFrame() {
    const ros::Time stamp = ros::Time::now();
    const Vector<3> target_local = currentTargetLocal(stamp);
    const Vector<3> target_scene = target_local + scene_origin_;
    person_->setPosition(target_scene);
    if (!odom_received_) {
      quad_->setState(quad_state_);
    }

    unity_bridge_->getRender(frame_id_);
    if (!unity_bridge_->handleOutput()) {
      ROS_WARN_THROTTLE(1.0, "Flightmare Unity output handling failed");
      return;
    }

    cv::Mat image;
    std_msgs::Header header;
    header.stamp = stamp;
    header.frame_id = "flightmare_camera";

    if (rgb_camera_->getRGBImage(image) && !image.empty()) {
      rgb_pub_.publish(cv_bridge::CvImage(header, "bgr8", image).toImageMsg());
    }

    if (rgb_camera_->getDepthMap(image) && !image.empty()) {
      depth_pub_.publish(cv_bridge::CvImage(header, "32FC1", image).toImageMsg());
    }

    geometry_msgs::PoseStamped target_msg;
    target_msg.header.stamp = stamp;
    target_msg.header.frame_id = "world";
    target_msg.pose.position.x = target_local.x();
    target_msg.pose.position.y = target_local.y();
    target_msg.pose.position.z = target_local.z();
    target_msg.pose.orientation.w = 1.0;
    target_pub_.publish(target_msg);

    std_msgs::String debug_msg;
    std::ostringstream oss;
    oss << "{\"frame\":" << frame_id_ << ",\"odom_received\":"
        << (odom_received_ ? "true" : "false") << ",\"target_world\":["
        << target_local.x() << "," << target_local.y() << "," << target_local.z()
        << "],\"target_scene\":["
        << target_scene.x() << "," << target_scene.y() << "," << target_scene.z()
        << "],\"scene_origin\":["
        << scene_origin_.x() << "," << scene_origin_.y() << "," << scene_origin_.z()
        << "],\"target_yaw_deg\":" << target_yaw_deg_
        << ",\"target_size_scale\":" << target_size_scale_
        << ",\"target_manual_control\":" << (target_manual_control_ ? "true" : "false")
        << ",\"target_cmd_vel\":["
        << target_cmd_vel_.x() << "," << target_cmd_vel_.y() << "," << target_cmd_vel_.z()
        << "]"
        << "}";
    debug_msg.data = oss.str();
    debug_pub_.publish(debug_msg);

    ++frame_id_;
  }

  ros::NodeHandle nh_;
  ros::NodeHandle pnh_;
  ros::Publisher rgb_pub_;
  ros::Publisher depth_pub_;
  ros::Publisher target_pub_;
  ros::Publisher debug_pub_;
  ros::Subscriber odom_sub_;
  ros::Subscriber target_cmd_vel_sub_;

  std::shared_ptr<UnityBridge> unity_bridge_;
  std::shared_ptr<Quadrotor> quad_;
  std::shared_ptr<RGBCamera> rgb_camera_;
  std::shared_ptr<StaticObject> person_;
  QuadState quad_state_;

  std::string odom_topic_;
  std::string rgb_topic_;
  std::string depth_topic_;
  std::string target_topic_;
  std::string debug_topic_;
  std::string prefab_id_;
  int scene_id_{UnityScene::NATURE_MANUFACTURE};
  int width_{160};
  int height_{90};
  double fov_deg_{90.0};
  double render_rate_{30.0};
  double target_yaw_deg_{0.0};
  double target_size_scale_{1.0};
  double target_speed_x_{0.0};
  double target_lateral_amplitude_{0.8};
  double target_lateral_frequency_{0.25};
  double target_vertical_amplitude_{0.0};
  double target_vertical_frequency_{0.1};
  bool target_manual_control_{false};
  std::string target_cmd_vel_topic_{"/flightmare/yopo/target_cmd_vel"};
  double target_cmd_timeout_{0.5};
  Vector<3> target_initial_{4.0, 0.0, 0.9};
  Vector<3> target_manual_position_{4.0, 0.0, 0.9};
  Vector<3> target_cmd_vel_{0.0, 0.0, 0.0};
  Vector<3> target_size_{1.0, 1.0, 1.0};
  Vector<3> quad_size_{0.01, 0.01, 0.01};
  Vector<3> camera_position_{0.0, 0.0, 0.1};
  Vector<3> scene_origin_{0.0, 0.0, 0.0};
  bool unity_ready_{false};
  bool odom_received_{false};
  bool target_cmd_received_{false};
  FrameID frame_id_{0};
  ros::Time start_time_;
  ros::Time last_target_update_time_;
  ros::Time last_target_cmd_time_;
};

}  // namespace

int main(int argc, char* argv[]) {
  ros::init(argc, argv, "yopo_tracking_bridge");
  ros::NodeHandle nh("");
  ros::NodeHandle pnh("~");
  YopoTrackingBridge bridge(nh, pnh);
  bridge.spin();
  return 0;
}
