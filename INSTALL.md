# ShortVideoDesk（Windows）安装与启动说明

本指南介绍当前 ShortVideoDesk 工作台在 Windows 上的安装和启动。面向用户的工作台入口是项目根目录的 `start-local.cmd`；`scripts/install.ps1` 只准备运行环境，不会自动启动工作台。可将本指南交给具有 Windows 本机终端权限的 AI 智能体执行，也可以按手动步骤安装。请在包含 `start-local.cmd` 和 `scripts/install.ps1` 的完整源码目录操作。

## AI 智能体执行步骤

1. 确认终端在用户的 Windows 电脑上，且当前目录是完整的 ShortVideoDesk 源码目录。已有源码时直接使用。首次安装需要网络。重新安装前先退出正在使用该目录的工作台。
2. 运行以下命令并等待退出。退出码为 `0` 且输出包含 `SHORTVIDEODESK_INSTALL_OK` 表示依赖安装完成。非零退出时，根据最后一个 `==>` 步骤和错误信息定位。有新装系统工具时，后续启动使用加载了新 `PATH` 的终端。

   ```powershell
   powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File .\scripts\install.ps1
   ```

3. 启动工作台。在可保持运行的 Windows 终端执行下方命令并保留进程。仅当需要避免自动打开浏览器时，可向同一个入口附加 `--no-browser`。从启动输出记录实际页面地址。默认页面是 `http://127.0.0.1:5173/`，端口被占用时以启动器报告的地址为准。

   ```powershell
   .\start-local.cmd
   ```

4. 在另一个终端执行本机健康检查。等待 `status` 为 `ok`，并确认上一步页面可访问，再报告工作台已启动。首次安装尚未选择归档目录时，`archive_root_configured` 为 `false` 属于正常状态。

   ```powershell
   Invoke-RestMethod -Uri 'http://127.0.0.1:8767/api/v1/health' -TimeoutSec 10 |
     Select-Object status, archive_root_configured
   ```

5. 告诉用户实际页面地址。引导用户在「系统设置 → 目录与知识库」选择媒体归档目录，再在「素材采集」导入本地文件。平台登录、云模型凭据、转写模型和发布组件均按需在后续使用时配置。用户需在相应的应用或平台窗口完成登录和授权。

### 脚本会安装什么

- 已在 `PATH` 上的 Git、`uv`、Node.js、FFmpeg 和 ffprobe 会被复用。缺失时脚本通过 WinGet 安装对应软件，接受 WinGet 来源与软件包协议。Windows 如弹出 UAC 提示，需要有权限的用户按系统提示处理。
- 脚本使用 Python 3.11 建立项目 `.venv`，安装 `requirements.txt` 和 `requirements-poc.txt` 中的依赖、Playwright Chromium，以及 `frontend/package-lock.json` 对应的前端依赖。已有可用的 Python 3.11 或更新版本的 `.venv` 会被复用。
- `-ExecutionPolicy Bypass` 仅作用于这次启动的 PowerShell 进程。前端安装会按锁文件重建 `frontend/node_modules`。安装环境准备好后，通过 `start-local.cmd` 正常启动。 [WinGet 安装命令](https://learn.microsoft.com/windows/package-manager/winget/install)

## 手动准备环境

如果 Windows 没有 WinGet，或者需要自行管理环境，可以先安装 Git、Python 3.11、`uv`、Node.js 22 或更新版本（含 npm）、FFmpeg 和 ffprobe，并确保工具可从 `PATH` 调用。在源码根目录执行以下步骤。已有可用的项目 `.venv` 时，从第二行开始。

```powershell
uv venv --system-certs --seed --python 3.11 .venv
uv pip install --system-certs --python .\.venv\Scripts\python.exe -r requirements.txt -r requirements-poc.txt
.\.venv\Scripts\python.exe -m playwright install chromium
npm.cmd --prefix frontend ci --include=dev
```

## 手动安装后启动

依赖安装完成后，在项目根目录运行 `start-local.cmd`。保持终端窗口运行；按 `Ctrl+C` 可停止本次启动的工作台。默认页面为 `http://127.0.0.1:5173/`，端口被占用时以启动器显示的实际地址为准。前端源码保存后由 Vite 热更新；Python 后端代码变更后需要在确认任务安全的时机重启工作台。

```powershell
.\start-local.cmd
```

## 安装失败时

| 症状 | 处理方式 |
| --- | --- |
| 找不到 `winget.exe` | 安装或更新 Windows 的 [应用安装程序](https://learn.microsoft.com/windows/package-manager/winget/#install-winget)，也可以按上面的手动步骤准备工具。 |
| WinGet 已安装工具，但脚本或启动器仍找不到 | 关闭并重新打开终端，使新的 `PATH` 生效，然后重试。现有 Node.js 如果低于 22，请先升级。 |
| 提示现有 `.venv` 的 Python 版本不合适 | 停止工作台，将旧环境目录改名后再运行脚本。 |
| Python、Chromium 或 npm 下载失败 | 根据失败步骤检查能否访问相应软件源，然后重新运行安装脚本。 |
| 出现端口占用或健康检查失败 | 查看启动窗口的第一条错误，确认是否已经运行了该项目，并检查 `8767` 是否被其他程序占用。浏览器地址以工作台启动输出为准。 |

[返回项目介绍](README.md) · [项目数据说明](README.md#常见问题)
