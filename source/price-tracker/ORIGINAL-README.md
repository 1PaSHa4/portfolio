# PC Price Tracker

Локальный Python-проект для ежедневного мониторинга цен на комплектующие ПК в DNS, Wildberries и Ozon. Проект хранит историю в SQLite и генерирует новый Excel-файл `output/pc_price_tracker_generated.xlsx`. Оригинальный `pc_price_tracker.xlsx` используется только как референс структуры и оформления.

## Что отслеживается

По умолчанию в `config.yml` настроены группы:

- `GPU_5070TI`: RTX 5070 Ti, GeForce RTX 5070 Ti, 5070 Ti.
- `GPU_5080`: RTX 5080, GeForce RTX 5080, 5080.
- `CPU_14600KF`: Intel Core i5-14600KF.
- `CPU_7800X3D`: AMD Ryzen 7 7800X3D.
- `CPU_9800X3D`: AMD Ryzen 7 9800X3D.

Фильтр исключает ноутбуки, б/у и уценку, аксессуары, крепления, водоблоки, пустые коробки, наклейки, услуги, ремонт, гарантии и похожий мусор.

## Установка

1. Установите Python 3.11 или новее с [python.org](https://www.python.org/downloads/windows/). При установке отметьте `Add python.exe to PATH`.
2. Откройте PowerShell в папке проекта:

```powershell
cd <project-directory>
```

3. Создайте и активируйте виртуальное окружение. Важно: используйте Python 3.11+, например установленный launcher `py -3.12`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

4. Установите зависимости:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
```

## Запуск

Собрать цены и записать их в SQLite:

```powershell
python -m pc_price_tracker scrape
```

Обновить Excel из уже собранной базы:

```powershell
python -m pc_price_tracker export
```

Импортировать цены из CSV и сразу обновить Excel:

```powershell
python -m pc_price_tracker import-csv --export-after-import
```

Сделать полный цикл:

```powershell
python -m pc_price_tracker run
```

Сделать полный цикл через обычный видимый браузер Playwright:

```powershell
python -m playwright install chromium
python -m pc_price_tracker run --browser
```

В этом режиме откроется Chromium. Скрипт сам переходит в поиск DNS/Wildberries/Ozon, скроллит выдачу и пытается собрать карточки из уже загруженной страницы. Если магазин показывает CAPTCHA, логин, `403`, `429` или другую защитную страницу, проект ждет `human_check_seconds` секунд, чтобы вы могли вручную пройти обычную проверку в открытом браузере. Если страница все равно защищена, магазин пропускается.

Также можно запустить `run_price_tracker.bat`.

Для браузерного режима можно запустить `run_price_tracker_browser.bat`.

## Где лежат данные

- SQLite: `data/price_history.sqlite`
- CSV для ручного/полуавтоматического импорта: `data/manual_prices.csv`
- Excel: `output/pc_price_tracker_generated.xlsx`

Excel содержит листы `Dashboard`, `Current_Best`, `Candidates`, `Price_Log`, `Settings`, `How_to_use`. В `Dashboard`, `Current_Best` и `Price_Log` включена подсветка роста и падения цен.

## Настройка `config.yml`

В `config.yml` меняются:

- группы товаров и алиасы поиска;
- `include_regex`, `include_all`, `include_any`, `exclude`;
- магазины и включение/отключение каждого магазина;
- лимит результатов на магазин;
- региональные параметры;
- целевые цены `target_price`.

Файл записан в JSON-совместимом YAML: это обычный YAML-файл, который также можно прочитать без PyYAML в минимальном окружении.

## Ежедневный запуск в Windows Task Scheduler

1. Откройте `Task Scheduler`.
2. Выберите `Create Basic Task`.
3. Trigger: `Daily`.
4. Action: `Start a program`.
5. Program/script: `<project-directory>\run_price_tracker.bat`.
6. Start in: `<project-directory>`.

## Ограничения парсинга

Wildberries обычно отдает публичный JSON поиска, поэтому этот источник самый стабильный.

DNS и Ozon могут менять верстку, региональные настройки или возвращать защитную страницу. Проект не обходит CAPTCHA, авторизацию, антибот-защиту и прокси-ограничения. Если магазин сейчас не удается стабильно прочитать, scraper пишет предупреждение в лог и остальные магазины продолжают работу.

Если магазин поменял структуру сайта, обновите соответствующий scraper в `src/pc_price_tracker/scrapers/`. Начинайте с публичных JSON/API-ответов, если они доступны, и только затем рассматривайте Playwright как локальный браузерный fallback.

## Browser-assisted режим

Настройки браузерного режима лежат в секции `browser` файла `config.yml`:

- `headless`: `false`, чтобы браузер был видимым.
- `profile_dir`: папка профиля браузера. Сессия сохраняется между запусками.
- `scroll_steps`: сколько раз прокручивать выдачу.
- `human_check_seconds`: сколько ждать, если сайт показывает защитную страницу.

Команды:

```powershell
python -m playwright install chromium
python -m pc_price_tracker scrape --browser
python -m pc_price_tracker run --browser
```

Этот режим не является обходом защиты: он работает только с тем, что сайт сам загрузил в обычном браузере.

Если один магазин стабильно отдает `403`, можно временно запускать только остальные:

```powershell
python -m pc_price_tracker run --browser --stores wildberries,ozon
python -m pc_price_tracker run --browser --stores wildberries
```

## Резервный путь: CSV-импорт

Если DNS, Ozon или Wildberries возвращают `401`, `403` или `429`, можно заносить найденные карточки в `data/manual_prices.csv`, а проект все равно будет вести историю и строить Excel.

Минимальные колонки:

- `group_id`: например `GPU_5070TI`, `GPU_5080`, `CPU_14600KF`, `CPU_7800X3D`, `CPU_9800X3D`.
- `store`: `DNS`, `Wildberries`, `Ozon` или другой источник.
- `title`: название карточки.
- `price`: цена числом.
- `url`: ссылка на карточку.

Остальные колонки опциональны: `vendor`, `old_price`, `in_stock`, `seller`, `external_id`, `checked_at`.

После заполнения CSV:

```powershell
python -m pc_price_tracker import-csv --export-after-import
```

## Тесты

```powershell
python -m pytest
```

Если `pytest` еще не установлен:

```powershell
python -m pip install pytest
python -m pytest
```
