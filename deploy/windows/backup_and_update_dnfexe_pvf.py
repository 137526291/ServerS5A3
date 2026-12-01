"""Back up the paired DNF.exe/Script.pvf and re-align the local Docker profile.

The vendor client directory is only read unless --source-dir supplies a new payload;
the official launcher keeps ownership of the paired client files. Manual steps and
rollback are described in Docs/CLIENT_SERVER_UPDATE_PLAYBOOK.md.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime" / "docker"
LOCAL_CLIENT = ROOT / "deploy" / "windows" / "local_client.py"
MANAGE = ROOT / "deploy" / "docker" / "manage.py"
DEFAULT_GM_CONFIG = ROOT.parent / "DNF90GM" / "runtime" / "gm.json"
SERVER_CONTAINER = "servers5a3-local-server-1"
SUPPORTED_EXE_LINE = re.compile(r'^SUPPORTED_EXE = "([0-9A-Fa-f]{64})"(.*)$')
BUFF_GROUP_HEADER = "BUFF_GROUP_CLIENTS = {"
PAIRED_FILES = {"DNF.exe": "DNF.exe", "Script.pvf": "Script.pvf.client"}
RUNTIME_FILES = ("manifest.json", "instance.json", "server.env", "compose.json")
# prepare extracts channels into the external table, so it is part of the rollback set.
CHANNEL_FILES = ("channel.override.etc", "channel_info.etc")


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def read_text(path):
    return Path(path).read_text(encoding="utf-8")


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def read_json(path):
    return json.loads(read_text(path))


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def run_command(arguments, cwd=ROOT):
    return subprocess.run([str(value) for value in arguments], cwd=str(cwd), check=True, text=True)


def resolve_client_dir(explicit, runtime):
    if explicit:
        client = Path(explicit)
    else:
        instance = runtime / "instance.json"
        configured = read_json(instance).get("client_dir") if instance.is_file() else ""
        if not configured:
            raise ValueError("pass --client-dir; instance.json has no client_dir")
        client = Path(configured)
    client = client.resolve()
    missing = [name for name in PAIRED_FILES if not (client / name).is_file()]
    if missing:
        raise ValueError(f"{client} is missing {', '.join(missing)}; point --client-dir at a complete client")
    return client


def resolve_source_dir(explicit):
    if not explicit:
        return None
    source = Path(explicit).resolve()
    missing = [name for name in PAIRED_FILES if not (source / name).is_file()]
    if missing:
        raise ValueError(f"--source-dir {source} is missing {', '.join(missing)}")
    return source


def client_running():
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq DNF.exe", "/FO", "CSV", "/NH"],
                                capture_output=True, text=True, errors="replace",
                                creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    except OSError:
        return False
    return "dnf.exe" in result.stdout.lower()


def backup_copy(source, backup_dir, name):
    source = Path(source)
    value = digest(source)
    target = backup_dir / name
    if target.exists():
        if digest(target) == value:
            return target
        target = backup_dir / f"{name}.{value[:8]}"
        if target.exists():
            if digest(target) != value:
                raise ValueError(f"backup collision at {target}; choose a fresh --backup-dir")
            return target
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def record(source, backup_dir, name, note):
    target = backup_copy(source, backup_dir, name)
    return {"name": target.name, "path": str(target), "source": str(Path(source)),
            "sha256": digest(target), "size": target.stat().st_size, "note": note}


def backup_pair(client_dir, backup_dir):
    entries = []
    for name, prefix in PAIRED_FILES.items():
        source = client_dir / name
        entries.append(record(source, backup_dir, f"{prefix}.{digest(source)[:8]}",
                              f"更新前的客户端 {name}"))
    return entries


def backup_runtime(runtime, backup_dir, gm_config):
    entries = []
    pvf = runtime / "data" / "Script.pvf"
    if pvf.is_file():
        entries.append(record(pvf, backup_dir, f"Script.pvf.{digest(pvf)[:8]}", "更新前的服务端 PVF"))
    for name in RUNTIME_FILES:
        source = runtime / "data" / name if name == "manifest.json" else runtime / name
        if source.is_file():
            entries.append(record(source, backup_dir, name, f"更新前的 {name}"))
    for name in CHANNEL_FILES:
        source = runtime / "data" / name
        if source.is_file():
            entries.append(record(source, backup_dir, name, f"更新前的 {name}"))
    if gm_config and Path(gm_config).is_file():
        entries.append(record(gm_config, backup_dir, "gm.json", "更新前的独立 GM 配置"))
    return entries


def apply_source(source, client_dir):
    replaced = []
    for name in PAIRED_FILES:
        origin = source / name
        target = client_dir / name
        if target.is_file() and digest(target) == digest(origin):
            continue
        shutil.copy2(origin, target)
        if digest(target) != digest(origin):
            raise ValueError(f"copying {origin} to {target} produced a different digest")
        replaced.append(name)
    return replaced


def supported_exe(path):
    matches = [line for line in read_text(path).split("\n") if SUPPORTED_EXE_LINE.match(line)]
    if len(matches) != 1:
        raise ValueError(f"{path} must declare exactly one SUPPORTED_EXE line")
    return SUPPORTED_EXE_LINE.match(matches[0]).group(1).lower()


def update_supported_exe(path, executable_sha256, note):
    """Point the launcher whitelist at one client and keep the previous value as a comment."""
    if not re.fullmatch(r"[0-9a-f]{64}", executable_sha256):
        raise ValueError("executable digest must be a lowercase SHA256")
    lines = read_text(path).split("\n")
    indexes = [index for index, line in enumerate(lines) if SUPPORTED_EXE_LINE.match(line)]
    if len(indexes) != 1:
        raise ValueError(f"{path} must declare exactly one SUPPORTED_EXE line")
    index = indexes[0]
    match = SUPPORTED_EXE_LINE.match(lines[index])
    previous, suffix = match.group(1).lower(), match.group(2)
    if previous == executable_sha256:
        if match.group(1) == executable_sha256:
            return False
        lines[index] = f'SUPPORTED_EXE = "{executable_sha256}"{suffix}'
        write_text(path, "\n".join(lines))
        return True
    today = f"{datetime.date.today():%Y-%m-%d}"
    lines[index:index] = [f'# SUPPORTED_EXE = "{previous}"  # replaced {today}']
    lines[index + 1] = f'SUPPORTED_EXE = "{executable_sha256}"  # {note}'
    write_text(path, "\n".join(lines))
    return True


def buff_group_mode(path, executable_sha256):
    lines = read_text(path).split("\n")
    if BUFF_GROUP_HEADER not in lines:
        raise ValueError(f"{path} has no BUFF_GROUP_CLIENTS block")
    start = lines.index(BUFF_GROUP_HEADER)
    for line in lines[start + 1:]:
        if line == "}":
            return None
        match = re.search(r'"([0-9a-fA-F]{64})"\s*:\s*"([a-z]+)"', line)
        if match and match.group(1).lower() == executable_sha256:
            return match.group(2)
    raise ValueError(f"{path} has an unterminated BUFF_GROUP_CLIENTS block")


def manage_tables(path):
    """Load manage.py for its client tables only; the module has no import side effects."""
    spec = importlib.util.spec_from_file_location("dnf_manage_tables", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def effective_buff_group_mode(path, executable_sha256):
    """Resolve what prepare really applies, including the merged tag/wedding sets."""
    try:
        return manage_tables(path).BUFF_GROUP_CLIENTS.get(executable_sha256)
    except (OSError, ImportError, AttributeError, NameError, SyntaxError, ValueError):
        return buff_group_mode(path, executable_sha256)


def update_buff_group_clients(path, executable_sha256, mode, note):
    """Register an unverified client as off so prepare --client-dir never guesses."""
    if mode not in ("off", "on"):
        raise ValueError("buff group mode must be off or on")
    current = buff_group_mode(path, executable_sha256)
    if current == mode:
        return False
    merged = effective_buff_group_mode(path, executable_sha256)
    if current is None and merged is not None:
        raise ValueError(f"{executable_sha256} is already {merged} through the shared client "
                         f"sets in {path}; change those sets instead of adding an override")
    lines = read_text(path).split("\n")

    start = lines.index(BUFF_GROUP_HEADER)
    end = next((index for index in range(start + 1, len(lines)) if lines[index] == "}"), None)
    if end is None:
        raise ValueError(f"{path} has an unterminated BUFF_GROUP_CLIENTS block")
    if current is not None:
        pattern = re.compile(r'("%s"\s*:\s*")([a-z]+)(")' % executable_sha256, re.IGNORECASE)
        for index in range(start + 1, end):
            match = pattern.search(lines[index])
            if match:
                lines[index] = lines[index][:match.start(2)] + mode + lines[index][match.end(2):]
                write_text(path, "\n".join(lines))
                return True
        raise ValueError(f"{path} lost the BUFF_GROUP_CLIENTS entry for {executable_sha256}")
    lines.insert(end, f'    "{executable_sha256}": "{mode}",  # {note}')
    write_text(path, "\n".join(lines))
    return True


def manifest_pvf_sha256(runtime):
    manifest = runtime / "data" / "manifest.json"
    if not manifest.is_file():
        return None
    try:
        value = read_json(manifest).get("pvf_sha256")
    except (OSError, ValueError):
        return None
    return value.lower() if isinstance(value, str) else None


def gm_pvf_sha256(path):
    value = read_json(path).get("pvfSha256") if Path(path).is_file() else None
    return value.lower() if isinstance(value, str) else None


def update_gm_config(path, server_pvf, pvf_sha256):
    """Only rewrite the GM digest when its pvfPath still names the server PVF."""
    config = read_json(path)
    configured = config.get("pvfPath")
    if configured and Path(configured).resolve() != Path(server_pvf).resolve():
        return False, f"gm.json pvfPath points at {configured}; its digest was left unchanged"
    current = config.get("pvfSha256")
    if isinstance(current, str) and current.lower() == pvf_sha256:
        return False, None
    if isinstance(current, str) and current.upper():
        # GM writes upper-case digests; keep its existing style instead of mixing cases.
        pvf_sha256 = pvf_sha256.upper() if current == current.upper() else pvf_sha256
    config["pvfSha256"] = pvf_sha256
    write_json(path, config)
    return True, None


def server_pvf_ready(runtime, pvf_sha256):
    target = runtime / "data" / "Script.pvf"
    if not target.is_file() or digest(target) != pvf_sha256:
        return False
    return manifest_pvf_sha256(runtime) == pvf_sha256


def restore_runtime_data(entries, runtime):
    """Put the pre-run PVF and channel tables back; prepare may die mid-write."""
    data = runtime / "data"
    restored = []
    for entry in entries:
        source = Path(entry["source"])
        if source.parent == data and Path(entry["path"]).is_file():
            shutil.copy2(entry["path"], source)
            restored.append(source)
    return restored


def sync_server_pvf(runtime, client_pvf, pvf_sha256, deploy, skip_prepare, entries):
    """Reuse manage.py so the 120-channel catalog and manifest stay authoritative."""
    if server_pvf_ready(runtime, pvf_sha256):
        return "already-prepared"
    if skip_prepare and not deploy:
        return "skipped"
    target = runtime / "data" / "Script.pvf"
    if target.exists():
        target.unlink()
    action = "up" if deploy else "prepare"
    try:
        run_command([sys.executable, MANAGE, action, "--pvf", client_pvf, "--runtime-dir", runtime])
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        restored = restore_runtime_data(entries, runtime)
        if restored:
            raise ValueError(f"{action} failed ({error}); restored "
                             + ", ".join(str(path) for path in restored)) from error
        raise
    prepared = manifest_pvf_sha256(runtime)
    if prepared != pvf_sha256:
        restore_runtime_data(entries, runtime)
        raise ValueError(f"prepared manifest pvf_sha256 is {prepared}, expected {pvf_sha256}")
    return "deployed" if deploy else "prepared"


def wait_healthy(timeout=300):
    deadline = time.monotonic() + timeout
    inspect = ["docker", "inspect", "-f",
               "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}", SERVER_CONTAINER]
    while True:
        result = subprocess.run(inspect, capture_output=True, text=True, errors="replace", check=False)
        status = result.stdout.strip()
        if result.returncode == 0 and status == "healthy":
            return status
        if time.monotonic() >= deadline:
            raise ValueError(f"{SERVER_CONTAINER} did not become healthy; last status: {status or 'unknown'}")
        time.sleep(5)


def restart_container():
    """compose up keeps a running container, so the process must reload the new PVF."""
    run_command(["docker", "restart", SERVER_CONTAINER])
    return wait_healthy()


def report(client_dir, runtime, gm_config):
    exe_sha = digest(client_dir / "DNF.exe")
    pvf_sha = digest(client_dir / "Script.pvf")
    server = runtime / "data" / "Script.pvf"
    server_sha = digest(server) if server.is_file() else None
    manifest_sha = manifest_pvf_sha256(runtime)
    buff_mode = effective_buff_group_mode(MANAGE, exe_sha)
    rows = [
        ("SUPPORTED_EXE", supported_exe(LOCAL_CLIENT), exe_sha),
        ("server Script.pvf", server_sha, pvf_sha),
        ("manifest pvf_sha256", manifest_sha, pvf_sha),
    ]
    if gm_config and Path(gm_config).is_file():
        rows.append(("gm.json pvfSha256", gm_pvf_sha256(gm_config), pvf_sha))
    print(f"client: {client_dir}")
    for label, actual, expected in rows:
        print(f"{'ok  ' if actual == expected else 'DIFF'} {label:<22} {actual or 'missing'}  expected {expected}")
    print(f"{'ok  ' if buff_mode else 'DIFF'} {'BUFF_GROUP_CLIENTS':<22} {buff_mode or 'not registered'}  expected off/on")
    return 0 if all(actual == expected for _, actual, expected in rows) and buff_mode else 1


def render_readme(context):
    lines = [f"# {context['title']}", "",
             f"- 备份目录：`{context['backup_dir']}`（默认位于 `runtime/` 下并由 `.gitignore` 忽略；换到仓外时不要提交）",
             f"- 客户端目录：`{context['client_dir']}`",
             f"- 本次运行：{context['timestamp']}",
             f"- 客户端 DNF.exe：`{context['exe_sha256']}`",
             f"- 客户端 Script.pvf：`{context['pvf_sha256']}`", "",
             "## 备份文件", "",
             "| 文件 | 大小 | SHA256 | 说明 |", "| --- | --- | --- | --- |"]
    for entry in context["entries"]:
        lines.append(f"| `{entry['name']}` | {entry['size']:,} | `{entry['sha256']}` | {entry['note']} |")
    lines += ["", "## 本次处理", ""]
    lines += [f"- {action}" for action in context["actions"]] or ["- 仅检查，未改动文件。"]
    if context["warnings"]:
        lines += ["", "## 需要人工确认", ""]
        lines += [f"- {warning}" for warning in context["warnings"]]
    pvf_backup = next((entry["name"] for entry in context["entries"]
                       if entry["source"].replace("\\", "/").endswith("/data/Script.pvf")), None)
    manifest_backup = next((entry["name"] for entry in context["entries"]
                            if entry["name"] == "manifest.json"), None)
    lines += ["", "## 回滚", "", "```powershell", "cd 'S:\\90cn\\ServerS5A3'"]
    if pvf_backup:
        lines += [".\\DOCKER.bat down",
                  f"Copy-Item '{context['backup_dir']}\\{pvf_backup}' "
                  f"'{context['runtime']}\\data\\Script.pvf' -Force"]
        if manifest_backup:
            lines += [f"Copy-Item '{context['backup_dir']}\\{manifest_backup}' "
                      f"'{context['runtime']}\\data\\manifest.json' -Force"]
        lines += [".\\DOCKER.bat up", f"docker restart {SERVER_CONTAINER}"]
    lines += ["```", "",
              "再恢复 `gm.json` 的 `pvfSha256` 与 `deploy/windows/local_client.py` 的 "
              "`SUPPORTED_EXE`（备份目录里的 `gm.json` 可直接抄回），重启独立 GM。"
              "数据库卷 `servers5a3-local_database` 全程不受影响。", ""]
    return "\n".join(lines)


def append_run(backup_dir, context):
    record_path = backup_dir / "runs.log"
    with record_path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(context, ensure_ascii=False) + "\n")


def update(args):
    runtime = Path(args.runtime_dir).resolve()
    client_dir = resolve_client_dir(args.client_dir, runtime)
    gm_config = Path(args.gm_config).resolve() if args.gm_config else DEFAULT_GM_CONFIG
    source = resolve_source_dir(args.source_dir)
    if source and client_running():
        raise ValueError("DNF.exe is running; close the client before replacing the paired files")
    today = f"{datetime.date.today():%Y%m%d}"
    backup_dir = Path(args.backup_dir).resolve() if args.backup_dir else runtime / "backup" / f"{today}-dnfexe-pvf"
    timestamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    entries = backup_pair(client_dir, backup_dir) + backup_runtime(runtime, backup_dir, gm_config)
    print(f"Backed up {len(entries)} file(s) to {backup_dir}")
    actions, warnings = [], []
    if source and source != client_dir:
        replaced = apply_source(source, client_dir)
        if replaced:
            actions.append(f"用 `--source-dir {source}` 替换客户端 {', '.join(replaced)}（旧文件已备份）")
            print(f"Replaced client files from {source}: {', '.join(replaced)}")
        else:
            actions.append(f"`--source-dir {source}` 与客户端现有文件一致，未复制")
    exe_sha = digest(client_dir / "DNF.exe")
    pvf_sha = digest(client_dir / "Script.pvf")
    note = f"DNF90 client {datetime.date.today():%Y-%m-%d} (paired Script.pvf {pvf_sha[:8]})"
    if update_supported_exe(LOCAL_CLIENT, exe_sha, note):
        actions.append(f"`local_client.py` 的 `SUPPORTED_EXE` 更新为 `{exe_sha}`，旧值保留为注释")
        print(f"local_client.py SUPPORTED_EXE -> {exe_sha}")
    buff_mode = args.buff_group_sync or "off"
    if args.buff_group_sync or effective_buff_group_mode(MANAGE, exe_sha) is None:
        if update_buff_group_clients(MANAGE, exe_sha, buff_mode,
                                     f"DNF90 {datetime.date.today():%Y-%m-%d} client"):
            actions.append(f"`manage.py` 的 `BUFF_GROUP_CLIENTS` 登记 `{exe_sha}` 为 `{buff_mode}`")
            print(f"manage.py BUFF_GROUP_CLIENTS[{exe_sha}] = {buff_mode}")
    else:
        print(f"manage.py already resolves BUFF_GROUP_CLIENTS[{exe_sha[:8]}…] = "
              f"{effective_buff_group_mode(MANAGE, exe_sha)}; no entry added")
    state = sync_server_pvf(runtime, client_dir / "Script.pvf", pvf_sha,
                            args.deploy, args.skip_prepare, entries)
    if state == "already-prepared":
        print("Server PVF and manifest already match; no prepare needed")
        if args.deploy:
            status = restart_container()
            actions.append(f"服务端 PVF 已对齐，`docker restart` 后健康状态 `{status}`")
            print(f"{SERVER_CONTAINER}: {status}")
    elif state == "prepared":
        actions.append("`manage.py prepare` 用客户端 PVF 重建 manifest，120 频道基线校验通过")
    elif state == "deployed":
        status = restart_container()
        actions.append(f"`manage.py up` 已用新 PVF 部署并重启容器，健康状态 `{status}`")
        print(f"{SERVER_CONTAINER}: {status}")
    else:
        actions.append("未同步服务端 PVF（`--skip-prepare`）")
    if gm_config.is_file():
        if state == "skipped":
            warnings.append("服务端 PVF 未同步，`gm.json` 的 `pvfSha256` 保持原值；部署完成后再运行一次本脚本")
        else:
            changed, warning = update_gm_config(gm_config, runtime / "data" / "Script.pvf", pvf_sha)
            if changed:
                actions.append(f"`gm.json` 的 `pvfSha256` 更新为 `{pvf_sha}`")
                print(f"gm.json pvfSha256 -> {pvf_sha}")
            if warning:
                warnings.append(warning)
                print(f"WARN {warning}")
    context = {
        "title": f"{datetime.date.today():%Y-%m-%d} DNF.exe / Script.pvf 备份与更新",
        "backup_dir": str(backup_dir), "runtime": str(runtime), "client_dir": str(client_dir),
        "timestamp": timestamp, "exe_sha256": exe_sha, "pvf_sha256": pvf_sha,
        "entries": entries, "actions": actions, "warnings": warnings,
    }
    write_text(backup_dir / "README.md", render_readme(context))
    append_run(backup_dir, context)
    print(f"Backup note: {backup_dir / 'README.md'}")
    print("Next:")
    if state == "skipped":
        print(f'  .\\DOCKER.bat up --pvf "{client_dir / "Script.pvf"}"')
        print(f"  docker restart {SERVER_CONTAINER}")
    gm_root = gm_config.parent.parent
    if (gm_root / "START_GM.bat").is_file():
        print(f"  & '{gm_root / 'STOP_GM.bat'}'; & '{gm_root / 'START_GM.bat'}'")
    else:
        print(f"  重启读取 {gm_config} 的独立 GM")
    print("  .\\LOCAL_CLIENT.bat")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client-dir", help="客户端目录；默认读取 instance.json 的 client_dir")
    parser.add_argument("--source-dir", help="含新 DNF.exe/Script.pvf 的目录；给出时先备份再复制进客户端")
    parser.add_argument("--backup-dir", help="备份目录；默认 runtime/docker/backup/<YYYYMMDD>-dnfexe-pvf")
    parser.add_argument("--runtime-dir", default=str(RUNTIME), help="Docker 本地 profile 目录")
    parser.add_argument("--gm-config", help="独立 GM 的 runtime/gm.json")
    parser.add_argument("--buff-group-sync", choices=("off", "on"), default=None,
                        help="登记或改写新 EXE 的 Buff 组协议；省略时只在新 EXE 未登记时写 off")
    parser.add_argument("--skip-prepare", action="store_true",
                        help="只备份与改指纹，不运行 prepare（随后自行 DOCKER.bat up --pvf）")
    parser.add_argument("--deploy", action="store_true",
                        help="对齐后执行 manage.py up 并重启游戏容器")
    parser.add_argument("--check", action="store_true", help="只报告指纹差异，不写任何文件")
    args = parser.parse_args(argv)
    runtime = Path(args.runtime_dir).resolve()
    client_dir = resolve_client_dir(args.client_dir, runtime)
    gm_config = Path(args.gm_config).resolve() if args.gm_config else DEFAULT_GM_CONFIG
    if args.check:
        return report(client_dir, runtime, gm_config)
    return update(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"Update stopped: {error}", file=sys.stderr)
        sys.exit(1)
