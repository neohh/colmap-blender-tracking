# colmap-blender-tracking

Однокомандный пайплайн: **видео → COLMAP 4.2.1 (`global_mapper` = GLOMAP) → готовый `.blend`** с решённой камерой, плейтом и облаком точек. Для VFX: трек камеры → Blender → расстановка 3D-болванок/объектов.

- **COLMAP 4.2.1** (CUDA): SIFT + sequential matching на GPU, `view_graph_calibrator` + `global_mapper` (GLOMAP), авто-фолбэк на incremental `mapper`, если глобальный не выдал модель.
- **Маски**: исключение движущегося объекта (человека) из трекинга маской из Sammie-Roto (или любой папки с PNG-кадрами масок); инверсия под COLMAP, опциональное раздутие, нарезка первых N секунд.
- **Blender**: аддон Photogrammetry Importer, анимированная камера с фоновой последовательностью кадров, цветное облако точек (Geometry Nodes), камера с правильным `lens` (f_px → мм).
- **`SCENE_RIG`**: пустышка-родитель для камеры и облака точек; мир автоматически выровнен (**+Z = верх**, средний взгляд → −Y, origin = первая камера). Крутишь/двигаешь/масштабируешь пустышку — едет вся реконструкция. Обнулил пустышку — исходный COLMAP-мир.

## Требования

- Windows, NVIDIA GPU с CUDA, Python 3.10+ (`pip install numpy pillow opencv-python`)
- Blender 3.2+ (проверено на 5.3.1); путь через `BLENDER=...` или стандартную установку
- COLMAP 4.2.1 CUDA, FFmpeg, аддон Photogrammetry Importer — качает `setup.ps1`
- ~1 ГБ на инструменты + место под кадры/сцены

## Установка

```powershell
git clone https://github.com/neohh/colmap-blender-tracking.git
cd colmap-blender-tracking
powershell -ExecutionPolicy Bypass -File .\setup.ps1
pip install numpy pillow opencv-python
```

`setup.ps1` кладёт COLMAP в `01 COLMAP\`, FFmpeg в `03 FFMPEG\`, собирает `05 SCRIPT\photogrammetry_importer.zip`, создаёт `02 VIDEOS\` и `04 SCENES\`.

## Запуск

```powershell
# 1) положить видео в 02 VIDEOS\  (берётся самый свежий файл, или укажи имя/стем)
# 2) запустить:
05 SCRIPT\run_track.bat
# или
python "05 SCRIPT\track_video.py" моё_видео --no-open
```

С маской объекта (например, из Sammie-Roto `temp\masks`, где белое = человек) и только первые 5 секунд:

```powershell
python "05 SCRIPT\track_video.py" моё_видео --duration 5 --mask-dir "путь\к\temp\masks" --overlap 30 --peak-threshold 0.003 --scene my_shot_mask5s
```

Результат: `04 SCENES\<сцена>\<сцена>_tracked.blend` (+ `sparse_*`, `pipeline.log`, `result.json`). Скрипт сам откроет Blender (если не `--no-open`).

## Опции `track_video.py`

| Опция | Что делает |
|---|---|
| `--fps N` | частота нарезки кадров (по умолчанию родной fps видео) |
| `--duration S`, `--frames N` | обработать только первые S секунд / N кадров |
| `--mask-dir DIR` | папка масок `<DIR>/00000/0.png …` (белое = исключаемый объект) |
| `--mask-offset N`, `--mask-grow N` | сдвиг нумерации масок; раздутие исключаемой маски на N px (по умолчанию 0) |
| `--overlap N` | перекрытие sequential matching (15 по умолчанию; 30 для 30 fps с маской) |
| `--peak-threshold X` | порог SIFT (0.00667 по умолчанию; 0.003 → больше признаков) |
| `--max-size N` | макс. размер кадра для SIFT (1920; `-1` = оригинал) |
| `--threads N` | потоки маппера (по умолчанию все ядра) |
| `--mapper auto\|global\|incremental` | `auto` = GLOMAP, при неудаче incremental |
| `--scene NAME` | имя папки сцены в `04 SCENES` |
| `--no-open` | не открывать Blender после сборки |

## Что получается в `.blend`

- `SCENE_RIG` — empty, родитель камеры и облака точек; несёт выравнивание мира.
- `Animated Camera` — ключи на исходных номерах кадров, фон-плейт (MOVIE_CLIP из `images`), focal/lens и разрешение под видео.
- `Mesh Point Cloud` — разреженное облако COLMAP, точки окрашены в RGB и отрисованы шариками (Geometry Nodes).
- Коллекция `Cameras` (камеры по кадрам) скрыта из вьюпорта/рендера.

Подробности, нюансы и разбор проблем — в [`05 SCRIPT/INSTRUCTION.md`](05 SCRIPT/INSTRUCTION.md).

## Как выровнен мир (`SCENE_RIG`)

Полностью автоматически по позам камер (`blender_make.py`, функция — блок `5a`):

1. `u = normalize(mean(R_i · (0,1,0)))` — средний «верх» камер; `q1 = u.rotation_difference(+Z)`.
2. Средний взгляд камер `f_i = R_i · (0,0,−1)`, после `q1` берётся горизонтальная часть → `h`; поворот вокруг Z на `atan2(−h.x, −h.y)` → `h → (0,−1,0)`.
3. `loc = −R_align · p0`, где `p0` — позиция камеры на первом кадре (origin = первая камера).
4. `SCENE_RIG.matrix_world = T(loc) @ R_align`; дети привязаны с `matrix_parent_inverse = Identity`, т.е. их локальные координаты = COLMAP-мир.

Ограничения: если камера весь клип снята с постоянным креном/наклоном, мир унаследует его (правится поворотом `SCENE_RIG`); пол/горизонт не оценивается — origin в первой камере. Дисторсия COLMAP (`k`) в камеру Blender не переносится.

## Структура

```
01 COLMAP\      COLMAP 4.2.1 CUDA (setup.ps1)
02 VIDEOS\      входные видео
03 FFMPEG\      ffmpeg/ffprobe (setup.ps1)
04 SCENES\      результаты по сценам
05 SCRIPT\      track_video.py, blender_make.py, run_track.bat, INSTRUCTION.md
setup.ps1
```

## Благодарности

- [COLMAP](https://colmap.github.io/) / GLOMAP (Pan et al., ECCV 2024) — SfM
- [Blender-Addon-Photogrammetry-Importer](https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer) (S. Bullinger) — импорт COLMAP в Blender
- [FFmpeg](https://ffmpeg.org/), [Sammie-Roto 2](https://github.com/Zarxrax/Sammie-Roto-2) (маски)
