"""Independent local test launcher; never runs the vendor updater or modifies DNF.exe."""
import hashlib
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
# SUPPORTED_EXE = "8df745005c3725546b8f5dcf4b1d693080ee95efd179929795a3669b29d0891e"  # replaced 2026-12-05
SUPPORTED_EXE = "dffdb6fc32748973826976360c87616c2a385b16e20fa05db42b92c0fb6e0958"  # DNF90 client 2026-12-05 (paired Script.pvf 2625b1b4)
API = "http://127.0.0.1:17002"
LOGIN_FILE = ROOT / "runtime" / "local-client-login.json"
DEFAULT_ACCOUNT = "123"
DEFAULT_PASSWORD = "123456"


def load_login():
    try:
        data = json.loads(LOGIN_FILE.read_text(encoding="utf-8"))
        account = str(data.get("account") or "").strip()
        password = str(data.get("password") or "")
        if account and password:
            return account, password
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return DEFAULT_ACCOUNT, DEFAULT_PASSWORD


def save_login(account, password):
    account = (account or "").strip()
    password = password or ""
    if not account or not password:
        return
    LOGIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"account": account, "password": password}, ensure_ascii=False) + "\n"
    temporary = LOGIN_FILE.with_suffix(".json.tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(LOGIN_FILE)


def request(action, account, password, api=API):
    data = json.dumps({"account": account, "password": password}).encode()
    req = urllib.request.Request(api + "/api/account/" + action, data=data,
                                 headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=15) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        result = json.load(error)
    if not result.get("ok"):
        raise ValueError(result.get("message", "Login failed"))
    return result


def launch(token, client_dir, bootstrap_port=7001, manifest_path=None):
    if os.name != "nt":
        raise ValueError("The game client requires Windows")
    if not re.fullmatch(r"[a-f0-9]{32}", token or ""):
        raise ValueError("The server did not issue a valid login token")
    client = Path(client_dir).resolve(strict=True)
    executable = client / "DNF.exe"
    processes = subprocess.run(["tasklist", "/FI", "IMAGENAME eq DNF.exe", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    if any(row and row[0].lower() == "dnf.exe" for row in csv.reader(io.StringIO(processes.stdout))):
        raise ValueError("DNF.exe is already running; close the existing client first")
    with executable.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    actual = digest.hexdigest()
    if actual != SUPPORTED_EXE:
        raise ValueError("DNF.exe %s differs from the pinned local client %s" % (actual, SUPPORTED_EXE))
    if not isinstance(bootstrap_port, int) or not 1024 <= bootstrap_port <= 65535:
        raise ValueError("Invalid bootstrap port")
    manifest_path = manifest_path or ROOT / "runtime/docker/data/manifest.json"
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    with (client / "Script.pvf").open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != manifest["pvf_sha256"]:
        raise ValueError("Client and server PVF hashes differ; prepare matching assets before testing")
    # Derived from this client's launcher StartGame argument contract.
    arguments = f"99?127.0.0.1?{bootstrap_port}?0?" + token + "?01?1?0?0?0?0?1?9n2b1c8r3w7y?0?0?19847"
    return subprocess.Popen([str(executable), arguments], cwd=client)


def main(config_path=None, api=API, bootstrap_port=7001, manifest_path=None, remote=False):
    processes = []
    config_path = config_path or ROOT / "runtime/docker/instance.json"
    title = "ServerS5A3 远端测试 · 90cn" if remote else "ServerS5A3 本地测试"
    window = tk.Tk()
    window.title(title)
    window.resizable(False, False)
    panel = ttk.Frame(window, padding=24)
    panel.grid()
    ttk.Label(panel, text="腾讯云 90cn · 远端测试" if remote else "Docker Linux · 本机测试", font=("Microsoft YaHei UI", 14)).grid(row=0, columnspan=2, pady=(0, 16))
    ttk.Label(panel, text="账号").grid(row=1, column=0, padx=(0, 12), pady=6)
    account = ttk.Entry(panel, width=28)
    account.grid(row=1, column=1)
    ttk.Label(panel, text="密码").grid(row=2, column=0, padx=(0, 12), pady=6)
    # tk.Entry: Windows ttk with show="*" clears the field when the button takes focus.
    password = tk.Entry(panel, show="*", width=28)
    password.grid(row=2, column=1)
    saved_account, saved_password = load_login()
    account.insert(0, saved_account)
    password.insert(0, saved_password)
    status = tk.StringVar(value="远端连接已就绪，可以登录已有账号。" if remote else "请先启动 Docker 服务端，再注册或登录。")
    ttk.Label(panel, textvariable=status, wraplength=320).grid(row=4, columnspan=2, pady=(14, 0))

    def keep_password(secret):
        def restore():
            if secret and password.get() != secret:
                password.delete(0, "end")
                password.insert(0, secret)
        restore()
        window.after_idle(restore)

    def submit(register=False):
        name = account.get().strip()
        secret = password.get()
        try:
            save_login(name, secret)
            config = json.loads(Path(config_path).read_text(encoding="utf-8"))
            if register:
                request("register", name, secret, api=api)
                status.set("注册成功，可以登录并启动游戏。")
            else:
                result = request("login", name, secret, api=api)
                process = launch(result.get("token"), config["client_dir"], bootstrap_port, manifest_path)
                processes.append(process)
                status.set(f"游戏已启动（PID {process.pid}），等待客户端加载。")
        except Exception as error:
            messagebox.showerror(title + "启动失败", str(error))
        finally:
            keep_password(secret)

    ttk.Button(panel, text="注册测试账号", command=lambda: submit(True)).grid(row=3, column=0, pady=(12, 0))
    ttk.Button(panel, text="登录并启动游戏", command=submit).grid(row=3, column=1, pady=(12, 0))
    account.focus()
    window.mainloop()
    return processes


if __name__ == "__main__":
    main()
