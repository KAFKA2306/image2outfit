-- Grain: one row per product, shiroino iteration, and measured pose.
select
  product_id || ':' || iteration_name || ':' || pose_name as iteration_pose_id,
  product_id,
  iteration_name,
  pose_name,
  vertex_count,
  penetrating_over_6mm_count,
  inner_inside_body_over_2mm_count,
  shorts_inside_body_over_2mm_count,
  max_depth_m,
  seam_gap_max_m,
  seam_gap_mean_m
from {{ ref('int_iterations__pose_penetration') }}
