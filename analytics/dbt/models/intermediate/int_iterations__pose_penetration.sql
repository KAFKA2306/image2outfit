-- Unpacks each iteration's penetration_by_pose object into one row per pose.
select
  product_id,
  iteration_name,
  pose_name,
  cast(json_extract_string(pose_metrics, '$.verts') as integer) as vertex_count,
  cast(json_extract_string(pose_metrics, '$.penetrating_over_6mm') as integer) as penetrating_over_6mm_count,
  cast(json_extract_string(pose_metrics, '$.inner_inside_body_over_2mm') as integer) as inner_inside_body_over_2mm_count,
  cast(json_extract_string(pose_metrics, '$.shorts_inside_body_over_2mm') as integer) as shorts_inside_body_over_2mm_count,
  cast(json_extract_string(pose_metrics, '$.max_depth_m') as double) as max_depth_m,
  cast(json_extract_string(pose_metrics, '$.seam_gap_max_m') as double) as seam_gap_max_m,
  cast(json_extract_string(pose_metrics, '$.seam_gap_mean_m') as double) as seam_gap_mean_m
from (
  select
    product_id,
    iteration_name,
    pose_name,
    json_extract(penetration_by_pose, '$."' || pose_name || '"') as pose_metrics
  from {{ ref('stg_iterations__metrics') }},
    unnest(json_keys(penetration_by_pose)) as poses(pose_name)
)
