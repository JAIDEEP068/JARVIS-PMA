import subprocess, threading

READ_ONLY = {"Get-Location", "Get-Date", "Get-Process", "Get-ChildItem", "Get-ComputerInfo"}


def classify_command(cmd):
    c = cmd.strip().split()
    first = c[0] if c else ""
    if first in READ_ONLY:
        return "read_only"
    low = cmd.lower()
    if any(k in low for k in ["remove-item", "del ", "rm ", "format", "reg ", "set-itemproperty", "stop-process"]):
        return "destructive"
    if any(k in low for k in ["install", "choco", "winget", "setx", "netsh"]):
        return "sensitive"
    return "low_risk"


def run_powershell(cmd, timeout=30):
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=timeout, creationflags=0x08000000)
        return {"success": proc.returncode == 0, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "timeout"}
    except Exception as e:
        return {"success": False, "error": str(e)}
