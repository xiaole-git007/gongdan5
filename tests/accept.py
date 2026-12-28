"""Run the 13 work-order checks. No review is written to the operational database."""
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

root = Path(__file__).resolve().parents[1]
os.chdir(root)
output = Path("runtime/acceptance") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
output.mkdir(parents=True)
seen = set()


def run(name, *args):
    print("正在执行", name, flush=True)
    with (output / (name + ".txt")).open("w", encoding="utf8") as log:
        with subprocess.Popen([sys.executable, "-X", "utf8", "-u", *map(str,args)],
                              env=dict(os.environ, PYTHONUTF8="1", PYTHONOPTIMIZE=""),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8",
                              errors="replace") as proc:
            for line in proc.stdout:
                log.write(line)
                if line.startswith("TC05-"):
                    print(line.strip(), flush=True)
                    match = re.match(r"TC05-(\d+) PASS", line)
                    if match:
                        seen.add(int(match.group(1)))
            if proc.wait():
                raise SystemExit(f"{name} 未通过，请检查 {log.name}")


print("工单 05 本地验收    " + str(output))
run("launch", "launch.py", "--no-browser")
run("monitor", "tests/test_monitor.py", "--out", output)
run("badcases", "tests/test_badcases.py")
run("replay", "evaluation/run.py", "--out", output / "replay")
run("evaluation", "evaluation/verify.py", "--rerun", output / "replay")
if seen != set(range(1,14)):
    raise SystemExit("未收齐全部 13 项结果")
print("13 / 13 通过。模拟故障的详细日志与同集复跑结果均已保留。")
