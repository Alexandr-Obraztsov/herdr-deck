# herdr-deck

Расширяемая платформа оркестрации, шина состояния, Python Workflow SDK и нативный мод для **Herdr Desktop (`herdr-app`)** и **`herdr-core` (`hc`)**.

## Возможности

1. **Zero-ceremony шина состояния (`~/.config/herdr-core/deck/`)**:
   - Обычный `hc run --bg --name <role> <harness> "<task>"` автоматически публикует `phase`, `title`, `action`, `plan`, `artifacts` и `summary` в `state/<tid>.json` + лёгкие лейблы `state_rev` / `deck_phase` / `action`.
   - Блокировка встроенных скрытых субагентов (Claude `Agent`/`Task`/`TeamCreate`, Antigravity `invoke_subagent`/`define_subagent`/`run_workflow`/`swarm`) при наличии `$HC_TERMINAL_ID` (escape-hatch: `HERDR_DECK_ALLOW_NATIVE_SUBAGENTS=1`).
2. **Подключаемые харнессы (`herdr_deck/harnesses/` и `~/.config/herdr-deck/harnesses/`)**:
   - Встроенные адаптеры: `claude`, `antigravity`, `codex` (всегда `--no-daemon`), `generic`.
   - Новые харнессы добавляются через `~/.config/herdr-deck/harnesses/*.py` или `harnesses.json` без правки ядра и UI.
3. **Точный API управления (`hc-deck` / `hc-state`) и типизированные результаты**:
   - `hc-deck spawn`, `send`, `wait`, `finish`, `interrupt`, `kill`, `state get|children|tree|set|plan|artifact`, `catalog`, `gc`.
   - 3-уровневое получение результата при `schema`: (1) явный `hc-deck finish`, (2) авто-извлечение ```` ```json ```` из ответа на `Stop`, (3) автоматический corrective retry через `hc send`.
4. **Python Workflow SDK (`herdr_deck`)**:
   - `Workflow`, `agent`, `wf.run`, `wf.session`, `wf.parallel(max_concurrency=...)`, `wf.pipeline`, `wf.phase`, `wf.log`, `wf.artifact`, `workspace="worktree"`.
   - Запуск: `hc-deck workflow run <script.py>` (живой прогресс сохраняется в `workflows/<id>.json`).
5. **Нативный мод (`~/.config/herdr-app/mods/herdr-deck/`)**:
   - Полностью event-driven (`watchFolder` + `readTextFile`, без поллинга `hc read`).
   - **Левый сайдбар**: чистый `better-sidebar` + авто-нейминг через `better-tabs`.
   - **Правая панель `Deck` (`cmd-shift-k`)**:
     - **`Session`**: `Needs Attention` (при `blocked`/`error`), живые субагенты, план с прогресс-баром, и явные 1-клик артефакты (`hc-deck attach`, открытие в `better-files` или браузере).
     - **`Workflows`**: визуальный пайплайн фаз в стиле ZCode с анимированными коннекторами, параллельными воркерами, логами и кнопкой `Stop`.
     - **Свайпаемое окно предпросмотра субагентов**: клик или `j`/`k` переключает живой терминал на месте, `Enter` или `↗ Tab` открывает в отдельной вкладке.

## Установка и проверка

```sh
./install.sh
python3 -m unittest discover -s tests -v
herdr-app check ~/.config/herdr-app/mods/herdr-deck
```
