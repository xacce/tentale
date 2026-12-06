# Cleancheck

Один раннер для проверок проекта. Ядро подключается как Git submodule. Каждый бандл содержит манифест и обычные исполняемые проверки. Бандлы пользователя и бандлы из этого репозитория подключаются одинаково.

## Установка в проект

Нужны Git и Python 3.13+. Для готовых языковых бандлов также нужны Node.js 22+ и npm. Запускать команды из корня проекта.

```sh
git submodule add https://github.com/xacce/cleancheck.git tools/cleancheck
git -C tools/cleancheck checkout core/v1.0.0
python -m pip install -r tools/cleancheck/requirements.txt
python tools/cleancheck/cleancheck.py init
python tools/cleancheck/cleancheck.py bundle-add rust https://github.com/xacce/cleancheck.git --path bundles/rust --ref refs/tags/rust/v1.0.0
python tools/cleancheck/cleancheck.py run
```

Для C# подставь `csharp` во все три позиции, для GPU Slang — `slang`. Закоммить ссылку на submodule, `.cleancheck.yml`, `.cleancheck.lock.json` и `.cleancheck/.gitignore`.

После клонирования, в том числе в CI, выполни `git submodule update --init`, установи зависимости Python и запусти `bundle-sync`, затем `run`. Для выборочного запуска есть `run --changed-from HEAD`. Проверки уровня проекта по-прежнему получают весь свой набор файлов, чтобы видеть дубли и связи между файлами.

## Свои проверки и бандлы

Положи программу и YAML-манифест проверки в проект. Например, скопируй папку [examples/project-bundle](examples/project-bundle) в `checks/own` и подключи её командой `bundle-add own checks/own --local`. Этот же каталог можно перенести в отдельный Git-репозиторий, поставить тег и добавить командой `bundle-add own URL --ref refs/tags/v1.0.0`.

Если бандл для одной проверки не нужен, добавь путь к её манифесту в `checks` в `.cleancheck.yml`.

```yaml
checks:
  - checks/own/root-todo.yml
overrides:
  local/root-todo:
    settings:
      allowed_directory: docs/notes/
```

Манифест задаёт команду, область и настройки. Код программы читает запрос JSON из stdin и печатает ответ JSON в stdout. [Протокол и поля манифеста](PROTOCOL.md).

## Проверки и отчёты

Бандлы Rust, C# и Slang ищут совпадающие блоки по дереву синтаксиса и считают цикломатическую сложность. Поиск совпадений игнорирует пробелы и комментарии и сохраняет различия в именах и литералах. Он находит точные структурные дубли, включая дубли между файлами, в пределах каждого языка. Сложность и дубли показаны отдельными замечаниями в отчёте.

Clippy, `dotnet build` и `slangc` доступны в тех же бандлах. Чтобы их запускать, установи соответствующий компилятор или SDK и включи проверку через `overrides`. Укажи аргументы проекта, если нужны нестандартный манифест, решение или shader entry point. Например:

```yaml
overrides:
  rust/clippy:
    enabled: true
    settings:
      args: ["--workspace", "--locked"]
  slang/slangc:
    enabled: true
    settings:
      args: ["shaders/main.slang", "-entry", "main", "-target", "spirv", "-o", "{output}"]
  slang/quality:
    settings:
      max_complexity: 8
      rules:
        - id: test-location
          name_pattern: "^test_"
          allowed_path_pattern: "(^tests/|_test[.]slang$)"
          message: "Move this test function into a shader test file."
```

Открой `.cleancheck/reports/index.html` для фильтруемого отчёта. Рядом находятся JSON и SARIF. `run` возвращает 0 при успешной проверке, 1 при замечаниях установленной важности, 2 при сбое проверки или конфигурации. По умолчанию предупреждения блокируют CI. `--fail-on error` поднимает порог.

## Версии

- Ядро обновляется отдельно через Git submodule.
- Бандл обновляется командой `bundle-update rust --ref refs/tags/rust/v1.0.0` с указанием нужного тега. Для закреплённой ветки `bundle-update rust` обновляет её до текущего коммита.
- `bundle-sync` восстанавливает ревизии из lock-файла. Lock-файл хранит версию бандла и SHA коммита. Точные версии зависимостей бандла входят в его коммит. Clippy, .NET SDK и Slang из PATH версионируются средствами проекта.
- Бандл может выполнять собственную установку. Добавляй бандлы из источников, которым доверяешь выполнять код на своей машине.

Проверка ядра запускается командой `python -m unittest discover -s tests -v`.
