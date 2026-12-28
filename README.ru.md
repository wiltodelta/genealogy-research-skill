# genealogy-research-skill

[![CI](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-1f3347.svg)](LICENSE)
[![Python 3.11+ stdlib core](https://img.shields.io/badge/Python-3.11%2B%20stdlib%20core-1d5b96.svg)](pyproject.toml)

от [Виктора Кузнецова](https://wiltodelta.com/) · [Живое интерактивное демо](https://wiltodelta.com/projects/genealogy-research-skill/demo/) · [Страница проекта](https://wiltodelta.com/projects/genealogy-research-skill/) · [English (README.md)](README.md) · [История версий](CHANGELOG.md)

**Доказательный AI-скилл для архивной и генетической генеалогии.** Помогает искать предков в архивах по всему миру (включая Российскую империю, бывший СССР и диаспору), считать локальную ДНК-математику и демографию, проверять доказательные цепочки в одном каноническом GEDCOM 5.5.1 и собирать интерактивный семейный HTML-атлас и веерные SVG-диаграммы с автоматическим скрытием живых родственников.

```bash
npx skills add wiltodelta/genealogy-research-skill
```

Работает в **Claude Code**, **Codex**, **Cursor**, **Antigravity**, **OpenClaw / Clawdbot**, **Grok Build** и **Gemini CLI**. Базовые CLI-скрипты написаны на **чистой стандартной библиотеке Python 3.11+** - без скрытых бинарников, без привязки к облакам, с fail-closed приватностью живых людей и CI-evals.

## Визуальные примеры (сгенерировано самими CLI-утилитами скилла)

Построено на публичном историческом дереве [Дарвин - Веджвуд](examples/darwin_wedgwood/darwin_wedgwood.ged) (1730-1943), где Чарльз Дарвин женился на двоюродной сестре Эмме Веджвуд (`Colleau F = 0.0625`, имплекс 3-го поколения `Cazes I(3) = 0.25`, `12/14` связей доказаны двумя и более независимыми источниками). Откройте [живое интерактивное демо](https://wiltodelta.com/projects/genealogy-research-skill/demo/) на `wiltodelta.com` или воспроизведите всё локально командами ниже.

| Пересечение ветвей (`--overlay collapse`) | Сила доказательств и пробелы (`--overlay gaps`) |
| --- | --- |
| ![Веерная SVG-диаграмма пересечения ветвей Дарвина-Веджвуда](assets/preview-fan-collapse.png) | ![Веерная SVG-диаграмма пробелов доказательств Дарвина-Веджвуда](assets/preview-fan-gaps.png) |

![Интерактивный статический HTML-атлас со ссылками на источники уровня листа и индикаторами доказательности](assets/preview-atlas.png)

## Зачем отдельный скилл вместо обычного чата с LLM?

| Типичная проблема в обычном чате с LLM | Как это решает `genealogy-research-skill` |
| --- | --- |
| Путает однофамильцев и выдумывает родственные связи | **Blind Record Check** (`>=2` независимых факта кроме имени), Fellegi-Sunter LLR + защита ABE от близких кандидатов и обязательный журнал `rejected-match` |
| Нужно загружать сырые ДНК-файлы на сторонние сайты | **Локальный ДНК-движок на Python**: BanyanDNA-lite, CREST/Bonsai для 2-й степени, кластеризация Лидса/Лейдена, родительское вычитание, Viterbi visual phasing, проверка трио-VCF |
| Риск случайно раскрыть данные живых родственников | **Fail-closed защита приватности**: живые люди скрываются по умолчанию в HTML-атласе, SVG fan chart и архивах `.gdz`/`.gpkg`, плюс проверка на отсутствие утечек сырых `rsID` |
| Хрупкие заметки в чате портят GEDCOM или затирают сканы | **Побайтовый lossless-патчер GEDCOM 5.5.1** с проверкой риска слияний, SHA-256 манифестом медиа и жёстким запретом ИИ-редактуры архивных документов |

## Пример разбора: какой Пётр Ветров попал в дерево?

В вымышленной семье известно, что Пётр Иванович Ветров родом из Сосновки. В метрической книге за 1892 год нашлись два Петра Ветрова.

| Лист | Дата рождения по записи | Родители | Откуда отец |
| --- | --- | --- | --- |
| [14](tests/fixtures/sample_htr_page.txt) | 12 марта | Иван и Марфа | Сосновка |
| [15](tests/fixtures/folio_15.txt) | 8 мая | Павел и Дарья | Заречная |

Поиск по расшифровкам рукописи находит `Вѣтровъ` по запросу `Ветров`. На листе 14 читаем «Иванъ Вѣтровъ» и «Марѳа Васильева». На настоящем скане сверьте почерк писаря в соседних строках, особенно букву `ѳ` в имени Марфа. Здесь обе расшифровки учебные.

На листе 14 совпадают отчество и село. На листе 15 другие родители и дата рождения - оставляем эту запись отдельно. Для независимой проверки ищем запись о браке Петра и Елены с именем отца жениха.

В [учебном GEDCOM](tests/fixtures/sample_family.ged) у Петра (`@I1@`) заменяем примерный год точной датой и указываем фонд, опись, дело и лист прямо у события:

```diff
 1 BIRT
-2 DATE ABT 1892
+2 DATE 12 MAR 1892
 2 PLAC Sosnovka, Synthetic Uezd
+2 SOUR @S1@
+3 PAGE f. 10, op. 1, d. 5, l. 14
```

### Запуск обоих примеров локально (нужны только Git и Python 3.11+)

```bash
git clone https://github.com/wiltodelta/genealogy-research-skill.git
cd genealogy-research-skill

# 1. Пример Ветровых: поиск по дореформенному HTR, валидация и атлас со скрытием живого @I4@
python3 scripts/htr_search.py --term Ветров tests/fixtures/sample_htr_page.txt tests/fixtures/folio_15.txt
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out /tmp/vetrov-atlas.html

# 2. Историческое дерево Дарвин-Веджвуд: аудит доказательств (F = 0.0625, implex = 0.25), fan chart и атлас
python3 scripts/gedcom_tool.py check examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@
python3 scripts/gedcom_tool.py fan examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@ --generations 4 --overlay collapse --out /tmp/darwin-fan.svg
python3 scripts/build_atlas.py examples/darwin_wedgwood/darwin_wedgwood.ged --places examples/darwin_wedgwood/places.json --updates examples/darwin_wedgwood/updates.json --out /tmp/darwin-atlas.html
```

## Основные возможности (v4.0)

### 1. GEDCOM 5.5.1 / 7.0, историческая демография и Proof Engine
- **Валидатор и демография** (`scripts/gedcom_tool.py`, `scripts/demography.py`): целостность ссылок, защита от циклов и `>2` био-родителей, двухуровневые биологические проверки (интервалы между рождениями, границы фертильности, нормы брачности Хайнала), индексы возрастной аккумуляции Уиппла / ABCC / Майерса, классы семей Флери-Анри (`MF/MO/EF/EO`), полнота до 1900 года и региональные пороги стабилизации фамилий.
- **Proof Engine и фактоиды** (`scripts/proof_engine.py`): аудит доказательных цепочек (`check`) с оценкой радиуса влияния, разреженный расчёт инбридинга Colleau $F$ и имплекса Cazes $I(g)$, проверка независимости источников (`factoids`), безопасные вопросы для интервью с роднёй (`questions`), калькулятор родства + Wright's $F$ + Shared cM v4 (`rel`), lossless-патчер `patch` с Merge/Edit Risk Gate, конвертер календарей (`calendar` - юлианский, григорианский, французский республиканский, еврейская гематрия, церковнославянские числа), манифест медиа с SHA-256/MD5, печатные отчёты (`ahnentafel`, `family-book`) и экспорт (`gramps-xml`, `gedcom7`, `json`, `csv`, `.gdz`, `.gpkg`).
- **Веерная SVG-диаграмма предков** (`scripts/gedcom_tool.py fan`): готовая к печати радиальная диаграмма с оверлеями `--overlay gaps|xdna|collapse` и скрытием живых по умолчанию.

### 2. Локальная ДНК-генеалогия
- **Продвинутая популяционная генетика** (`scripts/dna_triangulate.py`, `scripts/dna_advanced.py`): BanyanDNA-lite симулятор по 22 хромосомам с поправкой на пол (Bhérer) и интерференцию кроссинговера (Caballero), дискриминатор 2-й степени CREST + Bonsai (`crest-2nd`), маска pile-up ERSA 2.0 (`filter-ibd`), объединение IBD предка DRUID (`ancestor-ibd`), `hapROH` (родственный брак vs эндогамия), NPE-приоры (`npe-prior`), кластеризация ICW Louvain+Leiden (`leiden-icw`), фильтр X-ДНК (`xdna-filter`), калиброванный по Helgason Y-DNA TMRCA (`ydna-tmrca`) и 16-состояний Viterbi HMM Visual Phasing для 3 сиблингов (`visual-phase`).
- **Практические задачи**: IBD-триангуляция (стандарт, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe), метод Лидса (90-400 cM), родительское вычитание (`subtract`), совместимость Y-SNP/mtDNA и проверка трио `.vcf`/`.vcf.gz`.

### 3. Архивы всего мира, вероятностное сопоставление и IIIF
- **Мировой двухуровневый справочник** (`references/regions/INDEX.md`): маршруты по Северной Америке, Великобритании/Ирландии, Западной/Северной/Восточной Европе, бывшему СССР и Российской империи (Россия, Украина, Беларусь, Молдова, Балтия, Кавказ, Средняя Азия), Латинской Америке, Ближнему Востоку, Азии, Африке и диаспоре, плюс стандарт BCG GPS, FAN Club, протокол устной истории и связка с внешними генеалогическими MCP-серверами (Gramps, Open Archives, WikiTree, Geneanet, Geni, GEDKeeper).
- **Вероятностный record linkage** (`scripts/match_score.py`): Fellegi-Sunter LLR с частотными приорами фамилий, двухшаговое сопоставление по домохозяйству `household-rank` (IPUMS MLP / ABE-EI), защита ABE от однофамильцев, Beider-Morse (BMPM), Daitch-Mokotoff Soundex, Double Metaphone, Jaro-Winkler и 10 мировых систем именования.
- **IIIF и OCR-инструменты** (`scripts/iiif_fetch.py`, `scripts/htr_search.py`, `scripts/bulk_ocr.py`, `scripts/scan_montage.py`, `scripts/gwar.py`, `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py`, `scripts/frontier_crawler.py`): SSRF-защищённый загрузчик IIIF v2/v3 (Gallica, LOC, Vatican, Bodleian, British Library, Europeana, Polona, Riksarkivet, Digitalarkivet), поиск по дореформенной кириллице, Яндекс Архив / АИС / Память народа / GWAR, офлайн-парсер FamilySearch GedcomX и 4-эшелонный краулер Wikidata/Commons.

### 4. Интерактивный HTML-атлас, реставрация фото и работа с роднёй
- **Автономный HTML-атлас** (`scripts/build_atlas.py`): кликабельное дерево со сплошными/пунктирными линиями доказательности, фотогалерея, ссылки на источники уровня листа (`PAGE`), SVG-карта мест, военная/репрессивная хронология, лента обновлений, 3-режимный просмотрщик фото (`Оригинал | Реставрация | Цвет`) с бейджами FADGI/C2PA, строгий CSP и fail-closed скрытие живых родственников.
- **Безопасная реставрация исторических фото** (`scripts/restore_photos.py`, `references/photo-restoration.md`): классификация на 7 категорий с жёсткой блокировкой документов и графики, локальный OpenCV `baseline` или двухшаговая реставрация (ЧБ с фиксацией черт -> деликатный цвет) через HTML-ревью, без изменения оригиналов.
- **Прогрессивный UX и CI-evals** (`SKILL.md`, `references/blind-record-check.md`, `references/review-cards.md`, `evals/`): 4-путевой старт за 5 минут, итог сессии по 3 корзинам, карточки ручного ревью (Review Cards) и inbox для правок от родственников (`scripts/inbox_tool.py`).

## Как пользоваться в диалоге с агентом

После установки откройте отдельную папку для вашего семейного дерева (вне этого репозитория) и напишите агенту прямо на русском:

- **Старт с нуля из текста (без GEDCOM и ДНК):**
  > *«Мой прадед Пётр Ветров жил в селе Сосновка (Воронежская губерния), родился около 1892 года. Создай канонический GEDCOM 5.5.1, пройди открытые онлайн-архивы по циклу до границы доступных в интернете данных, а порталы с логином/капчей/оплатой собери в очередь для совместного прохода».*
- **Аудит готового GEDCOM и сборка безопасного атласа для родни:**
  > *«Провалидируй `family.ged`, проверь доказательные цепочки, однофамильцев и инбридинг, сделай веерную SVG-диаграмму `--overlay gaps` и собери публичный HTML-атлас с автоматическим скрытием живых родственников».*
- **ДНК + архивные ветки:**
  > *«Сделай родительское вычитание по выгрузке Familio/MyHeritage для кита ребёнка `K1` и родителя `K2`, сгруппируй совпадения методом Лидса/Лейдена (90-400 cM) и свяжи главные совпадения с архивным поиском».*
- **Реставрация и деликатная колоризация исторических фото:**
  > *«Классифицируй фото из `media_manifest.json`, строго исключи архивные документы и графику, прогони двухшаговую реставрацию (ЧБ с фиксацией черт лица -> деликатный цвет) в staging с HTML-сравнением для проверки, а после одобрения обнови `restoration_manifest.json`, аватарки и атлас».*

## Установка навыка

- **Универсально (`agentskills.io` - Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot, Grok Build, Copilot):**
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

### Проверка и разработка

```bash
bash scripts/maintain.sh
```

## Лицензия и атрибуция

Распространяется под лицензией [MIT](LICENSE).

Часть каталога источников, региональных гайдов, анти-ловушек, изолированного CA-бандла для `gwar.mil.ru` и CLI-инструментов адаптирована под лицензией MIT из [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). Благодарим также [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) (Dmitrii Ilenkov) за вдохновение для отдельного чек-листа архивных запросов и возобновляемого локального OCR.

Made by [Victor Kuznetsov](https://wiltodelta.com/).
