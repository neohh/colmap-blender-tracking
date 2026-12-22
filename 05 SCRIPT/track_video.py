"""Video -> COLMAP 4.2.1 (global_mapper = GLOMAP) -> Blender .blend camera-tracking pipeline.

Usage:
  python track_video.py                 # take the newest video from 02 VIDEOS and process it
  python track_video.py <name-or-stem>  # pick a specific video from 02 VIDEOS
  options: --no-open   do not open Blender GUI after finishing
           --fps N     extract frames at N fps (default: native fps of the video)
           --duration S / --frames N  process only the first S seconds / first N frames
           --mask-dir DIR  per-frame masks (<DIR>/00000/0.png, 00001/0.png ...; white = object to exclude)
           --mask-grow N   dilate the excluded object mask by N px (default 0)
           --overlap N sequential matching overlap (default 15)
           --peak-threshold X  SIFT peak threshold (default COLMAP 0.00667; 0.003 = more features)
           --max-size N max image size for SIFT extraction (default 1920; -1 = original)
           --threads N mapper threads (default: all cores)
           --mapper auto|global|incremental  (default auto: global_mapper, fallback to incremental)
           --scene NAME  scene folder name in 04 SCENES

Folders (relative to the workspace root, parent of 05 SCRIPT):
  01 COLMAP      COLMAP 4.2.1 CUDA build (global_mapper = GLOMAP)
  02 VIDEOS      the video(s) to process
  03 FFMPEG      ffmpeg / ffprobe
  04 SCENES      <scene>/images, masks, database, sparse_global|sparse_incremental/0, <scene>_tracked.blend, pipeline.log, result.json
  05 SCRIPT      this script + blender_make.py + photogrammetry_importer.zip

Env overrides: BLENDER (path to blender.exe), TRACK_PYTHON (only used by run_track.bat).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
COLMAP_DIR = ROOT / '01 COLMAP'
COLMAP = COLMAP_DIR / 'bin' / 'colmap.exe'
VIDEOS_DIR = ROOT / '02 VIDEOS'
FFBIN = ROOT / '03 FFMPEG' / 'bin'
FFMPEG = FFBIN / 'ffmpeg.exe'
FFPROBE = FFBIN / 'ffprobe.exe'
SCENES_DIR = ROOT / '04 SCENES'
ADDON_ZIP = SCRIPT_DIR / 'photogrammetry_importer.zip'
BLENDER_SCRIPT = SCRIPT_DIR / 'blender_make.py'
VIDEO_EXT = ('.mp4', '.mov', '.mkv', '.avi', '.m4v', '.webm')


def find_blender():
    """blender.exe: $BLENDER -> PATH -> standard Windows install locations."""
    cands = [os.environ.get('BLENDER'), shutil.which('blender')]
    for base in (r'C:\Program Files\Blender Foundation', r'C:\Program Files (x86)\Steam\steamapps\common\Blender'):
        p = Path(base)
        if p.is_dir():
            cands.append(str(p / 'blender.exe'))
            cands += [str(x / 'blender.exe') for x in sorted(p.glob('Blender*'), reverse=True)]
    for c in cands:
        if c and Path(c).is_file():
            return str(c)
    return r'C:\Program Files\Blender Foundation\Blender\blender.exe'


BLENDER = find_blender()


class Runner:
    def __init__(self, log_path):
        self.log_path = log_path
        self.f = open(log_path, 'w', encoding='utf-8', errors='replace')
        self.env = os.environ.copy()
        self.env['PATH'] = str(COLMAP_DIR / 'bin') + os.pathsep + str(FFBIN) + os.pathsep + self.env.get('PATH', '')

    def write(self, s):
        self.f.write(s + '\n')
        self.f.flush()
        print(s, flush=True)

    def run(self, cmd, label, timeout=None, check=True):
        self.write('$ ' + ' '.join(str(c) for c in cmd))
        t0 = time.time()
        p = subprocess.run([str(c) for c in cmd], stdout=self.f, stderr=subprocess.STDOUT,
                           env=self.env, timeout=timeout)
        dt = time.time() - t0
        self.write('[%s] exit=%d time=%.1fs' % (label, p.returncode, dt))
        if p.returncode != 0 and check:
            self.write('--- last log lines ---')
            lines = Path(self.log_path).read_text(encoding='utf-8', errors='replace').splitlines()
            for l in lines[-25:]:
                self.write('  ' + l)
            raise SystemExit('stage %s failed (exit %d)' % (label, p.returncode))
        return dt

    def tail(self, n=8):
        lines = Path(self.log_path).read_text(encoding='utf-8', errors='replace').splitlines()
        return [re.sub(r'\x1b\[[0-9;]*m', '', l) for l in lines[-n:]]


def pick_video(name):
    vids = sorted([p for p in VIDEOS_DIR.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT],
                  key=lambda p: p.stat().st_mtime, reverse=True)
    if not vids:
        raise SystemExit('No video found in %s' % VIDEOS_DIR)
    if name:
        low = name.lower()
        exact = [p for p in vids if p.name.lower() == low]
        if exact:
            return exact[0]
        stem_match = [p for p in vids if p.stem.lower() == low]
        if stem_match:
            return stem_match[0]
        sub = [p for p in vids if low in p.stem.lower()]
        if len(sub) == 1:
            return sub[0]
        if len(sub) > 1:
            raise SystemExit('Ambiguous video name "%s": %s' % (name, [p.name for p in sub]))
        raise SystemExit('Video "%s" not found in %s. There: %s' % (name, VIDEOS_DIR, [p.name for p in vids]))
    if len(vids) > 1:
        print('[track] %d videos in 02 VIDEOS, taking the newest: %s' % (len(vids), vids[0].name), flush=True)
    return vids[0]


def probe_video(video, r):
    p = subprocess.run([str(FFPROBE), '-v', 'error', '-select_streams', 'v:0',
                        '-show_entries', 'stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,pix_fmt,codec_name:format=duration,size',
                        '-of', 'json', str(video)], capture_output=True, text=True, env=r.env)
    info = json.loads(p.stdout)
    st = info['streams'][0]
    fmt = info.get('format', {})

    def frac(s):
        if '/' in s:
            a, b = s.split('/')
            return float(a) / float(b) if float(b) else 0.0
        return float(s)

    fps_rate = st.get('r_frame_rate') or st.get('avg_frame_rate')
    avg_rate = st.get('avg_frame_rate') or fps_rate
    return dict(width=int(st['width']), height=int(st['height']), rate=fps_rate,
                fps=frac(fps_rate), avg_rate=avg_rate, avg_fps=frac(avg_rate),
                duration=float(fmt.get('duration', 0.0)),
                size=int(fmt.get('size', 0)), codec=st.get('codec_name'), pix_fmt=st.get('pix_fmt'))


def pick_best_model(models, r):
    """Pick the model with the largest number of registered images."""
    best, best_n = None, -1
    for p in models:
        an = subprocess.run([str(COLMAP), 'model_analyzer', '--path', str(p)], capture_output=True, text=True, env=r.env)
        txt = an.stdout + an.stderr
        m = re.search(r'Registered images:\s*(\d+)', txt)
        n = int(m.group(1)) if m else 0
        r.write('  model %s: registered images %d' % (p.name, n))
        if n > best_n:
            best, best_n = p, n
    return best


def analyze_model(model_dir):
    d = Path(model_dir)
    cams = {}
    for l in open(d / 'cameras.txt', encoding='utf-8'):
        l = l.strip()
        if l and not l.startswith('#'):
            p = l.split()
            cams[int(p[0])] = (p[1], int(p[2]), int(p[3]), ' '.join(p[4:]))
    raw = [l.strip() for l in open(d / 'images.txt', encoding='utf-8') if l.strip() and not l.startswith('#')]
    recs = []

    def q2r(q):
        w, x, y, z = q
        return np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ])

    for i in range(0, len(raw), 2):
        p = raw[i].split()
        if len(p) < 10:
            continue
        R = q2r(list(map(float, p[1:5])))
        t = np.array(list(map(float, p[5:8])))
        base = os.path.splitext(os.path.basename(p[9]))[0]
        digits = ''.join(ch for ch in base if ch.isdigit())
        fr = int(digits) if digits else i // 2
        recs.append((fr, -R.T @ t, R[:, 2]))
    recs.sort(key=lambda x: x[0])
    npts = sum(1 for l in open(d / 'points3D.txt', encoding='utf-8') if l.strip() and not l.startswith('#'))
    out = dict(registered=len(recs), points=npts, cameras=[dict(id=k, model=v[0], w=v[1], h=v[2], params=v[3]) for k, v in cams.items()])
    if recs:
        fr = [x[0] for x in recs]
        Cs = np.array([x[1] for x in recs])
        fw = np.array([x[2] for x in recs])
        out['frame_list'] = [fr[0], fr[-1]]
        out['contiguous'] = fr == list(range(fr[0], fr[-1] + 1))
        if len(recs) > 1:
            st = np.linalg.norm(np.diff(Cs, axis=0), axis=1)
            ang = np.degrees(np.arccos(np.clip((fw[:-1] * fw[1:]).sum(1), -1, 1)))
            med = float(np.median(st))
            out['step_median'] = round(med, 4)
            out['step_max'] = round(float(st.max()), 4)
            out['rot_deg_median'] = round(float(np.median(ang)), 3)
            out['rot_deg_max'] = round(float(ang.max()), 3)
            out['jumps'] = [[fr[i + 1], round(float(st[i]), 3)] for i in range(len(st)) if st[i] > 3 * med + 1e-6][:20]
            out['extent'] = [round(float(v), 2) for v in (Cs.max(0) - Cs.min(0))]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video', nargs='?', default=None)
    ap.add_argument('--fps', default=None)
    ap.add_argument('--overlap', type=int, default=15)
    ap.add_argument('--frames', type=int, default=None, help='process only the first N frames (after fps extraction)')
    ap.add_argument('--native-frames', action='store_true',
                    help='extract frames 1:1 as stored (no fps resampling; for VFR videos so frame count == mask count); fps = avg_frame_rate')
    ap.add_argument('--max-size', type=int, default=1920)
    ap.add_argument('--threads', type=int, default=os.cpu_count() or 8)
    ap.add_argument('--mapper', choices=('auto', 'global', 'incremental'), default='auto',
                    help='auto = global_mapper (GLOMAP), fallback to incremental mapper if it fails')
    ap.add_argument('--duration', type=float, default=None,
                    help='process only the first N seconds of the video')
    ap.add_argument('--mask-dir', default=None,
                    help='folder with per-frame masks in Sammie-Roto layout (<mask-dir>/00000/0.png, 00001/0.png, ...; white = object to EXCLUDE from tracking)')
    ap.add_argument('--mask-offset', type=int, default=0,
                    help='index of the mask folder that corresponds to the first extracted frame (default 0)')
    ap.add_argument('--mask-grow', type=int, default=0,
                    help='dilate the excluded object mask by N pixels (so SIFT does not catch the outline/halo)')
    ap.add_argument('--peak-threshold', default=None,
                    help='SIFT peak threshold (COLMAP default 0.00667; lower value = more features, e.g. 0.003)')
    ap.add_argument('--scene', default=None, help='scene folder name in 04 SCENES (default: derived from video name/options)')
    ap.add_argument('--no-open', action='store_true')
    args = ap.parse_args()

    for req in (COLMAP, FFMPEG, FFPROBE, ADDON_ZIP, BLENDER_SCRIPT, Path(BLENDER)):
        if not req.exists():
            raise SystemExit('Missing required file: %s' % req)

    video = pick_video(args.video)
    stem = video.stem
    scene_name = args.scene or (stem
                                + ('_mask' if args.mask_dir else '')
                                + (('_%gs' % args.duration) if args.duration else ''))
    scene = SCENES_DIR / scene_name
    images = scene / 'images'
    sparse = scene / 'sparse_global'
    blend = scene / (stem + '_tracked.blend')
    if scene.exists():
        print('[track] removing previous scene dir %s' % scene, flush=True)
        shutil.rmtree(scene)
    images.mkdir(parents=True)
    sparse.mkdir(parents=True)
    r = Runner(scene / 'pipeline.log')
    t_all = time.time()
    r.write('=== track_video: %s ===' % video.name)
    r.write('scene dir: %s' % scene)

    # 1. probe + frames ------------------------------------------------------
    info = probe_video(video, r)
    r.write('video: %dx%d %.3f fps (%s) %.2fs %d bytes' % (info['width'], info['height'], info['fps'], info['rate'], info['duration'], info['size']))
    if args.native_frames and not args.fps:
        rate = info['avg_rate']
        fps_val = info['avg_fps'] or info['fps']
        extract_cmd = [FFMPEG, '-y', '-loglevel', 'error']
        if args.duration:
            extract_cmd += ['-t', str(args.duration)]
        extract_cmd += ['-i', video, '-map', '0:v:0', '-fps_mode', 'passthrough']
    else:
        rate = args.fps if args.fps else info['rate']
        fps_val = float(rate.split('/')[0]) / float(rate.split('/')[1]) if '/' in str(rate) else float(rate)
        extract_cmd = [FFMPEG, '-y', '-loglevel', 'error']
        if args.duration:
            extract_cmd += ['-t', str(args.duration)]
        extract_cmd += ['-i', video, '-map', '0:v:0', '-vf', 'fps=%s' % rate]
    if args.frames:
        extract_cmd += ['-frames:v', str(args.frames)]
    extract_cmd += ['-qscale:v', '2', images / 'frame_%06d.jpg']
    r.run(extract_cmd, 'extract frames')
    n_frames = len(list(images.glob('frame_*.jpg')))
    r.write('extracted frames: %d (fps %s %.3f%s%s)' % (n_frames, rate, fps_val, ', native frames' if args.native_frames and not args.fps else '', ', first %ss only' % args.duration if args.duration else ''))
    if n_frames < 2:
        raise SystemExit('Too few frames extracted')

    # 1b. COLMAP masks: white (object) -> black/0 (ignored), rest -> white/255 (kept)
    mask_path = None
    if args.mask_dir:
        from PIL import Image
        mdir = Path(args.mask_dir)
        cdir = scene / 'masks'
        cdir.mkdir(parents=True, exist_ok=True)
        covered = []
        for i in range(1, n_frames + 1):
            src = None
            for cand in (mdir / ('%05d' % (i - 1 + args.mask_offset)) / '0.png',
                         mdir / ('%05d.png' % (i - 1 + args.mask_offset)),
                         mdir / ('frame_%06d.png' % i)):
                if cand.is_file():
                    src = cand
                    break
            if src is None:
                raise SystemExit('Mask not found for frame %d in %s' % (i, mdir))
            m = np.array(Image.open(src).convert('L'))
            img = Image.open(images / ('frame_%06d.jpg' % i))
            if m.shape != (img.height, img.width):
                m = np.array(Image.fromarray(m).resize((img.width, img.height), Image.NEAREST))
            if args.mask_grow > 0:
                import cv2
                k = 2 * args.mask_grow + 1
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
                m = cv2.dilate(m, kernel)
            keep = np.where(m > 127, 0, 255).astype(np.uint8)  # person -> 0 (ignore), background -> 255
            covered.append(float((m > 127).mean()))
            Image.fromarray(keep, mode='L').save(cdir / ('frame_%06d.jpg.png' % i))
        mask_path = cdir
        r.write('masks: %d files from %s -> %s (excluded area mean %.1f%%, min %.1f%%, max %.1f%%)' % (
            n_frames, mdir, cdir, 100 * float(np.mean(covered)), 100 * float(np.min(covered)), 100 * float(np.max(covered))))

    # 2. features + matching (GPU) ------------------------------------------
    db = scene / 'database.db'
    feat_cmd = [COLMAP, 'feature_extractor', '--database_path', db, '--image_path', images,
                '--ImageReader.single_camera', '1', '--ImageReader.camera_model', 'SIMPLE_RADIAL']
    if mask_path:
        feat_cmd += ['--ImageReader.mask_path', mask_path]
    feat_cmd += ['--FeatureExtraction.use_gpu', '1', '--FeatureExtraction.max_image_size', str(args.max_size),
                 '--SiftExtraction.max_num_features', '8192']
    if args.peak_threshold:
        feat_cmd += ['--SiftExtraction.peak_threshold', str(args.peak_threshold)]
    r.run(feat_cmd, 'feature_extractor')
    r.run([COLMAP, 'sequential_matcher', '--database_path', db, '--FeatureMatching.use_gpu', '1',
           '--SequentialMatching.overlap', str(args.overlap), '--SequentialMatching.quadratic_overlap', '1',
           '--SequentialMatching.loop_detection', '0'], 'sequential_matcher')

    # 3. SfM: global_mapper (GLOMAP), fallback to incremental mapper --------
    sparse_g = scene / 'sparse_global'
    sparse_i = scene / 'sparse_incremental'
    sparse_g.mkdir(exist_ok=True)
    model_dir = None
    used = None
    if args.mapper in ('auto', 'global'):
        gdb = scene / 'database_global.db'
        shutil.copyfile(db, gdb)
        r.run([COLMAP, 'view_graph_calibrator', '--database_path', gdb], 'view_graph_calibrator', check=False)
        r.run([COLMAP, 'global_mapper', '--database_path', gdb, '--image_path', images, '--output_path', sparse_g,
               '--GlobalMapper.num_threads', str(args.threads), '--GlobalMapper.min_model_size', '3'], 'global_mapper', check=False)
        models = [p for p in sparse_g.iterdir() if p.is_dir() and (p / 'images.bin').exists()]
        if models:
            model_dir = pick_best_model(models, r)
            used = 'global'
            if len(models) > 1:
                r.write('global_mapper made %d models, using the largest: %s' % (len(models), model_dir.name))
        else:
            r.write('[global_mapper] no model produced')
    if model_dir is None and args.mapper in ('auto', 'incremental'):
        if args.mapper == 'auto':
            r.write('[fallback] global_mapper failed -> incremental mapper on database.db copy')
        sparse_i.mkdir(exist_ok=True)
        idb = scene / 'database_incremental.db'
        shutil.copyfile(db, idb)
        r.run([COLMAP, 'mapper', '--database_path', idb, '--image_path', images, '--output_path', sparse_i,
               '--Mapper.num_threads', str(args.threads), '--Mapper.min_num_matches', '15'], 'mapper (incremental)')
        models = [p for p in sparse_i.iterdir() if p.is_dir() and (p / 'images.bin').exists()]
        if not models:
            raise SystemExit('incremental mapper produced no model - check %s' % r.log_path)
        model_dir = pick_best_model(models, r)
        used = 'incremental'
        if len(models) > 1:
            r.write('incremental mapper made %d models, using the largest: %s' % (len(models), model_dir.name))
    if model_dir is None:
        raise SystemExit('SfM failed - check %s' % r.log_path)

    # 4. analysis + TXT conversion --------------------------------------------
    r.run([COLMAP, 'model_converter', '--input_path', model_dir, '--output_path', model_dir, '--output_type', 'TXT'], 'model_converter TXT')
    an = subprocess.run([str(COLMAP), 'model_analyzer', '--path', str(model_dir)], capture_output=True, text=True, env=r.env)
    r.f.write(an.stdout + an.stderr)
    m = re.search(r'Mean reprojection error:\s*([0-9.]+)px', an.stdout + an.stderr)
    err = float(m.group(1)) if m else None
    stats = analyze_model(model_dir)
    stats['reproj_px'] = err
    stats['mapper'] = used
    stats['extracted_frames'] = n_frames
    stats['fps'] = fps_val
    stats['video'] = video.name
    (scene / 'result.json').write_text(json.dumps(stats, indent=2), encoding='utf-8')
    r.write('model: %s' % model_dir)
    r.write('registered %d / %d frames, range %s, contiguous=%s, points=%d, reproj=%s px, jumps=%s' % (
        stats['registered'], n_frames, stats.get('frame_list'), stats.get('contiguous'), stats['points'], err, stats.get('jumps')))

    # 5. Blender .blend --------------------------------------------------------
    r.run([BLENDER, '--background', '--factory-startup', '--python', BLENDER_SCRIPT, '--', ADDON_ZIP, model_dir, images, blend, repr(fps_val)],
          'blender_make')
    r.write('[total] %.1fs' % (time.time() - t_all))
    r.write('BLEND: %s' % blend)
    r.f.close()
    print('RESULT %s registered=%d/%d points=%d reproj=%s frames=%s blend=%s time=%.0fs' % (
        stem, stats['registered'], n_frames, stats['points'], err, stats.get('frame_list'), blend, time.time() - t_all), flush=True)

    if not args.no_open:
        subprocess.Popen([BLENDER, str(blend)], creationflags=0x00000008 | 0x00000200, close_fds=True)
        print('[track] Blender GUI opened', flush=True)


if __name__ == '__main__':
    main()
