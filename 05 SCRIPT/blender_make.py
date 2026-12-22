"""Build a Blender scene (.blend) from a COLMAP sparse model.

Usage (called by track_video.py):
  blender --background --factory-startup --python blender_make.py -- <addon_zip> <model_dir> <images_dir> <out_blend> <fps>

Result in the .blend:
  * Animated Camera  - solved camera, keyframed at source frame numbers, background image sequence
  * Mesh Point Cloud - sparse points as colored spheres (Geometry Nodes), ready as 3D reference / stand-ins
  * Cameras (collection) - helper camera objects per solved frame, hidden in viewport/render
"""
import bpy
import os
import sys
import time
import math

import numpy as np
from mathutils import Vector, Matrix, Quaternion

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
addon_zip, model_dir, images_dir, out_blend, fps_s = argv[:5]
fps = float(fps_s)
t0 = time.time()
print('[blender_make] args:', addon_zip, model_dir, images_dir, out_blend, fps)


def read_points3d_txt(path):
    pts = []
    for l in open(path, encoding='utf-8'):
        l = l.strip()
        if not l or l.startswith('#'):
            continue
        p = l.split()
        pts.append((float(p[1]), float(p[2]), float(p[3]), int(p[4]), int(p[5]), int(p[6])))
    return pts


def read_images_txt(path):
    raw = [l.strip() for l in open(path, encoding='utf-8') if l.strip() and not l.startswith('#')]
    out = []
    for i in range(0, len(raw), 2):
        p = raw[i].split()
        if len(p) < 10:
            continue
        qw, qx, qy, qz, tx, ty, tz = map(float, p[1:8])
        R = np.array([
            [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
            [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
            [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)],
        ])
        t = np.array([tx, ty, tz])
        C = -R.T @ t
        fr = None
        name = p[9]
        base = os.path.splitext(os.path.basename(name))[0]
        digits = ''.join(ch for ch in base if ch.isdigit())
        if digits:
            fr = int(digits)
        out.append((fr, C))
    return out


# 1. addon ------------------------------------------------------------------
bpy.ops.preferences.addon_install(filepath=addon_zip, overwrite=True)
bpy.ops.preferences.addon_enable(module='photogrammetry_importer')
print('[blender_make] addon enabled:', 'photogrammetry_importer' in bpy.context.preferences.addons)

# 2. clean default scene ----------------------------------------------------
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for m in list(bpy.data.meshes):
    bpy.data.meshes.remove(m)
for m in list(bpy.data.cameras):
    bpy.data.cameras.remove(m)
for m in list(bpy.data.lights):
    bpy.data.lights.remove(m)

# 3. import COLMAP model ----------------------------------------------------
res = bpy.ops.import_scene.colmap_model(
    directory=model_dir + os.sep,
    use_workspace_images=True,
    image_dp=images_dir,
    import_cameras=True,
    add_background_images=True,
    add_image_planes=False,
    add_camera_motion_as_animation=True,
    animation_frame_source='ORIGINAL',
    add_animated_camera_background_images=True,
    number_interpolation_frames=0,
    consider_missing_cameras_during_animation=True,
    adjust_render_settings=True,
    import_points=True,
    point_cloud_display_sparsity=1,
    draw_points_with_gpu=False,
    add_points_as_mesh_oject=True,
    add_mesh_to_point_geometry_nodes=False,
    add_color_as_custom_property=True,
    suppress_distortion_warnings=True,
)
print('[blender_make] import result', res, 'in %.1fs' % (time.time() - t0))

# 4. point cloud: vertex colors + material + geometry nodes -----------------
pc_obj = bpy.data.objects.get('Mesh Point Cloud')
print('[blender_make] points object:', pc_obj.name if pc_obj else None,
      'verts', len(pc_obj.data.vertices) if pc_obj and pc_obj.type == 'MESH' else None)

# radius from camera path extent so points are visible at any scene scale
cams = read_images_txt(os.path.join(model_dir, 'images.txt'))
cam_extent = 1.0
if len(cams) >= 2:
    Cs = np.array([c[1] for c in cams])
    cam_extent = float(np.linalg.norm(Cs.max(0) - Cs.min(0)))
radius = float(min(max(cam_extent * 0.0035, 0.02), 0.12))
print('[blender_make] camera path extent %.2f units -> point radius %.3f' % (cam_extent, radius))

pts_txt = os.path.join(model_dir, 'points3D.txt')
if pc_obj and pc_obj.type == 'MESH' and os.path.isfile(pts_txt):
    pts = read_points3d_txt(pts_txt)
    mesh = pc_obj.data
    n = min(len(pts), len(mesh.vertices))
    print('[blender_make] coloring', n, 'points')
    col_attr = mesh.color_attributes.get('Col')
    if col_attr is None:
        col_attr = mesh.color_attributes.new(name='Col', type='FLOAT_COLOR', domain='POINT')
    for i in range(n):
        r, g, b = pts[i][3] / 255.0, pts[i][4] / 255.0, pts[i][5] / 255.0
        col_attr.data[i].color = (r ** 2.2, g ** 2.2, b ** 2.2, 1.0)
    try:
        mesh.color_attributes.active_color = col_attr
    except Exception:
        pass

    mat = bpy.data.materials.get('SparsePointsMat')
    if mat is None:
        mat = bpy.data.materials.new('SparsePointsMat')
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    attr = nt.nodes.new('ShaderNodeAttribute')
    attr.attribute_name = 'Col'
    nt.links.new(attr.outputs['Color'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.7
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    # viewport (solid mode) display color
    mat.diffuse_color = (0.8, 0.75, 0.6, 1.0)
    mesh.materials.append(mat)
    # display points in solid viewport mode using the vertex Col attribute
    try:
        mesh.color_attributes.render_color_index = mesh.color_attributes.find('Col')
        mesh.color_attributes.active_color_index = mesh.color_attributes.find('Col')
    except Exception:
        pass

    ng = bpy.data.node_groups.new('SparsePointsGN', 'GeometryNodeTree')
    ng.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    gin = ng.nodes.new('NodeGroupInput')
    gout = ng.nodes.new('NodeGroupOutput')
    m2p = ng.nodes.new('GeometryNodeMeshToPoints')
    try:
        m2p.inputs['Radius'].default_value = radius
    except Exception as e:
        print('[blender_make] radius input err', e)
    setmat = ng.nodes.new('GeometryNodeSetMaterial')
    setmat.inputs['Material'].default_value = mat
    ng.links.new(gin.outputs[0], m2p.inputs['Mesh'])
    ng.links.new(m2p.outputs['Points'], setmat.inputs['Geometry'])
    ng.links.new(setmat.outputs['Geometry'], gout.inputs[0])
    mod = pc_obj.modifiers.new(name='SparsePoints', type='NODES')
    mod.node_group = ng
    print('[blender_make] added GN modifier')

# 5. scene settings ---------------------------------------------------------
sc = bpy.context.scene
cam_obj = bpy.data.objects.get('Animated Camera')
if cam_obj is None:
    cams_all = [o for o in bpy.data.objects if o.type == 'CAMERA']
    cam_obj = cams_all[0] if cams_all else None

# 5a. SCENE_RIG empty: parents Animated Camera + point cloud, world aligned (Z up, cameras look ~ -Y)
cams_coll_objs = bpy.data.collections.get('Cameras')
frame_cams = [o for o in (cams_coll_objs.objects if cams_coll_objs else []) if o.type == 'CAMERA' and o.name.startswith('frame_')]
mats = [o.matrix_world.copy() for o in frame_cams]
if not mats and cam_obj is not None:
    mats = [cam_obj.matrix_world.copy()]
if mats:
    ups = []
    fwds = []
    for m in mats:
        R = m.to_3x3()
        ups.append((R @ Vector((0, 1, 0))).normalized())
        fwds.append((R @ Vector((0, 0, -1))).normalized())
    u = Vector((0, 0, 0))
    for v in ups:
        u += v
    u = u.normalized() if u.length > 1e-6 else Vector((0, 1, 0))
    q1 = u.rotation_difference(Vector((0, 0, 1)))  # camera "up" average -> +Z
    h = Vector((0, 0, 0))
    for f in fwds:
        v = q1 @ f
        v.z = 0.0
        if v.length > 1e-6:
            h += v.normalized()
    if h.length > 1e-6:
        h.normalize()
        ang = math.atan2(-h.x, -h.y)  # yaw: average forward -> -Y
    else:
        ang = 0.0
    q2 = Quaternion((0, 0, 1), ang)
    R_align = (q2 @ q1).to_matrix()
    p0 = mats[0].translation.copy()
    loc = -(R_align @ p0)  # first camera position -> world origin
    rig = bpy.data.objects.new('SCENE_RIG', None)
    rig.empty_display_type = 'ARROWS'
    rig.empty_display_size = float(min(max(cam_extent * 0.06, 0.3), 2.0))
    sc.collection.objects.link(rig)
    rig.matrix_world = Matrix.Translation(loc) @ R_align.to_4x4()
    bpy.context.view_layer.update()
    # parent camera + point cloud (local coords stay = COLMAP world, rig carries the alignment)
    for o in [cam_obj, pc_obj] + frame_cams:
        if o is None:
            continue
        o.parent = rig
        o.matrix_parent_inverse = Matrix.Identity(4)
    bpy.context.view_layer.update()
    # report
    up_after = []
    for o in frame_cams:
        R = o.matrix_world.to_3x3()
        up_after.append(R @ Vector((0, 1, 0)))
    if up_after:
        mz = sum(v.z for v in up_after) / len(up_after)
        print('[blender_make] SCENE_RIG: aligned world Z-up (mean camera-up.z = %.3f), yaw %.1f deg, origin = first camera pos' % (mz, math.degrees(ang)))
    else:
        print('[blender_make] SCENE_RIG created')

if cam_obj:
    sc.camera = cam_obj
    bg = cam_obj.data.background_images
    print('[blender_make] animated camera:', cam_obj.name, 'background images:', len(bg),
          [(b.source, b.clip.name if b.clip else None, b.clip.frame_duration if b.clip else None) for b in bg])
    # camera view displays the plate (video) behind the points
    cam_obj.data.show_background_images = True

cameras_coll = bpy.data.collections.get('Cameras')
if cameras_coll:
    cameras_coll.hide_render = True
    cameras_coll.hide_viewport = True

frame_nums = sorted(fr for fr, _ in cams if fr is not None)
if frame_nums:
    sc.frame_start = frame_nums[0]
    sc.frame_end = frame_nums[-1]
else:
    sc.frame_start = 1
    sc.frame_end = 250
if abs(fps - round(fps)) < 0.01:
    sc.render.fps = int(round(fps))
    sc.render.fps_base = 1.0
else:
    sc.render.fps = int(round(fps))
    sc.render.fps_base = round(fps) / fps
sc.frame_set(sc.frame_start)

# easy navigation: black background, camera view, adjusted clipping
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    space.clip_start = 0.01
                    space.clip_end = 100000.0
                    try:
                        space.shading.type = 'SOLID'
                        space.shading.color_type = 'MATERIAL'
                        space.shading.background_type = 'WORLD'
                    except Exception:
                        pass
                    if space.region_3d:
                        space.region_3d.view_perspective = 'CAMERA'

try:
    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
except Exception as e:
    print('[blender_make] purge err', e)

os.makedirs(os.path.dirname(out_blend), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=out_blend)
print('[blender_make] saved', out_blend, 'frames %d..%d fps %s' % (sc.frame_start, sc.frame_end, fps_s),
      'total %.1fs' % (time.time() - t0))
