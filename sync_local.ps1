$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1. Подтягиваем актуальный main, чтобы не словить конфликт при push
git pull --rebase origin main

# 2. Проверяем, есть ли свежий входящий файл (например, из экспорта или парсера)
$incoming = Join-Path $PSScriptRoot "scripts\incoming_live.json"
if (-not (Test-Path $incoming)) {
    Write-Host "Нет scripts\incoming_live.json — пропускаю merge, кэш не трогаю."
    exit 0
}

# 3. Мержим в netschool_cache.json (добавление / обновление / удаление)
python scripts\merge_grades.py netschool_cache.json $incoming netschool_cache.json

# 4. Коммитим и пушим только если реально были изменения
git add netschool_cache.json
$diff = git status --porcelain netschool_cache.json
if ([string]::IsNullOrWhiteSpace($diff)) {
    Write-Host "Изменений в netschool_cache.json нет."
    exit 0
}

git commit -m "chore: sync netschool grades cache (local)"
git push origin main
