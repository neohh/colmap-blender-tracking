# Инструкция: прогнать видео через COLMAP → Blender

Рабочая папка: `Z:\Work\VFX_Program\COLMAP Tracking\TRACKING_GLOBAL\`
(отдельная от старой `TRACKING`, здесь новый процесс на COLMAP 4.2.1 + global_mapper = GLOMAP).

## Что где лежит

| Папка | Что там |
|---|---|
| `01 COLMAP` | COLMAP 4.2.1 (Windows, CUDA, `bin\colmap.exe`), умеет `global_mapper` (бывший GLOMAP) |
| `02 VIDEOS` | **сюда кладётся видео для обработки** (старое убираем, в папке должно лежать то, что трекаем) |
| `03 FFMPEG` | ffmpeg / ffprobe (нарезка кадров) |
| `04 SCENES` | результаты по каждому видео: `<имя>\images\`, `database.db`, `sparse_global\0\`, `<имя>_tracked.blend`, `pipeline.log`, `result.json` |
| `05 SCRIPT` | `track_video.py` (весь процесс), `blender_make.py` (сборка .blend), `run_track.bat`, эта инструкция |

## Как запускать (когда говорят «прогони видео через колмап»)

1. Скопировать нужное видео в `02 VIDEOS` (старое оттуда убрать).
2. Запустить одно из:
   - двойной клик по `05 SCRIPT\run_track.bat` — берёт самый свежий видеофайл из `02 VIDEOS`, после прогона открывает Blender;
   - из консоли:
     ```
     cd /d "Z:\Work\VFX_Program\COLMAP Tracking\TRACKING_GLOBAL"
     "C:\Users\maxim\.venvs\podcast-ai\Scripts\python.exe" -X utf8 "05 SCRIPT\track_video.py"
     ```
   - конкретное видео / с опциями:
     ```
     python "05 SCRIPT\track_video.py" имя_файла_или_стем --fps 24 --no-open
     ```
   Опции: `--fps N` (частота нарезки кадров, по умолчанию родной fps видео), `--overlap N` (перекрытие sequential matching, по умолчанию 15), `--max-size N` (макс. размер кадра для SIFT, по умолчанию 1920), `--threads N` (потоки маппера), `--mapper auto|global|incremental` (по умолчанию auto), `--no-open` (не открывать Blender).

## Что делает скрипт (этапы)

1. **Кадры**: `ffmpeg -vf fps=<родной fps> -qscale:v 2` → `04 SCENES\<имя>\images\frame_%06d.jpg`. Папка сцены при повторном запуске пересоздаётся с нуля.
2. **Фичи + матчинг (GPU)**: `colmap feature_extractor --ImageReader.single_camera 1 --ImageReader.camera_model SIMPLE_RADIAL --FeatureExtraction.use_gpu 1 --FeatureExtraction.max_image_size 1920 --SiftExtraction.max_num_features 8192`, затем `colmap sequential_matcher --FeatureMatching.use_gpu 1 --SequentialMatching.overlap 15 --SequentialMatching.quadratic_overlap 1 --SequentialMatching.loop_detection 0` → `database.db`.
3. **SfM** (по умолчанию `--mapper auto`):
   - сначала **глобальный GLOMAP** на копии базы `database_global.db`: `view_graph_calibrator` → `global_mapper --output_path sparse_global --GlobalMapper.num_threads <все ядра> --GlobalMapper.min_model_size 3`;
   - если `global_mapper` не выдал модель (бывает на коротких/сложных ИИ-клипах: BA схлопывает треки) — **авто-фолбэк на incremental `mapper`** на копии исходной базы `database_incremental.db` → `sparse_incremental` (там же `--Mapper.num_threads`, `--Mapper.min_num_matches 15`). Он медленнее, но устойчивее.
   Если моделей несколько — берётся самая большая (`...\<N>`). Какой маппер сработал — пишется в `result.json` (`"mapper": "global"` / `"incremental"`).
   Принудительно: `--mapper global` (только GLOMAP, без фолбэка) или `--mapper incremental`.
4. **Анализ**: `colmap model_converter --output_type TXT` (получаем `points3D.txt`/`images.txt`), `colmap model_analyzer`, сводка в `result.json` (зарегистрировано кадров, точки, ошибка репроекции, скачки камеры).
5. **Blender** (`blender.exe --background --factory-startup --python 05 SCRIPT\blender_make.py`):
   - ставит и включает аддон `photogrammetry_importer.zip` (Photogrammetry Importer 3.2.1);
   - импортирует модель COLMAP: `Animated Camera` (ключи на исходных номерах кадров), камеры-помощники `frame_XXXXXX_cam`, точки;
   - точки красятся в их RGB и показываются цветными шариками через Geometry Nodes (радиус = 0.0035 от протяжённости пути камеры, в пределах 0.02–0.12);
   - камере ставится фоновая последовательность кадров (видео) — в `Camera View` видно плейт;
   - коллекция `Cameras` (камеры по кадрам) скрыта из вьюпорта и рендера;
   - сцена: кадры 1..N, fps = родной fps видео, разрешение под видео, клиппинг 0.01–100000;
   - сохраняется `04 SCENES\<имя>\<имя>_tracked.blend`, затем открывается Blender с этим файлом (если не `--no-open`).

## Результат

- `04 SCENES\<имя>\<имя>_tracked.blend` — готовый файл для Blender.
- `04 SCENES\<имя>\sparse_global\0\` — модель COLMAP (bin + txt).
- `04 SCENES\<имя>\pipeline.log` — полный лог всех этапов, `result.json` — краткая сводка.

## Сцена .blend: риг, ориентация мира, перспектива

- `Animated Camera` и `Mesh Point Cloud` привязаны (parent) к пустышке **`SCENE_RIG`** (empty, тип Arrows). Крутишь/двигаешь/масштабируешь `SCENE_RIG` — едет вся реконструкция (камера вместе с плейтом и облако точек). Обнулишь трансформ рига (Alt+G, Alt+R) — вернётся исходный COLMAP-мир.
- `SCENE_RIG` уже развёрнут в нормальный мир: **+Z = верх** (средний вектор «вверх» камер по кадрам → +Z), **средний взгляд камер → −Y**, **начало координат = позиция камеры на первом кадре** (кадр 30). Масштаб — единицы COLMAP (1 ед. ≈ условно; можно масштабировать риг).
- Выравнивание — **автоматическая эвристика по позам камер** (код в `blender_make.py`, блок 5a), не ручная и не по картинке: `u = normalize(mean(R_i·(0,1,0)))` → `q1 = u.rotation_difference(+Z)`; средний взгляд после `q1` → горизонталь `h` → поворот вокруг Z на `atan2(−h.x, −h.y)`; `loc = −R_align·p0`. В логе сборки печатается `mean camera-up.z` (≈0.97 = норма; меньше — камера реально кренится/наклонена). Ограничения: постоянный крен камеры за клип наследуется миром (лечится поворотом `SCENE_RIG`), пол/горизонт не ищется.
- Камера: `lens = f_px * 36 / max(w,h)` (36 мм сенсор, sensor_fit AUTO = по большей стороне кадра) — напр. 1467 px при 720×1280 → 41.26 мм; разрешение рендера 720×1280, 100%, fps = fps видео. Угловая дисторсия COLMAP (k) в камере Blender не моделируется (для 0.07—0.18 небольшая; для точного рендера — undistort в COLMAP или Lens Distortion в композиторе).
- Как ставить болванки: включить Camera View (Numpad 0), добавлять кубы/сферы в мировых координатах (Z — верх), выравнивать по земле/стенам из облака точек; если нужно двигать группу объектов — выделить и привязать к отдельной пустышке/к `SCENE_RIG`.
- fSpy (если нужна ручная разметка осей/горизонта по линиям комнаты): работает по одному кадру; сохранить кадр PNG, в fSpy две точки схода + ось, экспорт `.fspy`, в Blender импорт аддоном fSpy → даёт Empty с позой камеры. С COLMAP-камерой напрямую не суммируется (разные фокалы/позы), использовать как ориентир для осей или вместо COLMAP для статичных планов.

## Маска (исключить человека/объект из трекинга)

- COLMAP: **чёрное (0) = игнорировать, белое (255) = использовать**. Маска Sammie-Roto (белое = человек) инвертируется скриптом автоматически: человек → 0, фон → 255, файлы кладутся в `04 SCENES\<сцена>\masks\frame_000001.jpg.png`.
- Запуск с маской (папка `temp\masks` Sammie, внутри `00000\0.png`, `00001\0.png`, ... — 0-based по кадрам видео):
  ```
  python "05 SCRIPT\track_video.py" имя_видео --duration 5 --mask-dir "Z:\Work\VFX_Program\Sammie-Roto-2-main\temp\masks" --overlap 30 --peak-threshold 0.003 --scene имя_сцены --no-open
  ```
- `--duration N` — первые N секунд; `--mask-offset N` — если первая маска соответствует не первому кадру; `--mask-grow N` — раздуть исключаемую область на N px (по умолчанию 0); `--peak-threshold` — порог SIFT (0.003 = больше признаков); `--overlap` — перекрытие матчинга (30 для 30 fps).
- Опыт на `video_2026-12-22_02-53-46` (5 с, 720×1280, маска человека ~38% кадра): маску **раздувать не надо** — grow 0 дал 122 кадра (30–151) без скачков; grow 3 → 54 кадра, grow 6 → 31, grow 10 → 17, grow 20 → 22/глобал со скачками. Сцена `orig_mask_5s_clean` — лучший результат.
- `pick_video` берёт самый свежий файл из `02 VIDEOS`: если туда положить превью/маску (`маска человека.mp4`), скрипт возьмёт его — держать в `02 VIDEOS` только нужное видео или указывать имя явно.
- После трекинга выбирается модель с максимальным числом зарегистрированных кадров (`pick_best_model`).

## Ориентиры по времени (RTX 5080, Ryzen 7 9700X)

- 338 кадров 1920×1080: фичи ~10 с, матчинг ~17 с, `view_graph_calibrator` ~10 с, `global_mapper` ~280 с (≈5 мин всего).
- 124 кадра 608×1088 (`pub_natural_grade`): фичи ~3 с, матчинг ~4 с, `global_mapper` упал за 21 с → фолбэк на incremental `mapper` ~140 с; всего ~3 мин.
- `global_mapper` — CPU (Ceres без cuDSS в сборке), фичи/матчинг — GPU.

## Если что-то пошло не так

- Смотреть `04 SCENES\<имя>\pipeline.log` (последние строки скрипт печатает сам при ошибке этапа).
- `registered` сильно меньше числа кадров / модель развалилась: мало текстуры/движения, сильный блюр/тёмные кадры, движущийся объект занимает большую часть кадра, или камера только вращается вокруг оси (тогда нужен tripod-подход). Можно уменьшить `--max-size` или поднять `--overlap`, попробовать другой `--fps` (например 12–15 для длинных роликов).
- Если в кадре есть крупный движущийся объект — его лучше замаскировать (COLMAP `--ImageReader.mask_path` не подключён в скрипте; можно добавить при необходимости).
- Старые папки `TRACKING` и `TRACKING\colmap-4.2.1-x64-windows-cuda` — прежний процесс, скрипт их не трогает.
- Blender: `C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe` (5.3.1). Аддон лежит копией в `05 SCRIPT\photogrammetry_importer.zip`.
