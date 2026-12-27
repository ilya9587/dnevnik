# SmartDiary (GitHub Pages)

Готовый комплект для публикации дневника на GitHub Pages с офлайн-резервом в браузере (Service Worker + `localStorage`).

## Файлы в архиве
- `index.html` — интерфейс дневника (подключены `schedule.json`, `netschool_cache.json`, резерв в `localStorage` и регистрация `sw.js`).
- `schedule.json` — расписание звонков и уроков (1 смена).
- `netschool_cache.json` — оценки по триместрам (`1`, `2`, `3`) и домашние задания из NetSchool.
- `sw.js` — Service Worker для офлайн-открытия сайта.

## Как залить на GitHub Pages
1. Создай репозиторий на GitHub (для личных оценок лучше выбрать **Private**).
2. Распакуй архив и загрузи в корень репозитория: `index.html`, `schedule.json`, `netschool_cache.json`, `sw.js`.
3. В репозитории открой **Settings -> Pages** и включи публикацию из ветки `main` (папка `/`).

## Авто-сверка оценок (добавление, изменение, удаление)
- `scripts/merge_grades.py` — сравнивает свежий снимок из NetSchool с `netschool_cache.json`: добавляет новые оценки, обновляет изменённые и удаляет те, что учитель стёр.
- `scripts/incoming_sample.json` — пример снимка с оценками во 2-м триместре.
- `.github/workflows/sync-diary.yml` — запускает сверку по расписанию или вручную через **Actions -> Sync NetSchool Cache -> Run workflow** и коммитит обновлённый `netschool_cache.json`.
