# Ensemble-команды Qbit-Ops

Команды плагина Ensemble для Orca. Team-файлы разделены по уровню задачи: чем
проще задача, тем дешевле модель и меньше бюджет токенов. Запуск из shell —
`orca-ensemble start ~/DEV/Qbit-Ops --team <имя> --worktree <имя-ветки> "<запрос>"`,
из Orca — через панель Ensemble или `@team <имя>` в терминальном агенте.

## Уровни задач, модели и бюджеты

| Уровень | Team-файл | Режим | Агенты и модели | Бюджет токенов на запуск | Когда использовать |
|---|---|---|---|---|---|
| L0 — спецификация и план | `qbit-ops-plan.team.json` | `none` (lead работает один) | lead: Codex `gpt-6.3-astra`, effort `high` | до 30k | Spec Kit `spec.md`, `plan.md`, `tasks.md`, архитектура и ADR; код не менять, остановиться на одобрении плана |
| L1 — реализация фичи | `qbit-ops-feature.team.json` | `team` | lead: Codex `gpt-6.2-sol` `high`; core: Codex `gpt-6.2-sol` `medium`; sdk: Claude `sonnet` `medium`; infra (рутина/скрипты/доки): GLM `glm-5.4[1m]` `low`; candidates: reviewer Claude `sonnet` `high`, scout/routine: Codex `gpt-6-luna` / DeepSeek `deepseek-flash` / Kimi (лёгкий профиль) | до 80k: lead ≤15k, core ≤35k, sdk ≤15k, infra/scout ≤5k, reviewer ≤10k | реализация по уже одобренным артефактам Spec Kit, тесты, ревью-раунд; рутинные задачи — на DeepSeek/Kimi/GLM |
| L2 — ревью и фиксы | `qbit-ops-review.team.json` | `delegation` | lead: Claude `sonnet` `high`; fixer: Codex `gpt-6.2-sol` `medium`; scout/routine: DeepSeek `deepseek-flash` `low` | до 30k: lead ≤15k, fixer ≤10k, scout ≤5k | независимое ревью diff и инвариантов AGENTS/ADR, исправление найденных замечаний |
| L3 — мелкие/механические задачи | `qbit-ops-quick.team.json` | `none` (lead работает один) | lead: DeepSeek `deepseek-flash` (`dsh`), effort `low`; альтернатива — Kimi Light / GLM | до 8k | документация, форматирование, проверка ссылок, мелкие правки без изменения контрактов |

Модели — из установленных в Orca (`orca agent models`); при недоступности
аккаунта/модели lead может выбрать ближайшую равноценную из списка Orca, но не
поднимать уровень модели без причины. Claude и Codex считаются разными
провайдерами: ревьюер не должен совпадать по провайдеру с автором изменений.

Для **рутинных и несложных задач** (форматирование, документация, поиск файлов,
мелкие тесты, черновики) используются не флагманские модели, а дешёвые:

- **DeepSeek-V4.1-Flash** через `dsh`: `agent: dsh`, `model: "[\"deepseek-account\",\"deepseek-flash\"]"`, `effort: low` (основной выбор для L3 и рутины);
- **Kimi** через `kimi` без `--model` (следует заранее выбрать лёгкий профиль Kimi Light `orca-light`; Orca не передаёт Kimi модель при запуске);
- **GLM** через `claude`: `model: glm-5.4[1m]`, `effort: low` (рутинные роли вроде infra в L1);
- резервные дешёвые варианты: Claude `haiku` (`low`), Codex `gpt-6-luna` (`low`), при настроенном OpenRouter — `pi` с `openrouter/~deepseek/deepseek-flash-latest`.

Флагманские модели (`gpt-6.3-astra`, `gpt-6.2-sol`, Claude `sonnet`) остаются для
планирования, реализации ядра и ревью, а не для рутины.

## Как считается и ограничивается бюджет

В Ensemble-team-файле и `orca` CLI нет отдельного поля жёсткого token-budget:
`model`, `effort` и `maxMembers` задают стоимость запуска, а бюджет ниже —
операционный ориентир для агентов и координатора. Жёсткие ограничители:

- не запускать `max` / `ultra` / `persistent` без явного разрешения пользователя;
- `maxMembers` не больше 3 для L1 и 2 для L2;
- перед работой прочитать `AGENTS.md`, конституцию Spec Kit и артефакты
  `specs/<NNN>-<slug>/`, но не сканировать репозиторий целиком;
- использовать только нужные файлы, `git diff`, точечный поиск и уже принятые
  ADR/спецификации;
- не повторять длинные отчёты и не пересказывать уже известный контекст;
- при приближении к бюджету или к лимиту шагов (12 для L0/L2/L3, 25 для L1)
  агент обязан остановиться, сообщить, что сделано, что осталось и какой
  следующий шаг; продолжение — отдельным решением координатора/пользователя;
- массовые зонды/фаззинг (более 100 входов) и полные прогоны репозитория требуют
  явного разрешения lead: ревьюер L1 ограничен 10k токенов и останавливается при
  превышении, а не продолжает проверку «до конца».

Фактический расход удобно сверять через панель `skill-usage` и историю Orca;
после запуска координатор сверяет результат с бюджетом и при превышении меняет
модель/дробность задач, а не увеличивает лимит по умолчанию.

## Запуск

```bash
orca-ensemble projects
orca-ensemble start ~/DEV/Qbit-Ops --team qbit-ops-plan --worktree m1.1-ir \
  "TASK 13: подготовь Spec Kit spec.md и plan.md, код не меняй"
orca-ensemble wait <lead>
orca-ensemble status <lead>
orca-ensemble report <lead>
orca-ensemble end <lead>
```

Для реализации после одобрения спецификации и плана:

```bash
orca-ensemble start ~/DEV/Qbit-Ops --team qbit-ops-feature --worktree m1.1-ir \
  "TASK 13: реализуй одобренные specs/<NNN>-ir-canonicalization/spec.md и plan.md"
```

Если `orca-ensemble` ещё не установлена как команда, один раз выполните в палитре
команд Orca **Ensemble: Install the orca-ensemble command**.
