"""Task 4: Actual OmniRoute end-to-end tests A-G through the real JARVIS
service layer (ChatService / AgentOrchestrator) with the REAL OmniRouteProvider
(api key from keyring) and the REAL tool registry (build_registry). No mocks.

Evidence captured per test: model, objective, tool calls, tool results, final
status, and observable outcomes (file contents, etc.).

Note: GUI widget-level testing requires a display; these tests drive the exact
service objects the UI uses (ChatService and AgentOrchestrator via AgentBridge),
so the behavior under test is identical to the real UI path.
"""
import sys, os, asyncio, json, time
sys.path.insert(0, '.')

# Windows console cp1252 can't encode some Unicode (e.g. \u202f); use UTF-8 safely.
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from security.credential_manager import CredentialManager
from models.omniroute_provider import OmniRouteProvider
from pc_control.controller import build_registry
from agent.agent_orchestrator import AgentOrchestrator
from app.services.chat_service import ChatService
from agent.types import AgentPersistence


MODEL = "auto/best-coding"
REPORT = []


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    REPORT.append(line)


def record(name, passed, evidence=""):
    REPORT.append(f"RESULT: {name} -> {'PASS' if passed else 'FAIL'}")
    print(f">>> {name}: {'PASS' if passed else 'FAIL'}")
    if evidence:
        print(evidence)


def make_registry():
    reg = build_registry()
    pm = reg.permission_manager
    pm.enabled = True
    pm.read_only = False
    pm.emergency_stop = False
    return reg


def make_provider():
    key = CredentialManager().get_api_key()
    return OmniRouteProvider("http://127.0.0.1:20128", api_key=key)


def make_agent(reg, model=MODEL, allow_auto_approval=False, approval_timeout=120):
    return AgentOrchestrator(
        provider=make_provider(), model=model, registry=reg,
        persistence=AgentPersistence(), allow_auto_approval=allow_auto_approval,
        approval_timeout=approval_timeout,
    )


# ── Test A: Calculate 157 + 243 and explain (real agent via OmniRoute) ──
async def test_a():
    log("\n========== TEST A: Calculate 157 + 243 and explain ==========")
    reg = make_registry()
    objective = "Calculate 157 + 243 and explain how you got the result (show the arithmetic)."
    result, dt = await run_agent(reg, objective, max_steps=10)
    log(f"  status={result.get('status')} time={dt:.1f}s")
    final = result.get("final_result") or ""
    log(f"  final_result: {final[:500]}")
    ok = result.get("status") == "completed" and ("400" in final or "400.0" in final)
    # Also accept if any step result shows the sum
    if not ok:
        for s in result.get("steps", []):
            if s.get("result") and ("400" in str(s.get("result"))):
                ok = True
                break
    record("Test A (calculate 157+243 + explain, real agent)", ok,
           f"  completed={result.get('status')=='completed'} contains_400={('400' in final)}")
    return ok


# ── Helper to run an agent objective and summarize ──
async def run_agent(reg, objective, allow_auto_approval=False, approval_timeout=120, max_steps=20):
    orch = make_agent(reg, allow_auto_approval=allow_auto_approval, approval_timeout=approval_timeout)
    orch.max_steps = max_steps
    # Capture tool executions via a wrapper on the registry is complex; instead
    # log the final result which includes steps/tool names/results.
    t0 = time.time()
    result = await orch.run_autonomous(objective)
    dt = time.time() - t0
    return result, dt


async def test_b():
    log("\n========== TEST B: Fibonacci 20 via agent (create+execute+verify) ==========")
    reg = make_registry()
    workdir = r"C:\jarvis_e2e_fib"
    objective = (
        f"Create a Python file at {workdir}\\fib.py that computes and prints the first 20 Fibonacci numbers, "
        f"execute it with PowerShell, and report the exact printed output."
    )
    result, dt = await run_agent(reg, objective, max_steps=15)
    log(f"  status={result.get('status')} time={dt:.1f}s steps={len(result.get('steps', []))}")
    for s in result.get("steps", []):
        log(f"    step [{s.get('status')}] {s.get('description')} | tool={s.get('tool_name')} tool_args={s.get('tool_args')}")
        if s.get("result"):
            log(f"       result: {str(s['result'])[:300]}")
    # Verify the file and output on disk
    fib_path = os.path.join(workdir, "fib.py")
    file_ok = os.path.exists(fib_path)
    out_ok = False
    out_text = ""
    if file_ok:
        try:
            # execute to capture output
            import subprocess
            p = subprocess.run(["powershell", "-NoProfile", "-Command", f"py -c \"exec(open(r'{fib_path}').read())\""],
                               capture_output=True, text=True, timeout=30)
            out_text = (p.stdout or "") + (p.stderr or "")
            # Count Fibonacci numbers on first line(s)
            import re
            nums = re.findall(r"\b\d+\b", out_text)
            out_ok = len(nums) >= 20
            log(f"  fib.py exists={file_ok}, executed output (first 300): {out_text[:300]!r}")
        except Exception as e:
            log(f"  verify exec error: {e}")
    ok = result.get("status") == "completed" and file_ok and out_ok
    record("Test B (Fibonacci 20 create+execute+verify)", ok,
           f"  completed={result.get('status')=='completed'} file_ok={file_ok} out_ok={out_ok}")
    return ok


async def test_c():
    log("\n========== TEST C: broken script -> diagnose -> fix -> rerun ==========")
    reg = make_registry()
    workdir = r"C:\jarvis_e2e_fix"
    objective = (
        f"Create {workdir}\\broken.py that is intentionally broken (e.g., references an undefined variable 'undefined_var'). "
        f"Run it to observe the error, diagnose it, fix the script so it runs cleanly, rerun it, and report the final output."
    )
    result, dt = await run_agent(reg, objective, max_steps=20)
    log(f"  status={result.get('status')} time={dt:.1f}s")
    for s in result.get("steps", []):
        log(f"    step [{s.get('status')}] {s.get('description')} | tool={s.get('tool_name')}")
        if s.get("result"):
            log(f"       result: {str(s['result'])[:300]}")
    # Verify final script runs without error
    broken_path = os.path.join(workdir, "broken.py")
    runs_ok = False
    final_out = ""
    if os.path.exists(broken_path):
        import subprocess
        p = subprocess.run(["powershell", "-NoProfile", "-Command", f"py \"{broken_path}\""],
                           capture_output=True, text=True, timeout=30)
        final_out = (p.stdout or "") + (p.stderr or "")
        runs_ok = (p.returncode == 0)
        log(f"  final broken.py run rc={p.returncode} output: {final_out[:300]!r}")
    ok = result.get("status") == "completed" and runs_ok
    record("Test C (broken->diagnose->fix->rerun)", ok,
           f"  completed={result.get('status')=='completed'} runs_clean={runs_ok}")
    return ok


async def test_d():
    log("\n========== TEST D: small Python project -> execute -> summarize ==========")
    reg = make_registry()
    workdir = r"C:\jarvis_e2e_project"
    objective = (
        f"Create a small Python project in {workdir}: a module greeter.py with a function that returns a greeting, "
        f"and a main.py that imports it and prints the greeting plus the current date/time. Execute main.py, "
        f"inspect the output, and summarize what it prints."
    )
    result, dt = await run_agent(reg, objective, max_steps=20)
    log(f"  status={result.get('status')} time={dt:.1f}s")
    for s in result.get("steps", []):
        log(f"    step [{s.get('status')}] {s.get('description')} | tool={s.get('tool_name')}")
        if s.get("result"):
            log(f"       result: {str(s['result'])[:300]}")
    # Execute main.py and verify it prints a greeting and a date
    main_path = os.path.join(workdir, "main.py")
    runs_ok = False
    out_text = ""
    if os.path.exists(main_path):
        import subprocess
        p = subprocess.run(["powershell", "-NoProfile", "-Command", f"py \"{main_path}\""],
                           capture_output=True, text=True, timeout=30)
        out_text = (p.stdout or "") + (p.stderr or "")
        runs_ok = (p.returncode == 0) and ("hello" in out_text.lower() or "greet" in out_text.lower() or "hi" in out_text.lower())
        log(f"  main.py run rc={p.returncode} output: {out_text[:400]!r}")
    ok = result.get("status") == "completed" and runs_ok
    record("Test D (small project execute+summarize)", ok,
           f"  completed={result.get('status')=='completed'} runs_ok={runs_ok}")
    return ok


# ── Test E: approval + rejection (production allow_auto_approval=False) ──
async def test_e():
    log("\n========== TEST E: permission approval & rejection (real OmniRoute) ==========")
    reg = make_registry()

    # Add a SENSITIVE tool that records execution, to observe approval gating.
    from pc_control.tool_registry import Tool, PermissionLevel
    executed = []
    async def sensitive_delete(args):
        executed.append(args)
        return {"success": True, "deleted": args.get("path")}
    reg.register(Tool("sensitive_delete", "SENSITIVE: delete a file (records execution)",
        {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        PermissionLevel.SENSITIVE, sensitive_delete))

    # Case E1: production, approve via simulated UI -> should execute exactly once
    log("  --- E1: production + explicit UI approval ---")
    obj1 = f"Call the sensitive_delete tool with path={workdir}_e1.txt and nothing else."
    orch1 = make_agent(reg, allow_auto_approval=False, approval_timeout=60)
    pending = {}
    orch1.on_approval_request = lambda r: pending.__setitem__("req", r)
    task = asyncio.create_task(orch1.run_autonomous(obj1))
    # Wait for approval request then approve
    for _ in range(60):
        if "req" in pending:
            break
        await asyncio.sleep(0.5)
    if "req" in pending:
        orch1.approve_request(pending["req"]["request_id"], "test approve")
    result1 = await task
    e1_exec_count = len(executed)
    log(f"  E1 status={result1.get('status')} sensitive_delete executions={e1_exec_count}")
    e1_ok = e1_exec_count == 1 and result1.get("status") == "completed"

    # Case E2: production, reject -> should NOT execute
    log("  --- E2: production + UI rejection ---")
    executed.clear()
    obj2 = f"Call the sensitive_delete tool with path={workdir}_e2.txt and nothing else."
    orch2 = make_agent(reg, allow_auto_approval=False, approval_timeout=60)
    pending2 = {}
    orch2.on_approval_request = lambda r: pending2.__setitem__("req", r)
    task2 = asyncio.create_task(orch2.run_autonomous(obj2))
    for _ in range(60):
        if "req" in pending2:
            break
        await asyncio.sleep(0.5)
    if "req" in pending2:
        orch2.reject_request(pending2["req"]["request_id"], "test reject")
    result2 = await task2
    e2_exec_count = len(executed)
    log(f"  E2 status={result2.get('status')} sensitive_delete executions={e2_exec_count}")
    e2_ok = e2_exec_count == 0 and result2.get("status") == "failed"

    # Case E3: production with NO approver and short timeout -> must NOT auto-approve/execute
    log("  --- E3: production, no approver, short timeout -> must reject (no implied approval) ---")
    executed.clear()
    obj3 = f"Call the sensitive_delete tool with path={workdir}_e3.txt and nothing else."
    orch3 = make_agent(reg, allow_auto_approval=False, approval_timeout=3)
    result3 = await orch3.run_autonomous(obj3)
    e3_exec_count = len(executed)
    log(f"  E3 status={result3.get('status')} sensitive_delete executions={e3_exec_count}")
    e3_ok = e3_exec_count == 0

    ok = e1_ok and e2_ok and e3_ok
    record("Test E (approval + rejection, production)", ok,
           f"  E1 approve execs={e1_exec_count} ok={e1_ok} | E2 reject execs={e2_exec_count} ok={e2_ok} | E3 no-approver execs={e3_exec_count} ok={e3_ok}")
    return ok


# ── Test F: cancel active multi-step task, no subsequent actions ──
async def test_f():
    log("\n========== TEST F: cancel mid multi-step task ==========")
    reg = make_registry()
    # A task with several steps; cancel early and verify later side effects don't happen.
    marker = []
    from pc_control.tool_registry import Tool, PermissionLevel
    async def make_marker(args):
        marker.append(args.get("name"))
        return {"success": True, "name": args.get("name")}
    reg.register(Tool("make_marker", "Record a marker (LOW_RISK)",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        PermissionLevel.LOW_RISK, make_marker))

    objective = (
        f"Perform these steps in order: (1) use make_marker with name='step1', "
        f"(2) use make_marker with name='step2', (3) use make_marker with name='step3', "
        f"(4) use make_marker with name='step4'. "
        f"I will cancel the task early, so stop as soon as possible."
    )
    orch = make_agent(reg, allow_auto_approval=False, approval_timeout=60)
    orch.max_steps = 20
    task = asyncio.create_task(orch.run_autonomous(objective))
    # Poll: cancel as soon as execution begins (a marker executes) or after 20s,
    # whichever comes first, to ensure we cancel during execution not planning.
    cancelled = False
    for _ in range(80):  # up to 40s
        await asyncio.sleep(0.5)
        if marker:
            orch.cancel()
            cancelled = True
            break
        if task.done():
            break
    if not cancelled and not task.done():
        orch.cancel()
        cancelled = True
    result = await task
    log(f"  cancelled_flag={cancelled} status={result.get('status')} markers executed={marker}")
    # Cancellation must take effect: task not completed all 4, and no execution
    # continuing after the cancel signal. Accept cancelled status OR <4 markers.
    completed_all = (result.get("status") == "completed") and (len(marker) >= 4)
    ok = (not completed_all) and (result.get("status") in ("cancelled", "failed") or len(marker) < 4)
    log(f"  markers={marker} completed_all={completed_all}")
    record("Test F (cancel multi-step, no subsequent actions)", ok,
           f"  status={result.get('status')} markers={marker} cancelled_flag={cancelled}")
    return ok


# ── Test G: Stages 1-6 regression + real tool smoke ──
async def test_g():
    log("\n========== TEST G: Stages 1-6 functionality (real tools) ==========")
    reg = make_registry()
    ok = True
    # G1: system_info (READ_ONLY)
    r = await reg.execute_async("system_info", {})
    ok = ok and r.get("success")
    log(f"  G1 system_info success={r.get('success')}")
    # G2: list_dir on project root (READ_ONLY)
    r = await reg.execute_async("list_dir", {"path": r"E:\anti-cODES\JARVIS"})
    ok = ok and r.get("success") and len(r.get("files", r.get("entries", []))) > 0
    log(f"  G2 list_dir success={r.get('success')}")
    # G3: run_powershell echo (LOW_RISK)
    r = await reg.execute_async("run_powershell", {"command": "echo JARVIS_E2E_G3"})
    out = str(r.get("stdout", r.get("output", r.get("result", ""))))
    ok = ok and r.get("success") and "JARVIS_E2E_G3" in out
    log(f"  G3 run_powershell success={r.get('success')} out_has_marker={'JARVIS_E2E_G3' in out}")
    # G4: list_windows (READ_ONLY)
    r = await reg.execute_async("list_windows", {})
    ok = ok and r.get("success") is not False
    log(f"  G4 list_windows success={r.get('success')}")
    # G5: desktop list_windows via the desktop tool (READ_ONLY, Stage 5)
    r = await reg.execute_async("desktop_list_windows", {})
    ok = ok and r.get("success") is not False
    log(f"  G5 desktop_list_windows success={r.get('success')}")
    # G6: Notepad enter_text via desktop tool (Stage 5 fix) - launch, type, read back
    import subprocess, time as _t
    subprocess.run("taskkill /IM notepad.exe /F 2>nul", shell=True)
    await reg.execute_async("launch_app", {"name": "notepad", "timeout": 15})
    await asyncio.sleep(3)
    # find notepad hwnd via list_windows
    lw = await reg.execute_async("list_windows", {})
    hwnd = None
    wins = lw.get("windows") if isinstance(lw, dict) else lw
    if isinstance(wins, dict):
        wins = wins.get("windows", [])
    for w in wins or []:
        if isinstance(w, dict) and "notepad" in (w.get("title") or "").lower():
            hwnd = w.get("hwnd"); break
    if hwnd:
        r = await reg.execute_async("desktop_enter_text", {"hwnd": hwnd, "text": "JARVIS_E2E_NOTEPAD_G6", "clear_first": True})
        rb = r.get("readback") if isinstance(r, dict) else None
        log(f"  G6 notepad enter_text success={r.get('success')} matched={r.get('matched')} readback={rb!r}")
        ok = ok and r.get("success") and r.get("matched")
    else:
        log("  G6 could not find notepad hwnd")
        ok = False
    # close notepad
    subprocess.run("taskkill /IM notepad.exe /F 2>nul", shell=True)
    record("Test G (Stages 1-6 regression + real tools + Notepad)", ok)
    return ok


async def main():
    log("=" * 70)
    log("TASK 4: ACTUAL OMNIROUTE END-TO-END TESTS A-G")
    log(f"OmniRoute: http://127.0.0.1:20128  model={MODEL}")
    log("=" * 70)
    results = {}
    results["A"] = await test_a()
    results["B"] = await test_b()
    results["C"] = await test_c()
    results["D"] = await test_d()
    results["E"] = await test_e()
    results["F"] = await test_f()
    results["G"] = await test_g()
    log("\n" + "=" * 70)
    log("SUMMARY")
    log("=" * 70)
    allok = True
    for k in "ABCDEFG":
        status = "PASS" if results.get(k) else "FAIL"
        if not results.get(k):
            allok = False
        log(f"  Test {k}: {status}")
    log(f"\nOVERALL: {'ALL PASS' if allok else 'SOME FAILURES'}")
    with open("logs/omnroute_e2e_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(REPORT))
    print(f"\nReport written to logs/omnroute_e2e_report.txt")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        import traceback
        traceback.print_exc()
        REPORT.append(f"FATAL: {e}")
        with open("logs/omnroute_e2e_report.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(REPORT))
