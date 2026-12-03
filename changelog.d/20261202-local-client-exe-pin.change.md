---
category: 功能修复
---

# 本地启动器可以改钉当前客户端

## 变更

- `UPDATE_LOCAL_CLIENT_EXE.bat` 读取当前 Docker 实例的 `client_dir`，计算 `DNF.exe` 的 SHA256，并写回 `deploy/windows/local_client.py` 的 `SUPPORTED_EXE`。
- 摘要不一致时，启动失败提示同时给出实际文件和当前钉住的摘要。

## 验证

- 脚本只替换这一行赋值。摘要已经一致时不改文件。
