#!/usr/bin/env python3

import sys
from osgeo import gdal, osr
import subprocess
import pymeshlab as ml
from pathlib import Path
from string import Template

if len(sys.argv) < 3:
    print("Usage: python convert_to_local_enu.py <label> <output_path> <input_file> [<simplification_level>] [<output_format>]")
    sys.exit(1)

script_dir = Path(sys.argv[0]).parent
print(f"Script directory: {script_dir}")

label = sys.argv[1]
print(f"Label: {label}")

output_path = Path(sys.argv[2])
tmp_path = output_path / "tmp"

tmp_path.mkdir(parents=True, exist_ok=True)
input_file = Path(sys.argv[3])


simplification_level = 0  # 0: none, 1: light, 2: moderate, 3: heavy
if len(sys.argv) > 4:
    simplification_level = int(sys.argv[4])
print(f"Simplification level: {simplification_level}")

output_format = 'obj'
if len(sys.argv) > 5:
    output_format = sys.argv[5]
print(f"Output format: {output_format}")


gdal.UseExceptions()
dataset = gdal.Open(str(input_file))

gt = dataset.GetGeoTransform()

lon_min = gt[0]
lat_min = gt[3]
lon_max = lon_min + gt[1] * dataset.RasterXSize
lat_max = lat_min + gt[5] * dataset.RasterYSize

print(f"Longitude range: {lon_min} to {lon_max}")
print(f"Latitude range: {lat_min} to {lat_max}")

lat_center = (lat_min + lat_max) / 2
lon_center = (lon_min + lon_max) / 2

print(f"Center coordinates: Latitude {lat_center}, Longitude {lon_center}")

warp_out = tmp_path / 'enu.nc'

if warp_out.exists():
    print(f"Using cached ENU file at {warp_out}")
else:
    proj_string=f'''+proj=pipeline
    +step +proj=axisswap +order=2,1
    +step +proj=unitconvert +xy_in=deg +z_in=m +xy_out=rad +z_out=m
    +step +proj=cart +ellps=WGS84
    +step +proj=topocentric +lat_0={lat_center} +lon_0={lon_center} +h_0=0 +ellps=WGS84
    '''

    warp_options = gdal.WarpOptions(coordinateOperation=proj_string)

    print("Performing warp to local ENU coordinates...")

    gdal.Warp(warp_out, dataset, options=warp_options)

    print("Warp completed. Converting to XYZ format...")

asc_out = tmp_path / 'enu.asc'

if asc_out.exists():
    print(f"Using cached ASC file at {asc_out}")
else:
    # pygmt had issues so calling the gmt command directly
    try:
        result = subprocess.run(['gmt', 'grd2xyz', str(warp_out)], check=True, capture_output=True, text=True)
        with open(asc_out, 'w') as f:
            f.write(result.stdout)
    except subprocess.CalledProcessError as e:
        print(f"Error during gmt grd2xyz: {e.stderr}")
        sys.exit(1)

mesh_path = output_path/"mesh"
mesh_path.mkdir(parents=True, exist_ok=True)
mesh_file_path = mesh_path / f"{label}.{output_format}"

if mesh_file_path.exists():
    print(f"Mesh file {mesh_file_path} already exists. Skipping mesh generation.")
else:
    ms = ml.MeshSet()
    print(f"Loading mesh from {asc_out}")
    ms.load_new_mesh(str(asc_out), triangulate=True)
    print(f"Applying apply_coord_taubin_smoothing filter")
    ms.apply_filter('apply_coord_taubin_smoothing')
    print(f"Applying meshing_invert_face_orientation filter")
    ms.apply_filter('meshing_invert_face_orientation')
    print(f"Applying compute_texcoord_parametrization_flat_plane_per_wedge filter")
    ms.apply_filter('compute_texcoord_parametrization_flat_plane_per_wedge', projectionplane='XY')
    if simplification_level>=1:
        print(f"Applying apply_coord_two_steps_smoothing filter")
        ms.apply_filter('apply_coord_two_steps_smoothing', normalthr=30.0, stepsmoothnum=5)
    if simplification_level>=2:
        print(f"Applying meshing_decimation_quadric_edge_collapse filter")
        ms.apply_filter('meshing_decimation_quadric_edge_collapse', preserveboundary=True, planarquadric=True)
        print(f"Applying meshing_decimation_quadric_edge_collapse filter again")

        ms.apply_filter('meshing_decimation_quadric_edge_collapse', preserveboundary=True, planarquadric=True)
    if simplification_level>=3:
        print(f"Applying meshing_decimation_quadric_edge_collapse filter yet again")
        ms.apply_filter('meshing_decimation_quadric_edge_collapse', preserveboundary=True, planarquadric=True, targetperc=0.1)

    print(f"Saving mesh to {mesh_file_path}")
    ms.save_current_mesh(str(mesh_file_path))

template_path = script_dir/"templates"

model_config_template_path = template_path/"model.config"
with open(model_config_template_path, 'r') as f:
    model_config_template = Template(f.read())
    model_config_content = model_config_template.substitute(MODEL_NAME=label)
    model_config_output_path = output_path / "model.config"
    with open(model_config_output_path, 'w') as out_f:
        out_f.write(model_config_content)
    print(f"Saved model.config to {model_config_output_path}")

model_sdf_template_path = template_path/"model.sdf"
with open(model_sdf_template_path, 'r') as f:
    model_sdf_template = Template(f.read())
    model_sdf_content = model_sdf_template.substitute(MODEL_NAME=label, MODEL_URI= 'file://./mesh/'+mesh_file_path.name)
    model_sdf_output_path = output_path / "model.sdf"
    with open(model_sdf_output_path, 'w') as out_f:
        out_f.write(model_sdf_content)
    print(f"Saved model.sdf to {model_sdf_output_path}")

world_sdf_template_path = template_path/"world.sdf"
with open(world_sdf_template_path, 'r') as f:
    world_sdf_template = Template(f.read())
    world_sdf_content = world_sdf_template.substitute(MODEL_URI="file://./model.sdf", LATITUDE=lat_center, LONGITUDE=lon_center, WORLD_NAME=label+"_world")
    world_sdf_output_path = output_path / (label+"_world.sdf")
    with open(world_sdf_output_path, 'w') as out_f:
        out_f.write(world_sdf_content)
    print(f"Saved world.sdf to {world_sdf_output_path}")




