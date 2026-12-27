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
