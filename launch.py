"""启动或停止属于本目录的本机演示服务。不会操作共享的 Ollama 或工单04。"""
from pathlib import Path
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

os.chdir(Path(__file__).resolve().parent)
runtime = Path("runtime")
runtime.mkdir(exist_ok=True)
roles = ["backend", "visual-service", "audio-service", "fusion-service", "diagnosis-agent"]
ports = dict(zip(roles, range(8500, 8505)))
local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def state(role):
    try:
        with local.open(f"http://127.0.0.1:{ports[role]}/health", timeout=3) as r:
            data = json.load(r)
            if data.get("edition") == "QC05" and data.get("service") == role:
                return data
    except Exception:
        pass
    return {}


def marker(role):
    return runtime / f"{role}.pid"


def owns(role, pid):
    try:
        return marker(role).read_text().strip() == str(pid)
    except OSError:
        return False


async def serve(role):
    import uvicorn
    target = "backend.app:app" if role == "backend" else "services.server:app"
    server = uvicorn.Server(uvicorn.Config(target, host="127.0.0.1", port=ports[role]))
    pid = os.getpid()
    marker(role).write_text(str(pid))

    async def watch():
        while owns(role, pid):
            await asyncio.sleep(0.5)
        server.should_exit = True

    watch_task = asyncio.create_task(watch())
    try:
        await server.serve()
    finally:
        watch_task.cancel()
        if owns(role, pid):
            marker(role).unlink(missing_ok=True)


def occupied(role):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", ports[role])) == 0


def start(targets):
    new = {}
    for role in targets:
        if occupied(role):
            info = state(role)
            if not info or not owns(role, info["pid"]):
                raise SystemExit(f"端口 {ports[role]} 已被其他程序占用。")
            continue
        with (runtime / (role + ".log")).open("ab") as log:
            new[role] = subprocess.Popen(
                [sys.executable, "-X", "utf8", "launch.py", "--serve", role],
                env=dict(os.environ, ROLE=role, PYTHONUTF8="1", YOLO_CONFIG_DIR=str(runtime.resolve())),
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pending = set(targets)
    for _ in range(90):
        for role in list(pending):
            if role in new and new[role].poll() is not None:
                raise SystemExit(f"{role} 启动失败，详见 runtime/{role}.log")
            info = state(role)
            if info:
                pending.remove(role)
                print(ports[role], role, "就绪" if info["ready"] else "依赖未就绪，请检查本机 Ollama 及模型", flush=True)
        if not pending:
            return
        time.sleep(1)
    raise SystemExit("启动超时 " + ", ".join(sorted(pending)) + "，请检查 runtime 日志")


def stop(targets):
    stopped = []
    for role in targets:
        info = state(role)
        if info and owns(role, info["pid"]):
            marker(role).unlink(missing_ok=True)
            stopped.append(role)
    for _ in range(40):
        if not any(occupied(r) for r in stopped):
            print("已停止", "、".join(stopped) or "（目前没有本目录已启动的服务）")
            return
        time.sleep(0.5)
    raise SystemExit("部分推理尚在结束，请稍后检查。")


if __name__ == "__main__":
    if "--serve" in sys.argv:
        asyncio.run(serve(sys.argv[-1]))
    elif "--stop" in sys.argv:
        stop(roles)
    else:
        print("正在检查工单 05 服务…", flush=True)
        start(roles[1:] if "--models" in sys.argv else roles[1:] + roles[:1])
        if len(sys.argv) == 1:
            webbrowser.open("http://127.0.0.1:8500/")
