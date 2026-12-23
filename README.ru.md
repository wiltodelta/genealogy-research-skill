# genealogy-research-skill

от [Виктора Кузнецова](https://wiltodelta.com/) · [Страница проекта](https://wiltodelta.com/projects/genealogy-research-skill/) · [English (README.md)](README.md)

Ищите предков в архивных записях и сохраняйте источник каждого события в GEDCOM. Навык работает с Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot и Grok Build.

## Какой Пётр Ветров попал в дерево?

В вымышленной семье известно, что Пётр Иванович Ветров родом из Сосновки. В метрической книге за 1892 год нашлись два Петра Ветрова.

| Лист | Дата рождения по записи | Родители | Откуда отец |
| --- | --- | --- | --- |
| [14](tests/fixtures/sample_htr_page.txt) | 12 марта | Иван и Марфа | Сосновка |
| [15](tests/fixtures/folio_15.txt) | 8 мая | Павел и Дарья | Заречная |

Поиск по расшифровкам рукописи находит Вѣтровъ по запросу Ветров. На листе 14 читаем «Иванъ Вѣтровъ» и «Марѳа Васильева». На настоящем скане сверьте почерк писаря в соседних строках, особенно букву ѳ в имени Марфа. Здесь обе расшифровки учебные.

На листе 14 совпадают отчество и село. На листе 15 другие родители и дата рождения. Оставляем вторую запись отдельно. Для независимой проверки поищите запись о браке Петра и Елены с именем отца жениха.

В [учебном GEDCOM](tests/fixtures/sample_family.ged) у Петра (`@I1@`) заменяем примерный год точной датой и указываем фонд, опись, дело и лист прямо у события. Записи о браке и сыне в дереве взяты из других событий примера.

```diff
 1 BIRT
-2 DATE ABT 1892
+2 DATE 12 MAR 1892
 2 PLAC Sosnovka, Synthetic Uezd
+2 SOUR @S1@
+3 PAGE f. 10, op. 1, d. 5, l. 14
```

```mermaid
flowchart TD
    P["Пётр Ветров"] --> A["Алексей Ветров"]
    E["Елена Громова"] --> A
```

### Установка и проверка примера

Для [установки навыка](#установка-навыка) выберите один способ. Сам пример можно запустить без агента с Git и Python 3.11 или новее.

```bash
git clone https://github.com/wiltodelta/genealogy-research-skill.git
cd genealogy-research-skill
python3 scripts/htr_search.py --term Ветров tests/fixtures/sample_htr_page.txt tests/fixtures/folio_15.txt
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out atlas.html
```

Поиск выдаст оба листа. Проверка читает готовый GEDCOM. Предупреждение о рождении без источника относится к скрытой персоне `@I4@`. Откройте `atlas.html` в браузере и перейдите от Алексея к Петру, чтобы увидеть ссылку на лист 14.

Навык также помогает сравнивать совпадения ДНК и искать источники по Российской империи, бывшему СССР, в том числе Украине, Беларуси, странам Балтии, Молдове, Кавказу и Средней Азии, а также по диаспоре.

## Как пользоваться в диалоге с агентом

После установки откройте отдельную папку для вашего семейного дерева (вне этого репозитория) и напишите агенту — можно прямо на русском:

- **Старт с нуля из текста (без GEDCOM и ДНК):**
  > *«Мой прадед Пётр Ветров жил в селе Сосновка (Воронежская губерния), родился около 1892 года. Создай канонический GEDCOM 5.5.1, пройди все открытые онлайн-архивы по циклу до границы доступных в интернете данных, а порталы с логином/капчей/оплатой собери в очередь для совместного прохода».*
- **Аудит готового GEDCOM и сборка безопасного атласа для родни:**
  > *«Провалидируй `family.ged`, проверь хронологию, однофамильцев и непривязанные медиа, и собери публичный HTML-атлас с автоматическим скрытием всех живых родственников».*
- **ДНК + архивные ветки:**
  > *«Сделай родительское вычитание по нашей выгрузке Familio/MyHeritage для кита ребёнка `K1` и родителя `K2`, сгруппируй совпадения методом Лидса (90–400 cM) и свяжи главные совпадения с архивным поиском».*
- **Реставрация и деликатная колоризация исторических фото:**
  > *«Классифицируй фото из `media_manifest.json`, строго исключи архивные документы и графику, прогони двухшаговую реставрацию (ЧБ с фиксацией черт лица -> деликатный цвет) в staging с HTML-сравнением для проверки, а после одобрения обнови `restoration_manifest.json`, аватарки и атлас».*
- **Сверка истории от родственника со сканом:**
  > *«Кузен говорит, что прабабушка родилась 25 марта 1892, а в метрической книге стоит 12 марта 1892. Проведи через inbox, проверь сдвиг старого/нового стиля, сохрани обе версии без перезаписи первички и обнови журнал».*

## Быстрый старт

### Установка навыка

- **Универсально (`agentskills.io` — Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot, Grok Build, Copilot):**
  ```bash
  npx skills add wiltodelta/genealogy-research-skill
  ```
- **Claude Code (маркетплейс плагинов):**
  ```text
  /plugin marketplace add wiltodelta/genealogy-research-skill
  /plugin install genealogy-research@genealogy-research
  ```
- **Вручную через `git clone`:**
  ```bash
  # Claude Code
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.claude/skills/genealogy-research
  # Codex / OpenClaw (общий путь agentskills.io)
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.agents/skills/genealogy-research
  # OpenClaw / Clawdbot (альтернативный путь)
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.openclaw/skills/genealogy-research
  # Antigravity
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.gemini/config/skills/genealogy-research
  ```

### Локальные CLI-утилиты

Требуется Python 3.11+. Базовые утилиты используют только стандартную библиотеку; `pillow>=13.0.0` опционален для `scan_montage.py` и размеров фото, `openpyxl` + `defusedxml` — для `.xlsx` в `table_index.py`, а экстра `restoration` (`pillow`, `numpy`, `opencv-python-headless`, `google-genai`) — для `restore_photos.py`.

```bash
# Валидация GEDCOM 5.5.1 (связи, хронология, однофамильцы, группы независимости, живые)
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged

# Экспорт в Gramps XML, GEDCOM 7.0, GEDZIP (.gdz) и Gramps Package (.gpkg)
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gramps-xml --out /tmp/family.gramps.xml
python3 scripts/gedcom_tool.py bundle tests/fixtures/sample_family.ged --format gdz --out /tmp/family.gdz

# Сборка интерактивного статического HTML-атласа (живые люди скрываются автоматически)
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out /tmp/atlas.html

# Поиск по каталогу региональных источников
python3 scripts/find_sources.py --region ukraine --record parish --year 1895

# ДНК-триангуляция IBD (стандарт + Familio), ICW, фазирование и проверка трио-VCF
python3 scripts/dna_triangulate.py ibd tests/fixtures/sample_dna_segments.csv --min-cm 10
python3 scripts/dna_triangulate.py trio-vcf tests/fixtures/sample_trio.vcf

# Нечёткий поиск по дореформенной кириллице (PAGE XML, ALTO, JSON, TXT)
python3 scripts/htr_search.py tests/fixtures/sample_htr_page.txt --term "Ветров|Вѣтров"

# Непрерывное 4-эшелонное расширение графа (по умолчанию --dry-run)
python3 scripts/frontier_crawler.py status --gedcom tests/fixtures/sample_family.ged --roots I1
python3 scripts/frontier_crawler.py run --gedcom tests/fixtures/sample_family.ged --roots I1 --batch 25 --max-new 80
```

### Проверка и разработка

```bash
bash scripts/maintain.sh
```

## Лицензия и атрибуция

Распространяется под лицензией [MIT](LICENSE).

Часть каталога источников, региональных гайдов, анти-ловушек, изолированного CA-бандла для `gwar.mil.ru` и CLI-инструментов адаптирована под лицензией MIT из [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). Благодарим также [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) (Dmitrii Ilenkov) за вдохновение для отдельного чек-листа архивных запросов и возобновляемого локального OCR.

Made by [Victor Kuznetsov](https://wiltodelta.com/).
