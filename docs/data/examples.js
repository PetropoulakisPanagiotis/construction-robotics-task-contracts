/* Set config.workbench_url to the deployed Render GUI URL; paper/video links are optional. */
window.TASK_CONTRACTS_DATA = {
  "config": {
    "project": "Construction Robotics Task Contracts",
    "repository": "https://github.com/PetropoulakisPanagiotis/construction-robotics-task-contracts/",
    "paper_url": "",
    "video_url": "",
    "workbench_url": "https://construction-robotics-workbench.onrender.com/"
  },
  "contracts": [
    {
      "id": "profile_base",
      "group": "robot",
      "title": "Robot Profile · mobile base",
      "kicker": "ROBOT PROFILE",
      "description": "Declared hardware, physical properties, sensors and carrier configuration. Unknown specifications remain explicit.",
      "tag": "Profile",
      "filename": "husky_base_01_profile.json",
      "path": "examples/robot_profiles/husky_base_01_profile.json",
      "code": "{\n  \"schema_version\": \"1.12\",\n  \"robot_id\": \"husky_base_01\",\n  \"profile_revision\": \"config_10_remove_observed_carrier\",\n  \"identity\": {\n    \"robot_type\": \"mobile_robot\",\n    \"manufacturer\": \"Clearpath Robotics\",\n    \"model\": \"Husky UGV\"\n  },\n  \"subsystems\": {\n    \"base\": {\n      \"type\": \"mobile_base\",\n      \"drive_type\": \"skid_steer\",\n      \"mobility\": {\n        \"supported_terrain_types\": [\n          \"flat_floor\",\n          \"uneven_terrain\"\n        ],\n        \"unsupported_terrain_types\": [\n          \"stairs\"\n        ]\n      }\n    }\n  }\n}"
    },
    {
      "id": "profile_mobile",
      "group": "robot",
      "title": "Robot Profile · mobile manipulator",
      "kicker": "ROBOT PROFILE",
      "description": "An illustrative Husky + manipulator configuration; installed hardware and limits must be verified for deployment.",
      "tag": "Manipulator",
      "filename": "husky_01_profile.json",
      "path": "examples/robot_profiles/husky_01_profile.json",
      "code": "{\n  \"schema_version\": \"1.12\",\n  \"robot_id\": \"husky_01\",\n  \"profile_revision\": \"config_10_remove_observed_carrier\",\n  \"identity\": {\n    \"robot_type\": \"mobile_manipulator\",\n    \"manufacturer\": \"Clearpath Robotics\",\n    \"model\": \"Husky UGV\"\n  },\n  \"subsystems\": {\n    \"base\": {\n      \"type\": \"mobile_base\",\n      \"drive_type\": \"skid_steer\"\n    },\n    \"manipulator\": {\n      \"type\": \"robotic_manipulator\",\n      \"manipulator_id\": \"arm_01\",\n      \"degrees_of_freedom\": 6,\n      \"limits\": {\n        \"max_payload_mass_kg\": null,\n        \"max_reach_m\": null\n      }\n    }\n  }\n}"
    },
    {
      "id": "capabilities",
      "group": "robot",
      "title": "Robot Capabilities",
      "kicker": "CAPABILITIES",
      "description": "Declared functions and potential evidence providers, separate from physical hardware suitability.",
      "tag": "Functions",
      "filename": "husky_01_capabilities.json",
      "path": "examples/capabilities/husky_01_capabilities.json",
      "code": "{\n  \"schema_version\": \"1.11\",\n  \"robot_id\": \"husky_01\",\n  \"capability_revision\": \"cap_cfg_12_inspection_sources\",\n  \"capability_profiles\": {\n    \"navigation\": {\n      \"requires_capabilities\": [\n        \"localization\"\n      ]\n    },\n    \"inspection\": {}\n  }\n}"
    },
    {
      "id": "state",
      "group": "robot",
      "title": "Robot State",
      "kicker": "ROBOT STATE",
      "description": "Robot condition and reserved task/run in current_execution; START acknowledgments live in Feedback.",
      "tag": "State",
      "filename": "robot_state.husky_task_ready.example.json",
      "path": "examples/robot_states/robot_state.husky_task_ready.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"robot_id\": \"husky_01\",\n  \"profile_revision\": \"config_02\",\n  \"operational_state\": \"READY\",\n  \"current_execution\": {\n    \"task_id\": \"nav_demo_001\",\n    \"task_revision\": 4,\n    \"execution_id\": \"exec_navigation_001\",\n    \"status\": \"READY\"\n  }\n}"
    },
    {
      "id": "zones",
      "group": "robot",
      "title": "Semantic Zones",
      "kicker": "SEMANTIC ZONES",
      "description": "Topology, geometry reference and allowed operations for construction spaces.",
      "tag": "Zones",
      "filename": "semantic_zones.json",
      "path": "examples/semantic_zones/semantic_zones.json",
      "code": "{\n  \"schema_version\": \"5.3-draft\",\n  \"revision\": 7,\n  \"zones\": {\n    \"MATERIAL_ZONE_W12\": {\n      \"allowed_operations\": [\n        \"unloading\",\n        \"inspection\"\n      ],\n      \"topology_ref\": \"LAB_ROOM\",\n      \"geometry_frame_id\": \"lab_f0_map\",\n      \"geometry_resource_ref\": {\n        \"resource_type\": \"environment_resource\",\n        \"resource_id\": \"ENV_LAB\",\n        \"resource_revision\": 1,\n        \"asset_id\": \"occupancy_2d\",\n        \"frame_id\": \"lab_f0_map\"\n      }\n    }\n  }\n}"
    },
    {
      "id": "environment",
      "group": "robot",
      "title": "Environment Resources",
      "kicker": "ENVIRONMENT",
      "description": "Map asset metadata and revisions; the map itself is a separate artifact.",
      "tag": "Map assets",
      "filename": "env_lab.json",
      "path": "examples/environment_resources/env_lab.json",
      "code": "{\n  \"schema_version\": \"1.0\",\n  \"environment_id\": \"ENV_LAB\",\n  \"revision\": 1,\n  \"assets\": {\n    \"occupancy_2d\": {\n      \"type\": \"2d_occupancy_grid\",\n      \"uri\": \"assets/maps/lab/map.yaml\",\n      \"frame_id\": \"lab_f0_map\",\n      \"notes\": \"Synthetic Nav2-style occupancy grid. Its YAML file references the map.png image. Not a measured Husky map.\"\n    },\n    \"pointcloud_3d\": {\n      \"type\": \"3d_pointcloud\",\n      \"uri\": \"assets/maps/lab/map.pcd\",\n      \"frame_id\": \"lab_f0_map\",\n      \"notes\": \"Synthetic PCD points. The declared frame is illustrative; registration/localization must be verified independently.\"\n    },\n    \"semantic_segmentation\": {\n      \"type\": \"semantic_segmentation\",\n      \"uri\": \"assets/maps/lab/semantic.png\",\n      \"notes\": \"Synthetic semantic raster on the occupancy image pixel grid; not a safety or operational-permission mask.\"\n    },\n    \"semantic_labels\": {\n      \"type\": \"semantic_label_legend\",\n      \"uri\": \"assets/maps/lab/semantic_labels.json\",\n      \"notes\": \"Human-readable semantic color legend and its example raster alignment metadata.\"\n    },\n    \"scene_graph\": {\n      \"type\": \"scene_graph\",\n      \"uri\": \"assets/maps/lab/scene_graph.json\",\n      \"notes\": \"Synthetic zone relation graph; not a verified traversability or navigation graph.\"\n    },\n    \"semantic_pixel_summary\": {\n      \"type\": \"semantic_pixel_summary\",\n      \"uri\": \"assets/maps/lab/semantic_pixel_summary.json\",\n      \"derived_from_refs\": [\n        \"semantic_segmentation\",\n        \"semantic_labels\"\n      ],\n      \"notes\": \"Illustrative pixel counts computed directly from semantic.png and semantic_labels.json; it is not a new map or a verification result.\"\n    }\n  }\n}"
    },
    {
      "id": "registration",
      "group": "robot",
      "title": "Spatial Registration",
      "kicker": "SPATIAL REGISTRATION",
      "description": "Declared relationship between BIM and navigation frames, including its verification status.",
      "tag": "Frames",
      "filename": "REG_LAB_BIM_TO_F0.example.json",
      "path": "examples/spatial_registrations/REG_LAB_BIM_TO_F0.example.json",
      "code": "{\n  \"schema_version\": \"1.0\",\n  \"registration_id\": \"REG_LAB_BIM_TO_F0\",\n  \"revision\": 1,\n  \"source\": {\n    \"resource_type\": \"bim_model\",\n    \"resource_id\": \"LAB_BIM\",\n    \"resource_revision\": \"LAB_BIM_REV_01\",\n    \"frame_id\": \"bim_world\"\n  },\n  \"target\": {\n    \"resource_type\": \"environment_resource\",\n    \"resource_id\": \"ENV_LAB\",\n    \"resource_revision\": 1,\n    \"asset_id\": \"occupancy_2d\",\n    \"frame_id\": \"lab_f0_map\"\n  },\n  \"verification\": {\n    \"status\": \"PROPOSED\",\n    \"method\": \"illustrative_placeholder_not_measured\",\n    \"evidence_refs\": []\n  }\n}"
    },
    {
      "id": "nav",
      "group": "tasks",
      "title": "Navigation",
      "kicker": "NAVIGATION TASK",
      "description": "Goal pose with optional destination zone and explicit verification references.",
      "tag": "Navigation",
      "filename": "navigation.example.json",
      "path": "examples/tasks/navigation.example.json",
      "code": "{\n  \"schema_version\": \"1.8\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"task_type\": \"navigation\",\n  \"robot_id\": \"husky_01\",\n  \"goal_pose\": {\n    \"frame_id\": \"lab_f0_map\",\n    \"position\": {\n      \"x\": 8.4,\n      \"y\": 0.0,\n      \"z\": 0.0\n    },\n    \"orientation\": {\n      \"x\": 0,\n      \"y\": 0,\n      \"z\": 0,\n      \"w\": 1\n    },\n    \"navigation_verification_rule_id\": \"navigation_goal_example\"\n  },\n  \"verification_policy_ref\": {\n    \"policy_id\": \"policy_nav_demo_001\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "inspect_lidar",
      "group": "tasks",
      "title": "Inspection · LiDAR",
      "kicker": "INSPECTION TASK",
      "description": "Navigate to a robot goal and request a five-second point-cloud capture.",
      "tag": "LiDAR",
      "filename": "inspection.lidar_goal.example.json",
      "path": "examples/tasks/inspection.lidar_goal.example.json",
      "code": "{\n  \"task_id\": \"inspect_lidar_goal_demo\",\n  \"task_type\": \"inspection\",\n  \"robot_id\": \"husky_01\",\n  \"target_zone_ref\": \"MATERIAL_ZONE_W12\",\n  \"acquisition\": {\n    \"mode\": \"at_robot_goal\",\n    \"robot_goal_pose\": {\n      \"frame_id\": \"lab_f0_map\",\n      \"position\": {\n        \"x\": 4,\n        \"y\": 2,\n        \"z\": 0\n      },\n      \"orientation\": {\n        \"x\": 0,\n        \"y\": 0,\n        \"z\": 0,\n        \"w\": 1\n      },\n      \"navigation_verification_rule_id\": \"navigation_goal_example\"\n    },\n    \"sensor_requests\": [\n      {\n        \"sensor_ref\": \"primary_lidar\",\n        \"data_type\": \"point_cloud\",\n        \"capture_duration_s\": 5.0,\n        \"request_id\": \"capture_primary_lidar_point_cloud_01\",\n        \"verification_rule_id\": \"inspection_evidence_example\"\n      }\n    ]\n  }\n}"
    },
    {
      "id": "inspect_vlm",
      "group": "tasks",
      "title": "Inspection · VLM",
      "kicker": "INSPECTION TASK",
      "description": "At-current-pose inspection via an analysis request bound to a declared processing source.",
      "tag": "VLM",
      "filename": "inspection.vlm_only.example.json",
      "path": "examples/tasks/inspection.vlm_only.example.json",
      "code": "{\n  \"task_id\": \"inspect_vlm_only_demo_001\",\n  \"task_type\": \"inspection\",\n  \"robot_id\": \"husky_01\",\n  \"acquisition\": {\n    \"mode\": \"at_current_pose\"\n  },\n  \"analysis_requests\": [\n    {\n      \"request_id\": \"answer_cargo_question\",\n      \"source_ref\": \"cargo_vlm\",\n      \"question\": \"What objects are visible on the Husky platform?\",\n      \"verification_rule_id\": \"inspection_evidence_example\"\n    }\n  ],\n  \"verification_policy_ref\": {\n    \"policy_id\": \"policy_inspect_vlm_only_demo\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "transport",
      "group": "tasks",
      "title": "Material Transport",
      "kicker": "TRANSPORT TASK",
      "description": "Source and destination zones, load handling, payload units, carrier and retention intent.",
      "tag": "Transport",
      "filename": "transport.example.json",
      "path": "examples/tasks/transport.example.json",
      "code": "{\n  \"task_id\": \"transport_demo_001\",\n  \"task_type\": \"transport\",\n  \"robot_id\": \"husky_01\",\n  \"load_handling_mode\": \"human_assisted\",\n  \"destination_receipt_required\": true,\n  \"source\": {\n    \"zone_ref\": \"MATERIAL_ZONE_00\"\n  },\n  \"destination\": {\n    \"zone_ref\": \"MATERIAL_ZONE_W12\"\n  },\n  \"payload\": {\n    \"payload_id\": \"bricks_001\",\n    \"carrier_ref\": \"husky_flat_platform_v1\",\n    \"load_units\": [\n      {\n        \"load_unit_id\": \"bricks_unit_01\",\n        \"category\": \"material\",\n        \"type\": \"brick\",\n        \"quantity\": 2,\n        \"color\": \"red\",\n        \"verification_rule_id\": \"transport_destination_receipt_example\"\n      }\n    ],\n    \"total_mass_kg\": null,\n    \"retention\": {\n      \"method\": \"straps\",\n      \"description\": \"Declared strap plan; not verified by appearance\",\n      \"confirmation_required\": true\n    }\n  }\n}"
    },
    {
      "id": "composite",
      "group": "tasks",
      "title": "Composite Task",
      "kicker": "COMPOSITE TASK",
      "description": "References child tasks by revision and encodes execution dependencies.",
      "tag": "Composite",
      "filename": "composite.inspect_and_deliver.example.json",
      "path": "examples/tasks/composite.inspect_and_deliver.example.json",
      "code": "{\n  \"task_id\": \"inspect_and_deliver_demo_001\",\n  \"task_type\": \"composite\",\n  \"robot_id\": \"husky_01\",\n  \"steps\": [\n    {\n      \"step_id\": \"inspect_material\",\n      \"task_ref\": {\n        \"task_id\": \"inspect_demo_001\",\n        \"task_revision\": 4\n      },\n      \"depends_on\": []\n    },\n    {\n      \"step_id\": \"deliver_material\",\n      \"task_ref\": {\n        \"task_id\": \"transport_demo_001\",\n        \"task_revision\": 4\n      },\n      \"depends_on\": [\n        \"inspect_material\"\n      ]\n    }\n  ]\n}"
    },
    {
      "id": "command",
      "group": "execution",
      "title": "Execution Command",
      "kicker": "COMMAND",
      "description": "START, PAUSE, RESUME and CANCEL control execution state; the task carries the intent.",
      "tag": "Command",
      "filename": "start.example.json",
      "path": "examples/commands/start.example.json",
      "code": "{\n  \"schema_version\": \"1.2\",\n  \"command_id\": \"cmd_start_nav_001\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"robot_id\": \"husky_01\",\n  \"execution_id\": \"exec_navigation_001\",\n  \"action\": \"START\",\n  \"expected_state\": \"READY\",\n  \"issued_at\": \"2026-10-29T17:00:00Z\"\n}"
    },
    {
      "id": "feedback",
      "group": "execution",
      "title": "Task Feedback",
      "kicker": "FEEDBACK",
      "description": "Stage progress is separate from command acknowledgment and execution-state history.",
      "tag": "Feedback",
      "filename": "event.navigation.example.json",
      "path": "examples/feedback/event.navigation.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"execution_id\": \"exec_navigation_001\",\n  \"robot_id\": \"husky_01\",\n  \"event_id\": \"nav_progress_001\",\n  \"event_at\": \"2026-10-29T17:00:45Z\",\n  \"event_type\": \"stage\",\n  \"stage\": \"navigating\",\n  \"stage_state\": \"RUNNING\",\n  \"message\": \"navigating running\",\n  \"data\": {\n    \"goal_error\": {\n      \"position_error_m\": 0.12,\n      \"orientation_error_rad\": 0.05,\n      \"position_error_xyz_m\": {\n        \"x\": 0.1,\n        \"y\": -0.066,\n        \"z\": 0.0\n      },\n      \"orientation_error_xyz_rad\": {\n        \"x\": 0.01,\n        \"y\": -0.02,\n        \"z\": 0.0447\n      },\n      \"error_frame_id\": \"lab_f0_map\",\n      \"observed_at\": \"2026-10-29T17:00:44Z\"\n    }\n  }\n}"
    },
    {
      "id": "evidence",
      "group": "execution",
      "title": "Evidence Record",
      "kicker": "EVIDENCE",
      "description": "Observed physical data tied to task revision and execution identity.",
      "tag": "Evidence",
      "filename": "navigation.evidence_record.example.json",
      "path": "examples/feedback/navigation.evidence_record.example.json",
      "code": "{\n  \"event_id\": \"pose_at_navigation_arrival_01\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"execution_id\": \"exec_navigation_001\",\n  \"captured_at\": \"2026-10-29T17:02:29Z\",\n  \"event_type\": \"pose\",\n  \"pose\": {\n    \"frame_id\": \"lab_f0_map\",\n    \"position\": {\n      \"x\": 8.4,\n      \"y\": 0,\n      \"z\": 0\n    },\n    \"orientation\": {\n      \"x\": 0,\n      \"y\": 0,\n      \"z\": 0,\n      \"w\": 1\n    }\n  }\n}"
    },
    {
      "id": "profile_crane",
      "group": "robot",
      "title": "Robot Profile · tower crane",
      "kicker": "CRANE PROFILE",
      "description": "Three declared position-command axes; unknown load limits; no trajectory interface.",
      "tag": "Crane",
      "filename": "crane_sim_01_profile.json",
      "path": "examples/robot_profiles/crane_sim_01_profile.json",
      "code": "{\n  \"schema_version\": \"1.13\",\n  \"robot_id\": \"crane_sim_01\",\n  \"subsystems\": {\n    \"crane\": {\n      \"type\": \"tower_crane\",\n      \"crane_id\": \"crane_subsystem_01\",\n      \"model_kind\": \"three_actuated_axes_without_explicit_swing_joints\",\n      \"frames\": {\n        \"base_frame_id\": \"base_link\",\n        \"hook_frame_id\": \"hook_link\"\n      },\n      \"joint_definitions\": [\n        {\n          \"joint_name\": \"slewing_joint\",\n          \"joint_type\": \"REVOLUTE\",\n          \"role\": \"slewing\",\n          \"actuation\": \"ACTUATED\",\n          \"command_interface\": \"position\",\n          \"position_unit\": \"RAD\"\n        },\n        {\n          \"joint_name\": \"trolley_joint\",\n          \"joint_type\": \"PRISMATIC\",\n          \"role\": \"trolley_travel\",\n          \"actuation\": \"ACTUATED\",\n          \"command_interface\": \"position\",\n          \"position_unit\": \"M\"\n        },\n        {\n          \"joint_name\": \"hook_joint\",\n          \"joint_type\": \"PRISMATIC\",\n          \"role\": \"hoisting\",\n          \"actuation\": \"ACTUATED\",\n          \"command_interface\": \"position\",\n          \"position_unit\": \"M\"\n        }\n      ],\n      \"lifting_limits\": {\n        \"max_total_suspended_mass_kg\": null,\n        \"max_swing_angle_rad\": null,\n        \"max_hook_speed_mps\": null\n      }\n    }\n  }\n}"
    },
    {
      "id": "capability_lifting",
      "group": "robot",
      "title": "Robot Capabilities · lifting",
      "kicker": "LIFTING CAPABILITY",
      "description": "Only verified motion modes may be advertised. Example declares joint-position intent; Cartesian capability remains unverified.",
      "tag": "Lifting",
      "filename": "crane_sim_01_capabilities.json",
      "path": "examples/capabilities/crane_sim_01_capabilities.json",
      "code": "{\n  \"schema_version\": \"1.12\",\n  \"robot_id\": \"crane_sim_01\",\n  \"capability_profiles\": {\n    \"lifting\": {\n      \"description\": \"Illustrative lifting capability for a crane with three position-command interfaces; neither autonomous pickup nor a pose planner is verified.\",\n      \"crane_ref\": \"crane_subsystem_01\",\n      \"lifting_interface_ref\": \"hook_01\",\n      \"supported_operations\": [\n        \"slewing\",\n        \"trolley_travel\",\n        \"hoisting\",\n        \"lowering\"\n      ],\n      \"supported_motion_modes\": [\n        \"joint_position\",\n        \"joint_positions\"\n      ],\n      \"load_handling_modes\": [\n        \"human_assisted\"\n      ],\n      \"max_suspended_mass_kg\": null,\n      \"verification_support\": {\n        \"evidence_providers\": [\n          {\n            \"provider_id\": \"lift_operator_review\",\n            \"method\": \"human_attestation\",\n            \"description\": \"Proposed human verification source; external actor authorization and trusted evidence required.\",\n            \"supported_checks\": [\n              \"load_identity\",\n              \"mass_and_capacity_compatible\",\n              \"rigging_confirmed\",\n              \"load_at_destination\",\n              \"load_supported_and_released\"\n            ]\n          },\n          {\n            \"provider_id\": \"crane_motion_assessment\",\n            \"method\": \"state_motion_check\",\n            \"description\": \"Candidate local crane state monitor only; not implemented in this package.\",\n            \"supported_checks\": [\n              \"transfer_within_limits\"\n            ]\n          }\n        ]\n      }\n    }\n  }\n}"
    },
    {
      "id": "state_crane",
      "group": "robot",
      "title": "Robot State · crane",
      "kicker": "CRANE STATE",
      "description": "Crane-specific subsystem observations; missing telemetry remains UNKNOWN.",
      "tag": "State",
      "filename": "crane_sim_01_state.json",
      "path": "examples/robot_states/crane_sim_01_state.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"robot_id\": \"crane_sim_01\",\n  \"subsystems\": {\n    \"cranes\": [\n      {\n        \"crane_id\": \"crane_subsystem_01\",\n        \"motion_state\": \"UNKNOWN\",\n        \"joint_state_status\": \"UNKNOWN\",\n        \"control_state\": \"UNKNOWN\",\n        \"hook_occupancy\": \"UNKNOWN\",\n        \"attached_load_unit_id\": null,\n        \"load_swing_status\": \"UNKNOWN\"\n      }\n    ]\n  },\n  \"profile_revision\": \"crane_profile_revision_fixture\"\n}"
    },
    {
      "id": "task_lifting_joints",
      "group": "tasks",
      "title": "Lifting · joint positions",
      "kicker": "LIFTING TASK",
      "description": "One lifting intent with joint-position goals; planning and actuator commands remain local.",
      "tag": "Joint goal",
      "filename": "lifting.joint_positions.example.json",
      "path": "examples/tasks/lifting.joint_positions.example.json",
      "code": "{\n  \"schema_version\": \"1.10\",\n  \"task_id\": \"lift_demo_001\",\n  \"task_revision\": 1,\n  \"task_type\": \"lifting\",\n  \"robot_id\": \"crane_sim_01\",\n  \"lifting\": {\n    \"required_capability\": \"lifting\",\n    \"crane_ref\": \"crane_subsystem_01\",\n    \"lifting_interface_ref\": \"hook_01\",\n    \"rigging_confirmation_required\": true,\n    \"motion_target\": {\n      \"target_type\": \"joint_positions\",\n      \"joints\": [\n        {\n          \"joint_name\": \"slewing_joint\",\n          \"position\": 0.523599,\n          \"position_unit\": \"RAD\"\n        },\n        {\n          \"joint_name\": \"trolley_joint\",\n          \"position\": 1.5,\n          \"position_unit\": \"M\"\n        },\n        {\n          \"joint_name\": \"hook_joint\",\n          \"position\": 0.6,\n          \"position_unit\": \"M\"\n        }\n      ]\n    },\n    \"motion_constraints\": {\n      \"clearance_margin_m\": null,\n      \"maximum_swing_angle_rad\": null\n    }\n  },\n  \"verification_policy_ref\": {\n    \"policy_id\": \"lifting_policy_review_01\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "task_lifting_single",
      "group": "tasks",
      "title": "Lifting · single joint",
      "kicker": "LIFTING TASK",
      "description": "Single joint-position target for a locally admitted crane execution request.",
      "tag": "Single joint",
      "filename": "lifting.single_joint.example.json",
      "path": "examples/tasks/lifting.single_joint.example.json",
      "code": "{\n  \"schema_version\": \"1.10\",\n  \"task_id\": \"lift_demo_single_joint_001\",\n  \"task_revision\": 1,\n  \"task_type\": \"lifting\",\n  \"robot_id\": \"crane_sim_01\",\n  \"lifting\": {\n    \"required_capability\": \"lifting\",\n    \"crane_ref\": \"crane_subsystem_01\",\n    \"lifting_interface_ref\": \"hook_01\",\n    \"rigging_confirmation_required\": true,\n    \"motion_target\": {\n      \"target_type\": \"joint_position\",\n      \"joint\": {\n        \"joint_name\": \"slewing_joint\",\n        \"position\": 0.4,\n        \"position_unit\": \"RAD\"\n      }\n    },\n    \"motion_constraints\": {\n      \"clearance_margin_m\": null,\n      \"maximum_swing_angle_rad\": null\n    }\n  },\n  \"verification_policy_ref\": {\n    \"policy_id\": \"lifting_policy_review_01\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "task_lifting_load_pose",
      "group": "tasks",
      "title": "Lifting · Cartesian load pose",
      "kicker": "LIFTING TASK",
      "description": "Target load pose; structural example only until frame registration and Cartesian planner capability are verified.",
      "tag": "XYZ load",
      "filename": "lifting.cartesian.example.json",
      "path": "examples/tasks/lifting.cartesian.example.json",
      "code": "{\n  \"schema_version\": \"1.10\",\n  \"task_id\": \"lift_demo_xyz_001\",\n  \"task_revision\": 1,\n  \"task_type\": \"lifting\",\n  \"robot_id\": \"crane_sim_01\",\n  \"lifting\": {\n    \"required_capability\": \"lifting\",\n    \"crane_ref\": \"crane_subsystem_01\",\n    \"lifting_interface_ref\": \"hook_01\",\n    \"rigging_confirmation_required\": true,\n    \"motion_target\": {\n      \"target_type\": \"cartesian_load_pose\",\n      \"pose\": {\n        \"frame_id\": \"unregistered_crane_example_frame\",\n        \"position\": {\n          \"x\": 3.0,\n          \"y\": 2.0,\n          \"z\": 0.2\n        },\n        \"orientation\": {\n          \"x\": 0.0,\n          \"y\": 0.0,\n          \"z\": 0.0,\n          \"w\": 1.0\n        }\n      }\n    },\n    \"motion_constraints\": {\n      \"clearance_margin_m\": null,\n      \"maximum_swing_angle_rad\": null\n    }\n  },\n  \"verification_policy_ref\": {\n    \"policy_id\": \"lifting_policy_review_01\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "task_lifting_hook_pose",
      "group": "tasks",
      "title": "Lifting · Cartesian hook pose",
      "kicker": "LIFTING TASK",
      "description": "Hook target in a registered frame, distinct from proof of load delivery.",
      "tag": "XYZ hook",
      "filename": "lifting.hook_pose.example.json",
      "path": "examples/tasks/lifting.hook_pose.example.json",
      "code": "{\n  \"schema_version\": \"1.10\",\n  \"task_id\": \"lift_demo_hook_pose_001\",\n  \"task_revision\": 1,\n  \"task_type\": \"lifting\",\n  \"robot_id\": \"crane_sim_01\",\n  \"lifting\": {\n    \"required_capability\": \"lifting\",\n    \"crane_ref\": \"crane_subsystem_01\",\n    \"lifting_interface_ref\": \"hook_01\",\n    \"rigging_confirmation_required\": true,\n    \"motion_target\": {\n      \"target_type\": \"cartesian_hook_pose\",\n      \"pose\": {\n        \"frame_id\": \"unregistered_crane_example_frame\",\n        \"position\": {\n          \"x\": 3.0,\n          \"y\": 2.0,\n          \"z\": 0.2\n        },\n        \"orientation\": {\n          \"x\": 0.0,\n          \"y\": 0.0,\n          \"z\": 0.0,\n          \"w\": 1.0\n        }\n      }\n    },\n    \"motion_constraints\": {\n      \"clearance_margin_m\": null,\n      \"maximum_swing_angle_rad\": null\n    }\n  },\n  \"verification_policy_ref\": {\n    \"policy_id\": \"lifting_policy_review_01\",\n    \"policy_revision\": 1\n  }\n}"
    },
    {
      "id": "state_ready",
      "group": "robot",
      "title": "Robot State · task READY",
      "kicker": "CURRENT EXECUTION",
      "description": "Task accepted: matching task/revision/execution identity; no command acknowledgment field.",
      "tag": "Lifecycle",
      "filename": "robot_state.husky_task_ready.example.json",
      "path": "examples/robot_states/robot_state.husky_task_ready.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"robot_id\": \"husky_01\",\n  \"profile_revision\": \"config_02\",\n  \"sequence\": 42,\n  \"timestamp\": \"2026-10-19T12:00:00Z\",\n  \"operational_state\": \"READY\",\n  \"status_message\": \"Illustrative accepted task; no START command has been executed\",\n  \"subsystems\": {\n    \"mobile_base\": {\n      \"motion_state\": \"STOPPED\",\n      \"localization\": {\n        \"status\": \"OK\",\n        \"pose\": {\n          \"position\": {\n            \"x\": 3.42,\n            \"y\": -0.81,\n            \"z\": 0.0\n          },\n          \"orientation\": {\n            \"x\": 0.0,\n            \"y\": 0.0,\n            \"z\": 0.706825181105366,\n            \"w\": 0.7073882691671998\n          }\n        },\n        \"frame_id\": \"lab_f0_map\",\n        \"observed_at\": \"2026-10-19T12:00:00Z\"\n      },\n      \"velocity\": {\n        \"status\": \"KNOWN\",\n        \"linear_x_mps\": 0.0,\n        \"angular_z_radps\": 0.0,\n        \"observed_at\": \"2026-10-19T12:00:00Z\"\n      },\n      \"control_state\": \"DISABLED\"\n    }\n  },\n  \"power\": {\n    \"status\": \"OK\",\n    \"sources\": [\n      {\n        \"power_id\": \"base_battery\",\n        \"supply_type\": \"BATTERY\",\n        \"status\": \"OK\",\n        \"observed_at\": \"2026-10-19T12:00:00Z\",\n        \"charge_percent\": 90.0\n      }\n    ]\n  },\n  \"faults\": {\n    \"status\": \"KNOWN\",\n    \"active\": [],\n    \"observed_at\": \"2026-10-19T12:00:00Z\"\n  },\n  \"current_execution\": {\n    \"task_id\": \"nav_demo_001\",\n    \"task_revision\": 4,\n    \"execution_id\": \"exec_navigation_001\",\n    \"status\": \"READY\"\n  }\n}"
    },
    {
      "id": "targets_ifc",
      "group": "tasks",
      "title": "Inspection · IFC targets",
      "kicker": "IFC ELEMENT REFERENCES",
      "description": "Optional multi-element identity scoped to model + revision; placeholder requires independent model resolution.",
      "tag": "BIM/IFC",
      "filename": "inspection.ifc_targets.example.json",
      "path": "examples/tasks/inspection.ifc_targets.example.json",
      "code": "{\n  \"task_id\": \"inspection_ifc_targets_demo\",\n  \"targets\": [\n    {\n      \"target_id\": \"wall_01\",\n      \"element_ref\": {\n        \"model_ref\": \"LAB_BIM\",\n        \"revision_ref\": \"LAB_BIM_REV_01\",\n        \"global_id\": \"EXAMPLE_IFC_GLOBAL_ID_UNVERIFIED\",\n        \"ifc_type\": \"IfcWall\"\n      }\n    }\n  ]\n}"
    },
    {
      "id": "feedback_ack",
      "group": "execution",
      "title": "Command acknowledgment",
      "kicker": "COMMAND ACK",
      "description": "ACCEPTED or REJECTED is correlated by command_id; acceptance is not motion success.",
      "tag": "ACK",
      "filename": "event.command_ack.start.example.json",
      "path": "examples/feedback/event.command_ack.start.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"execution_id\": \"exec_navigation_001\",\n  \"robot_id\": \"husky_01\",\n  \"event_at\": \"2026-10-29T17:00:01Z\",\n  \"event_id\": \"evt_cmd_start_001\",\n  \"event_type\": \"command_ack\",\n  \"message\": \"START accepted for this execution\",\n  \"data\": {\n    \"command_id\": \"cmd_start_nav_001\",\n    \"action\": \"START\",\n    \"status\": \"ACCEPTED\"\n  }\n}"
    },
    {
      "id": "feedback_transition",
      "group": "execution",
      "title": "Execution transition",
      "kicker": "EXECUTION STATE",
      "description": "One local state transition; Robot State exposes the current snapshot, not the event history.",
      "tag": "Transition",
      "filename": "event.execution.running.example.json",
      "path": "examples/feedback/event.execution.running.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"execution_id\": \"exec_navigation_001\",\n  \"robot_id\": \"husky_01\",\n  \"event_at\": \"2026-10-29T17:00:01Z\",\n  \"event_id\": \"evt_execution_running_001\",\n  \"event_type\": \"execution_state\",\n  \"message\": \"Local executor entered RUNNING\",\n  \"data\": {\n    \"status\": \"RUNNING\",\n    \"caused_by_command_id\": \"cmd_start_nav_001\"\n  }\n}"
    },
    {
      "id": "feedback_reject",
      "group": "execution",
      "title": "Task rejection",
      "kicker": "TASK REJECTION",
      "description": "Task not admitted: explicit reason without a fake READY Robot State.",
      "tag": "Rejection",
      "filename": "event.task_rejection.example.json",
      "path": "examples/feedback/event.task_rejection.example.json",
      "code": "{\n  \"schema_version\": \"3.0\",\n  \"task_id\": \"nav_demo_001\",\n  \"task_revision\": 4,\n  \"execution_id\": \"exec_rejected_navigation_001\",\n  \"robot_id\": \"husky_01\",\n  \"event_at\": \"2026-10-29T17:00:01Z\",\n  \"event_id\": \"evt_task_rejected_001\",\n  \"event_type\": \"task_rejection\",\n  \"message\": \"Task admission rejected: required capability unavailable\",\n  \"data\": {\n    \"reason_code\": \"CAPABILITY_UNAVAILABLE\"\n  }\n}"
    }
  ],
  "verification": [
    {
      "id": "rules",
      "title": "Navigation acceptance checks",
      "label": "VERIFICATION RULES",
      "description": "Task-specific checks and criteria, including tolerances. Null tolerances do not authorize execution.",
      "filename": "navigation_verification_rule.json",
      "path": "examples/verification_rules/navigation_verification_rule.json",
      "code": "{\n  \"verification_rule_id\": \"navigation_goal_example\",\n  \"task_type\": \"navigation\",\n  \"completion\": {\n    \"rules\": {\n      \"goal_position\": {\n        \"enabled\": true,\n        \"tolerance_m\": null,\n        \"axes\": \"xy\"\n      },\n      \"goal_orientation\": {\n        \"enabled\": true,\n        \"tolerance_rad\": null,\n        \"comparison\": \"yaw\"\n      },\n      \"robot_stopped\": {\n        \"enabled\": true,\n        \"linear_tolerance_mps\": null,\n        \"angular_tolerance_radps\": null,\n        \"min_stable_duration_s\": null\n      }\n    }\n  }\n}"
    },
    {
      "id": "policies",
      "title": "Checkpoints, verifiers & gates",
      "label": "VERIFICATION POLICIES",
      "description": "A policy binds individual checks to checkpoints, authorized verifier types and handling levels. This excerpt omits two requirements referenced by the gate; open the full example for completeness.",
      "filename": "policy.navigation.example.json",
      "path": "examples/verification_policies/policy.navigation.example.json",
      "code": "{\n  \"policy_id\": \"policy_nav_demo_001\",\n  \"policy_revision\": 1,\n  \"requirements\": [\n    {\n      \"requirement_id\": \"req_01_goal_position\",\n      \"target\": {\n        \"kind\": \"navigation_goal\",\n        \"goal\": \"goal\",\n        \"check_id\": \"goal_position\"\n      },\n      \"required_verifiers\": [\n        {\n          \"type\": \"robot\",\n          \"robot_id\": \"husky_01\"\n        }\n      ],\n      \"checkpoint\": \"after_navigation_arrival\",\n      \"depends_on\": [],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    }\n  ],\n  \"gates\": [\n    {\n      \"gate\": \"task_completion\",\n      \"requirements\": [\n        \"req_01_goal_position\",\n        \"req_02_goal_orientation\",\n        \"req_03_robot_stopped\"\n      ],\n      \"completion\": \"ALL_MANDATORY_ACCEPTED\"\n    }\n  ]\n}"
    },
    {
      "id": "issues",
      "title": "Bounded responses to issues",
      "label": "ISSUE POLICIES",
      "description": "Responses include record, bounded_retry, hold_for_human and safe_stop. These are policy declarations, not actuator-level safety enforcement.",
      "filename": "issue_policies.example.json",
      "path": "examples/issue_policies/issue_policies.example.json",
      "code": "{\n  \"schema_version\": \"1.0\",\n  \"policy_set_id\": \"issues_demo_001\",\n  \"policies\": [\n    {\n      \"issue_code\": \"NAV_BLOCKED\",\n      \"severity\": \"recoverable\",\n      \"response\": \"bounded_retry\",\n      \"max_retries\": 2,\n      \"timeout_s\": 60,\n      \"applies_to_task_types\": [\n        \"navigation\"\n      ]\n    },\n    {\n      \"issue_code\": \"PAYLOAD_UNCERTAIN\",\n      \"severity\": \"requires_human\",\n      \"response\": \"hold_for_human\",\n      \"timeout_s\": 120,\n      \"authorized_actor_ids\": [\n        \"operator_01\"\n      ],\n      \"applies_to_task_types\": [\n        \"transport\"\n      ]\n    },\n    {\n      \"issue_code\": \"LOCALIZATION_LOST\",\n      \"severity\": \"critical\",\n      \"response\": \"safe_stop\",\n      \"applies_to_task_types\": [\n        \"navigation\",\n        \"transport\"\n      ]\n    },\n    {\n      \"issue_code\": \"DATA_CAPTURE_DELAY\",\n      \"severity\": \"warning\",\n      \"response\": \"record\",\n      \"applies_to_task_types\": [\n        \"inspection\"\n      ]\n    }\n  ]\n}"
    },
    {
      "id": "crane_lifting_rule",
      "title": "Lifting checks",
      "label": "LIFTING RULE",
      "description": "Lifting-phase rule definitions; unknown mass, attachment, placement or release are never verified.",
      "filename": "lifting_example.json",
      "path": "examples/verification_rules/lifting_example.json",
      "code": "{\n  \"schema_version\": \"1.0\",\n  \"verification_rule_id\": \"lifting_rule_review_01\",\n  \"task_type\": \"lifting\",\n  \"description\": \"Illustrative mandatory lifting checks; enabled is not PASS; external evidence required.\",\n  \"pre_lift\": {\n    \"rules\": {\n      \"load_identity\": {\n        \"enabled\": true\n      },\n      \"mass_and_capacity_compatible\": {\n        \"enabled\": true\n      }\n    }\n  },\n  \"attachment\": {\n    \"rules\": {\n      \"rigging_confirmed\": {\n        \"enabled\": true\n      }\n    }\n  },\n  \"transfer\": {\n    \"rules\": {\n      \"transfer_within_limits\": {\n        \"enabled\": true\n      }\n    }\n  },\n  \"placement\": {\n    \"rules\": {\n      \"load_at_destination\": {\n        \"enabled\": true\n      }\n    }\n  },\n  \"release\": {\n    \"rules\": {\n      \"load_supported_and_released\": {\n        \"enabled\": true\n      }\n    }\n  }\n}"
    },
    {
      "id": "crane_lifting_policy",
      "title": "Lifting checkpoints & gates",
      "label": "LIFTING POLICY",
      "description": "Human attachment confirmation and independent evidence gates; not autonomous or tested crane execution.",
      "filename": "lifting_example.json",
      "path": "examples/verification_policies/lifting_example.json",
      "code": "{\n  \"schema_version\": \"1.4\",\n  \"policy_id\": \"lifting_policy_review_01\",\n  \"policy_revision\": 1,\n  \"requirements\": [\n    {\n      \"requirement_id\": \"r1_identity\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"pre_lift\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"load_identity\"\n      },\n      \"checkpoint\": \"before_hoisting\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"human\",\n          \"actor_id\": \"rigging_operator_01\"\n        }\n      ],\n      \"depends_on\": [],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    },\n    {\n      \"requirement_id\": \"r2_capacity\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"pre_lift\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"mass_and_capacity_compatible\"\n      },\n      \"checkpoint\": \"before_hoisting\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"human\",\n          \"actor_id\": \"rigging_operator_01\"\n        }\n      ],\n      \"depends_on\": [\n        \"r1_identity\"\n      ],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    },\n    {\n      \"requirement_id\": \"r3_rigging\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"attachment\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"rigging_confirmed\"\n      },\n      \"checkpoint\": \"before_hoisting\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"human\",\n          \"actor_id\": \"rigging_operator_01\"\n        }\n      ],\n      \"depends_on\": [\n        \"r2_capacity\"\n      ],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    },\n    {\n      \"requirement_id\": \"r4_transfer\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"transfer\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"transfer_within_limits\"\n      },\n      \"checkpoint\": \"before_placement\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"robot\",\n          \"robot_id\": \"crane_sim_01\"\n        }\n      ],\n      \"depends_on\": [],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    },\n    {\n      \"requirement_id\": \"r5_placement\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"placement\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"load_at_destination\"\n      },\n      \"checkpoint\": \"task_completion\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"human\",\n          \"actor_id\": \"rigging_operator_01\"\n        }\n      ],\n      \"depends_on\": [],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    },\n    {\n      \"requirement_id\": \"r6_release\",\n      \"target\": {\n        \"kind\": \"lifting_phase\",\n        \"phase\": \"release\",\n        \"load_unit_id\": \"load_unit_01\",\n        \"check_id\": \"load_supported_and_released\"\n      },\n      \"checkpoint\": \"task_completion\",\n      \"required_verifiers\": [\n        {\n          \"type\": \"human\",\n          \"actor_id\": \"rigging_operator_01\"\n        }\n      ],\n      \"depends_on\": [\n        \"r5_placement\"\n      ],\n      \"handling\": {\n        \"level\": \"blocking\"\n      }\n    }\n  ],\n  \"gates\": [\n    {\n      \"gate\": \"before_hoisting\",\n      \"requirements\": [\n        \"r1_identity\",\n        \"r2_capacity\",\n        \"r3_rigging\"\n      ],\n      \"completion\": \"ALL_MANDATORY_ACCEPTED\"\n    },\n    {\n      \"gate\": \"before_placement\",\n      \"requirements\": [\n        \"r4_transfer\"\n      ],\n      \"completion\": \"ALL_MANDATORY_ACCEPTED\"\n    },\n    {\n      \"gate\": \"task_completion\",\n      \"requirements\": [\n        \"r5_placement\",\n        \"r6_release\"\n      ],\n      \"completion\": \"ALL_MANDATORY_ACCEPTED\"\n    }\n  ]\n}"
    }
  ],
  "resolution": {
    "rule": {
      "code": "# Excerpt from robot-state resolution rules\nversion: 2\ndocument_type: robot_state\nrules:\n  subsystems.mobile_base.localization.status:\n    when_present: subsystems.mobile_base.localization\n    on_missing:\n      - {action: MARK_UNKNOWN, value: UNKNOWN}\n      - {action: REQUEST_SOURCE}\n",
      "filename": "mobile_base.yaml",
      "path": "examples/resolution/contracts/robot_state/rules/mobile_base.yaml"
    },
    "policy": {
      "code": "version: 1\npolicy_id: flexible\nmode: FLEXIBLE\n# May represent explicitly approved status uncertainty and apply reviewed\n# non-observational defaults. Never invent robot measurements or limits.\nallowed_actions:\n  - REQUEST_SOURCE\n  - MARK_UNKNOWN\nallowed_methods:\n  - REGISTRY_LOOKUP\n  - FILE_LOOKUP\n  - TEMPLATE\n  - CONSTANT\n  - ENUM_DEFAULT",
      "filename": "flexible.yaml",
      "path": "examples/resolution/policies/flexible.yaml"
    },
    "source": {
      "code": "# Approved information lookups. File paths are relative to <registry_root>/registry/.\n# A configured source is not proof of physical equipment, freshness or admission.\nversion: 1\nsources:\n  ACTIVE_PROFILE_REVISION:\n    method: REGISTRY_LOOKUP\n    target_path: profile_revision\n    provider: ACTIVE_PROFILE_CONTEXT\n\n  FILE_STATUS_MESSAGE:\n    method: FILE_LOOKUP\n    target_path: status_message\n    provider: JSON_FIELD\n    path: resolution_notes/status_message.json\n    field: status_message",
      "filename": "robot_state.yaml",
      "path": "examples/resolution/sources/robot_state.yaml"
    }
  },
  "validation_yaml": "# Robot-state validation configuration (offline; NOT safe motion limits).\n# Mathematical functions are approved Python implementations, not YAML code.\n# Changing the packaged file requires a process restart.\nversion: 1\ncontract: robot_state\n\n# General validation tolerances. #\ntimestamp_checks:\n  max_future_skew_s: 2.0\n\nmotion_checks:\n  stopped_linear_tolerance_mps: 0.03\n  stopped_angular_tolerance_radps: 0.05\n  # Joint units select the corresponding threshold; retain the existing 0.05. #\n  stopped_joint_linear_tolerance_mps: 0.05\n  stopped_joint_angular_tolerance_radps: 0.05\n\n# Mathematical checks: reviewed bindings to existing robot-state fields. #\nmathematical_checks:\n  # Unit-norm quaternion when a localization pose is available. #\n  - id: localization_quaternion\n    check: QUATERNION_UNIT_NORM\n    target: subsystems.mobile_base.localization.pose.orientation\n    when:\n      path: subsystems.mobile_base.localization.status\n      in: [OK, DEGRADED]\n    parameters:\n      tolerance: 0.001\n\n  # STOPPED consistency uses the motion_checks tolerances above through StateContext. #\n  - id: stopped_base_velocity\n    check: STOPPED_VELOCITY_CONSISTENCY\n    target: subsystems.mobile_base\n    when:\n      path: subsystems.mobile_base.motion_state\n      in: [STOPPED]\n    parameters: {}\n\n# ROTATION_MATRIX_SO3 is registered and tested but not bound to robot_state: #\n# the current contract uses quaternions, not 3x3 orientation matrices.     #\n"
};
