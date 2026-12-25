-- A pose cannot report more penetrating vertices than the iteration has vertices.
select
  iteration_pose_id,
  vertex_count,
  penetrating_over_6mm_count
from {{ ref('fct_iteration_pose_penetration') }}
where penetrating_over_6mm_count > vertex_count
   or penetrating_over_6mm_count < 0
