-- One row per shiroino trial-iteration metrics file. Reads the canonical
-- config/products/<product>/<iteration>/metrics_<iteration>.json records in place;
-- product and iteration come from the folder names above each file.
with raw as (
  select
    filename,
    content
  from read_text('{{ var("iteration_metrics_glob") }}')
)

select
  regexp_extract(filename, 'config[\\/]products[\\/]([^\\/]+)[\\/]', 1) as product_id,
  regexp_extract(filename, '[\\/](shiroino-v[0-9]+)[\\/]', 1) as iteration_name,
  cast(json_extract_string(content, '$.schemaVersion') as integer) as metrics_schema_version,
  cast(json_extract_string(content, '$.haori_verts') as integer) as haori_vertex_count,
  cast(json_extract_string(content, '$.haori_faces') as integer) as haori_face_count,
  cast(json_extract_string(content, '$.unbound_verts') as integer) as unbound_vertex_count,
  cast(json_extract_string(content, '$.max_arm_weight_lower_bodice') as double) as max_arm_weight_lower_bodice,
  cast(json_extract_string(content, '$.sim_frames') as integer) as sim_frame_count,
  cast(json_extract_string(content, '$.sim_wall_time_s') as double) as sim_wall_time_s,
  json_extract(content, '$.penetration_by_pose') as penetration_by_pose
from raw
