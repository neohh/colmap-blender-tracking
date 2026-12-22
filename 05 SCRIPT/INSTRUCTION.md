# Инструкция: видео → COLMAP (GLOMAP) → Blender

## Что где лежит

| Папка | Что там |
|---|---|
| `01 COLMAP` | COLMAP 4.2.1 (Windows, CUDA, `bin\colmap.exe`), умеет `global_mapper` (бывший GLOMAP); ставится `setup.ps1` |
| `02 VIDEOS` | **сюда кладётся видео для обработки** (лучше держать тут только то, что трекаем: скрипт без имени берёт самый свежий файл) |
| `03 FFMPEG` | ffmpeg / ffprobe (нарезка кадров); ставится `setup.ps1` |
| `04 SCENES` | результаты по сценам: `<сцена>\images\`, `masks\`, `database*.db`, `sparse_global\0\` / `sparse_incremental\N\`, `<сцена>_tracked.blend`, `pipeline.log`, `result.json` |
| `05 SCRIPT` | `track_video.py` (весь процесс), `blender_make.py` (сборка .blend), `run_track.bat`, эта инструкция |

Blender берётся из `BLENDER` (env), иначе из PATH, иначе из стандартных мест установки (`C:\Program Files\Blender Foundation`, Steam). Blender 5.3.1 проверен, нужен 3.2+.

## Как запускать

1. Скопировать нужное видео в `02 VIDEOS` (старое убрать).
2. Запустить одно из:
   - двойной клик по `05 SCRIPT\run_track.bat` — берёт самый свежий видеофайл из `02 VIDEOS`, после прогона открывает Blender;
   - из консоли:
     ```
     cd /d "<папка>\colmap-blender-tracking"
     python -X utf8 "05 SCRIPT\track_video.py"
     python -X utf8 "05 SCRIPT\track_video.py" имя_файла_или_стем --no-open
     ```
   Python для `run_track.bat`: переменная `TRACK_PYTHON` (по умолчанию `python` из PATH).

Опции `track_video.py`:

| Опция | Описание |
|---|---|
| `--fps N` | частота нарезки кадров (по умолчанию родной fps видео) |
| `--duration S` | обработать только первые S секунд |
| `--frames N` | обработать только первые N кадров |
| `--native-frames` | брать кадры 1:1 без ресемпла по fps (для VFR-видео: число кадров = числу масок; fps = avg_frame_rate; проверено на `собака.mp4`: 644 кадра, 29.36 fps) |
| `--mask-dir DIR` | папка масок `<DIR>/00000/0.png`, `00001/0.png`, … (белое = исключаемый объект) |
| `--mask-offset N` | номер папки маски, соответствующей первому кадру (по умолчанию 0) |
| `--mask-grow N` | раздуть исключаемый объект на N px (по умолчанию 0) |
| `--overlap N` | перекрытие sequential matching (15 по умолчанию) |
| `--peak-threshold X` | порог SIFT (по умолчанию 0.00667; 0.003 = больше признаков) |
| `--max-size N` | макс. размер кадра для SIFT (1920; `-1` = оригинал) |
| `--threads N` | потоки маппера (по умолчанию все ядра) |
| `--mapper auto\|global\|incremental` | `auto` (по умолчанию) = GLOMAP, при неудаче incremental; `global` — только GLOMAP; `incremental` — только incremental |
| `--scene NAME` | имя папки сцены в `04 SCENES` (по умолчанию: стем + суффиксы `_mask`, `_<S>s`) |
| `--no-open` | не открывать Blender после сборки |

## Что делает скрипт (этапы)

1. **Кадры**: `ffmpeg -t <duration> -i video -vf fps=<fps> -qscale:v 2` → `04 SCENES\<сцена>\images\frame_%06d.jpg` (с `--native-frames` — `-fps_mode passthrough`, без `-vf fps`). Папка сцены при повторном запуске пересоздаётся с нуля.
2. **Маски** (если `--mask-dir`): белое (объект) → 0 (COLMAP игнорирует), фон → 255; опционально `cv2.dilate` на `--mask-grow` px; сохраняется в `04 SCENES\<сцена>\masks\frame_%06d.jpg.png`.
3. **Фичи + матчинг (GPU)**: `colmap feature_extractor --ImageReader.single_camera 1 --ImageReader.camera_model SIMPLE_RADIAL --ImageReader.mask_path <masks> --FeatureExtraction.use_gpu 1 --FeatureExtraction.max_image_size 1920 --SiftExtraction.max_num_features 8192 [--SiftExtraction.peak_threshold X]`, затем `colmap sequential_matcher --FeatureMatching.use_gpu 1 --SequentialMatching.overlap N --SequentialMatching.quadratic_overlap 1 --SequentialMatching.loop_detection 0` → `database.db`.
4. **SfM**:
   - **global (GLOMAP)** на копии базы `database_global.db`: `view_graph_calibrator` → `global_mapper --output_path sparse_global --GlobalMapper.num_threads <все ядра> --GlobalMapper.min_model_size 3`;
   - если `global_mapper` не выдал модель — **фолбэк на incremental `mapper`** на копии исходной базы `database_incremental.db` → `sparse_incremental` (`--Mapper.num_threads`, `--Mapper.min_num_matches 15`).
   - Из всех моделей берётся та, где больше зарегистрированных кадров (`pick_best_model`). Какой маппер сработал — в `result.json` (`"mapper"`).
5. **Анализ**: `colmap model_converter --output_type TXT`, `colmap model_analyzer`, сводка в `result.json` (кадры, точки, ошибка репроекции, шаги/повороты камеры, скачки).
6. **Blender** (`blender.exe --background --factory-startup --python 05 SCRIPT\blender_make.py`):
   - ставит и включает аддон `photogrammetry_importer.zip`;
   - импортирует модель COLMAP: `Animated Camera` (ключи на исходных номерах кадров), камеры-помощники `frame_XXXXXX_cam`, точки;
   - точки красятся в RGB и показываются цветными шариками через Geometry Nodes (радиус = 0.0035 от протяжённости пути камеры, в пределах 0.02–0.12);
   - камере ставится фоновая последовательность кадров (видео) — в Camera View видно плейт;
   - коллекция `Cameras` скрыта из вьюпорта и рендера;
   - создаётся `SCENE_RIG` (см. ниже), камера и облако точек привязаны к нему;
   - сцена: кадры = диапазон зарегистрированных кадров, fps = fps видео, разрешение под видео, клиппинг 0.01–100000;
   - сохраняется `04 SCENES\<сцена>\<сцена>_tracked.blend`, затем открывается Blender (если не `--no-open`).

## Результат

- `04 SCENES\<сцена>\<сцена>_tracked.blend` — готовый файл для Blender.
- `04 SCENES\<сцена>\sparse_global\0\` или `sparse_incremental\<N>\` — модель COLMAP (bin + txt).
- `04 SCENES\<сцена>\pipeline.log` — полный лог этапов, `result.json` — сводка.

## Сцена .blend: риг, ориентация мира, перспектива

- `Animated Camera` и `Mesh Point Cloud` привязаны (parent) к пустышке **`SCENE_RIG`** (empty, Arrows). Крутишь/двигаешь/масштабируешь `SCENE_RIG` — едет вся реконструкция (камера с плейтом и облако точек). Обнулишь риг (Alt+G, Alt+R) — вернётся исходный COLMAP-мир.
- `SCENE_RIG` выровнен **автоматически по позам камер** (без ручной разметки и без анализа картинки):
  1. средний «верх» камер `u = normalize(mean(R_i · (0,1,0)))` → поворот `q1 = u.rotation_difference(+Z)`;
  2. средний взгляд `f_i = R_i · (0,0,−1)` после `q1` → горизонтальная часть `h` → поворот вокруг Z на `atan2(−h.x, −h.y)` → `h → (0,−1,0)`;
  3. origin = позиция камеры на первом кадре (`loc = −R_align · p0`);
  4. `SCENE_RIG.matrix_world = T(loc) @ R_align`, дети с `matrix_parent_inverse = Identity` (их локальные координаты = COLMAP-мир).
  В логе сборки печатается `SCENE_RIG: aligned world Z-up (mean camera-up.z = ...)`.
- Итог: **+Z = верх**, средний взгляд камер → −Y, камера на первом кадре в (0,0,0). Масштаб — единицы COLMAP (масштабируется ригом).
- Ограничения авто-выравнивания: если камера весь клип снята с постоянным креном/наклоном — мир унаследует его (довернуть `SCENE_RIG`); если камера в основном смотрит строго вверх/вниз — yaw по горизонтали не определён; пол/горизонт не ищется (origin — в камере, а не на полу). Разброс `camera-up.z` по кадрам (mean < 1) — это реальный крен/наклон камеры в кадре.
- Камера: `lens = f_px * 36 / max(w, h)` (сенсор 36 мм, `sensor_fit = AUTO` = по большей стороне кадра; напр. 1889 px при 1920×1080 → 35.4 мм, 1467 px при 720×1280 → 41.26 мм), разрешение рендера = разрешение видео, 100%, fps = fps видео. Радиальная дисторсия COLMAP (`k`) в камеру Blender не переносится (для точного рендера — undistort в COLMAP или Lens Distortion в композиторе).
- Как ставить болванки: Camera View (Numpad 0), добавлять объекты в мировых координатах (Z — верх), выравнивать по полу/стенам из облака точек. Для группы объектов — своя пустышка-родитель (Add → Empty, выделить объекты, Shift-выделить пустышку, Ctrl+P).
- fSpy (ручная разметка осей/горизонта по линиям комнаты): работает по одному кадру (2 точки схода + ось → поза/фокал); с COLMAP-камерой напрямую не суммируется — использовать как ориентир для поворота `SCENE_RIG` или для статичных планов.

## Маска (исключить человека/объект из трекинга)

- COLMAP: **чёрное (0) = игнорировать, белое (255) = использовать**. Маска Sammie-Roto (белое = человек) инвертируется скриптом: человек → 0, фон → 255.
- Формат входа `--mask-dir`: подпапки по кадрам `00000/0.png`, `00001/0.png`, … (0-based, как `temp\masks` у Sammie-Roto); также понимаются `00000.png` или `frame_000001.png`.
- Пример (Sammie-Roto, первые 5 с, 30 fps):
  ```
  python "05 SCRIPT\track_video.py" моё_видео --duration 5 --mask-dir "путь\Sammie-Roto-2-main\temp\masks" --overlap 30 --peak-threshold 0.003 --scene my_shot_mask5s --no-open
  ```
- Практика (5-секундный клип 720×1280, человек ~38% кадра, 151 кадр при 30 fps):
  - после маскирования остаётся мало признаков → поднимать чувствительность SIFT (`--peak-threshold 0.003`, `--overlap 30`); на части клипов `global_mapper` падает/даёт скачки — тогда выручает incremental (`mapper` в `result.json`).
  - **раздувать маску обычно вредно**: grow 0 → 122 кадра без скачков; grow 3 → 54, grow 6 → 31, grow 10 → 17, grow 20 → 22 (глобал со скачками). Причина: самая текстурированная часть фона часто примыкает к силуэту (шторы, края стен).
  - проверка маски без Blender: наложить ключевые точки из `database.db` на кадр (они должны быть только вне исключённой зоны).
- `pick_video` берёт самый свежий файл из `02 VIDEOS`: превью/маски-видео туда не класть или указывать имя видео явно.

## Ориентиры по времени (RTX 5080, Ryzen 7 9700X)

- 338 кадров 1920×1080 (реальная съёмка): кадры 2 с, фичи ~10 с, матчинг ~17–60 с, `view_graph_calibrator` ~10 с, `global_mapper` ~280–310 с; всего ~5–7 мин, **338/338 кадров, 29.5k точек, 0.57 px**.
- 124 кадра 608×1088 (ИИ-клип с человеком в кадре): `global_mapper` может упасть за ~20 с → авто-фолбэк на incremental.
- `global_mapper` — CPU (Ceres без cuDSS в сборке), фичи/матчинг — GPU.

## Если что-то пошло не так

- Смотреть `04 SCENES\<сцена>\pipeline.log` (последние строки скрипт печатает при ошибке этапа).
- `registered` сильно меньше числа кадров / модель развалилась / скачки в `result.json` (`jumps`): мало текстуры, блюр/пересвет/тёмные кадры, движущийся объект занимает большую часть кадра, камера в основном вращается (тогда нужен tripod-подход), ИИ-клип с «плывущей» геометрией. Что попробовать: маска объекта, `--overlap 30–45`, `--peak-threshold 0.003`, другой `--fps` (12–15 для длинных роликов), `--mapper incremental`.
- У ИИ-клипов даже при низкой ошибке репроекции возможны нефизичные фокал/дисторсия (`k` большой) и скачки камеры — проверять `result.json` (`jumps`, `cameras.params`) и смотреть облако точек.
- Проверка нескольких вариантов модели в одной сцене: `colmap model_analyzer --path <model_dir>`.
