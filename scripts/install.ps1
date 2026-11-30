[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

function Invoke-InstallStep {
    param([string]$Name, [string]$Executable, [string[]]$Arguments)

    Write-Host "==> $Name"
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Name failed with exit code $LASTEXITCODE. See the command output above."
    }
}

function Update-InstallPath {
    $paths = @(
        $env:Path
        [Environment]::GetEnvironmentVariable('Path', 'Machine')
        [Environment]::GetEnvironmentVariable('Path', 'User')
    )
    $env:Path = ($paths -split ';' | Where-Object { $_ } | Select-Object -Unique) -join ';'
}

function Get-InstallTool {
    param([string]$Command, [string]$Package)

    $tool = Get-Command $Command -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $tool) {
        $winget = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $winget) {
            throw "$Command is missing. Install Microsoft App Installer (WinGet), or install $Package and reopen PowerShell."
        }
        Invoke-InstallStep -Name "Install $Package with WinGet" -Executable $winget.Source -Arguments @(
            'install', '--id', $Package, '--exact', '--source', 'winget', '--no-upgrade', '--silent',
            '--disable-interactivity', '--accept-package-agreements', '--accept-source-agreements'
        ) | Out-Host
        Update-InstallPath
        $tool = Get-Command $Command -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if (-not $tool) {
        throw "$Command was not found on PATH. Reopen PowerShell and rerun this script."
    }
    return $tool.Source
}

try {
    if ($env:OS -ne 'Windows_NT') {
        throw 'This installer requires Windows.'
    }

    $repoRoot = Split-Path -Parent $PSScriptRoot
    Push-Location -LiteralPath $repoRoot
    try {
        foreach ($required in 'start-local.cmd', 'requirements.txt', 'requirements-poc.txt', 'frontend/package-lock.json') {
            if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
                throw "Repository file missing: $required. Run the installer from a complete source checkout."
            }
        }

        $installState = Join-Path $repoRoot 'data'
        [IO.Directory]::CreateDirectory($installState) | Out-Null
        $installLock = [IO.File]::Open((Join-Path $installState 'install.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
        Update-InstallPath
        Get-InstallTool 'git.exe' 'Git.Git' | Out-Null
        $uv = Get-InstallTool 'uv.exe' 'astral-sh.uv'
        $node = Get-InstallTool 'node.exe' 'OpenJS.NodeJS.LTS'
        $nodeVersion = & $node --version
        if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v(\d+)\.' -or [int]$Matches[1] -lt 22) {
            throw 'Node.js 22 or later is required. Update Node.js, reopen PowerShell and rerun this script.'
        }
        $npm = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $npm) {
            throw 'npm.cmd was not found on PATH. Install Node.js with npm and rerun this script.'
        }
        Get-InstallTool 'ffmpeg.exe' 'Gyan.FFmpeg' | Out-Null
        Get-InstallTool 'ffprobe.exe' 'Gyan.FFmpeg' | Out-Null

        $python = Join-Path $repoRoot '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
            Invoke-InstallStep -Name 'Create the Python 3.11 environment' -Executable $uv -Arguments @(
                'venv', '--system-certs', '--seed', '--python', '3.11', '--allow-existing', '.venv'
            )
        }
        & $python -c 'import sys; sys.exit(sys.version_info < (3, 11))'
        if ($LASTEXITCODE -ne 0) {
            throw 'The existing .venv needs Python 3.11 or later. Rename the old .venv and rerun this script.'
        }
        $pythonDependencies = @('pip', 'install', '--system-certs', '--python', $python, '-r', 'requirements.txt', '-r', 'requirements-poc.txt')
        & $python -c "from importlib.metadata import distributions; import sys; sys.exit(not any(distributions(name='onnxruntime-gpu')))"
        if ($LASTEXITCODE -eq 0) {
            $excludedPackages = [IO.Path]::GetTempFileName()
            [IO.File]::WriteAllText($excludedPackages, 'onnxruntime')
            $pythonDependencies += @('--excludes', $excludedPackages)
        }
        $env:GIT_TERMINAL_PROMPT = '0'
        Invoke-InstallStep -Name 'Install Python dependencies' -Executable $uv -Arguments $pythonDependencies
        Invoke-InstallStep -Name 'Install Playwright Chromium' -Executable $python -Arguments @(
            '-m', 'playwright', 'install', 'chromium'
        )
        Invoke-InstallStep -Name 'Install frontend dependencies' -Executable $npm.Source -Arguments @(
            '--prefix', 'frontend', 'ci', '--include=dev', '--no-audit', '--no-fund'
        )

        Write-Host 'SHORTVIDEODESK_INSTALL_OK'
        Write-Host 'Open a new PowerShell window and run .\start-local.cmd from the project root.'
    } finally {
        if ($excludedPackages) { Remove-Item -LiteralPath $excludedPackages -Force }
        if ($installLock) { $installLock.Dispose() }
        Pop-Location
    }
} catch {
    [Console]::Error.WriteLine("ShortVideoDesk installation failed: $($_.Exception.Message)")
    exit 1
}

exit 0
