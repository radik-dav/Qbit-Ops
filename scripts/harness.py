"""Project context and dependency checks. Requires Python 3.9+ and Git."""
import argparse
import re
import subprocess
from dataclasses import dataclass
from graphlib import TopologicalSorter, CycleError
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "radik-dav/Qbit-Ops"
ISSUES = f"https://github.com/{REPO}/issues/"
PLAN = ROOT / "docs/roadmap.md"


@dataclass
class Task:
    number: str
    title: str
    after: list[str]
    area: str
    acceptance: str


def read_plan():
    tasks = {}
    numbers = set()
    epic = None
    for line_no, line in enumerate(PLAN.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("## ["):
            epic = line[4:].split()[0]
        if not line.startswith("|") or line.startswith(("| Код |", "|---")):
            continue
        row = [value.strip() for value in line.strip("|").split("|")]
        if len(row) != 5 or not all(row):
            raise SystemExit(f"docs/roadmap.md:{line_no} — ожидаются пять полей")
        code, link, deps, area, criteria = row
        match = re.fullmatch(r"\[#(\d+) (.+)\]\((.+)\)", link)
        if not match or match[3] != ISSUES + match[1]:
            raise SystemExit(f"{code} — проверьте ссылку и номер задачи")
        if not re.fullmatch(r"(M\d+|AI)\.\d+", code) or code.split(".")[0] != epic:
            raise SystemExit(f"{code} — проверьте код и родительский эпик")
        if code in tasks or match[1] in numbers:
            raise SystemExit(f"{code} — повтор кода или номера задачи")
        numbers.add(match[1])
        tasks[code] = Task(match[1], match[2], [] if deps == "—" else deps.split(), area, criteria)

    for group in ("M0", "M1", "M2", "M3", "M4", "M5", "AI"):
        if not any(k.startswith(group + ".") for k in tasks):
            raise SystemExit(f"В плане нет задач {group}")
    graph = TopologicalSorter()
    for code, task in tasks.items():
        missing = set(task.after) - tasks.keys()
        if missing:
            raise SystemExit(f"{code} — отсутствуют зависимости {sorted(missing)}")
        graph.add(code, *task.after)
    try:
        graph.prepare()
    except CycleError as error:
        raise SystemExit(f"Цикл зависимостей: {error.args[1]}") from error
    return tasks


def check_docs():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT, text=True)
    files = {ROOT / f for f in tracked.split("\0") if f}
    required = ["AGENTS.md", "README.md", "docs/roadmap.md", ".github/workflows/harness.yml",
                ".agents/skills/qbit-issue/SKILL.md", ".github/pull_request_template.md"]
    errors = [f for f in required if ROOT / f not in files or not (ROOT / f).is_file()]
    for path in sorted(files):
        if path.suffix != ".md" or not path.is_file() or path.is_symlink() or path.relative_to(ROOT).parts[0] == ".specify":
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for target in re.findall(r"\]\(([^)]+)\)", line):
                name = target.split("#")[0]
                if not name or ":" in name:
                    continue
                dest = (path.parent / name).resolve()
                if dest not in files or not dest.is_file():
                    errors.append(f"{path.relative_to(ROOT)}:{n} — {name}")
    if errors:
        raise SystemExit("Отсутствуют файлы в Git или на диске:\n" + "\n".join(errors))


def ready(tasks):
    command = ["gh", "api", "--paginate", f"repos/{REPO}/issues?state=all&per_page=100",
               "--jq", '.[] | [.number, .state, (.state_reason // "-")] | @tsv']
    try:
        rows = subprocess.check_output(command, text=True).splitlines()
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit("Недоступен GitHub CLI. Откройте docs/roadmap.md офлайн.") from error
    statuses = {num: (state, reason) for num, state, reason in (row.split("\t") for row in rows)}
    missing = {t.number for t in tasks.values()} - statuses.keys()
    if missing:
        raise SystemExit(f"В GitHub отсутствуют задачи {sorted(missing)}")
    done = {code for code, t in tasks.items() if statuses[t.number] == ("closed", "completed")}
    return [k for k, t in tasks.items() if statuses[t.number][0] == "open" and set(t.after) <= done]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("check", help="Проверить план и файлы в Git без сети")
    commands.add_parser("next", help="Найти доступные задачи по статусам GitHub")
    commands.add_parser("context", help="Показать задачу офлайн").add_argument("issue")
    args = parser.parse_args()
    tasks = read_plan()
    if args.action == "check":
        check_docs()
        print(f"План ({len(tasks)} задач) и ссылки проверены.")
    elif args.action == "next":
        available = ready(tasks)
        if not available:
            print("Нет открытых задач с выполненными зависимостями.")
        for k in available:
            print(k, tasks[k].title, ISSUES + tasks[k].number)
    else:
        for code, task in tasks.items():
            if args.issue.upper().lstrip("#") in (code, task.number):
                print(code, task.title, "\n" + ISSUES + task.number)
                print("После:", ", ".join(task.after) or "можно начать сразу")
                print("Область:", task.area)
                print("Приёмка:", task.acceptance)
                return
        parser.error("Укажите код или номер задачи из docs/roadmap.md, например M0.1 или 8")


if __name__ == "__main__":
    main()
