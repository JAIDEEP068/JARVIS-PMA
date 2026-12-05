import os, shutil, pathlib

ALLOWED_ROOTS = [os.path.expanduser("~"), os.getcwd(), os.path.abspath(os.environ.get("TEMP", os.environ.get("TMP", "")))]


def _safe(path):
    if isinstance(path, str):
        path = os.path.expandvars(path)
        path = os.path.expanduser(path)
    p = os.path.abspath(path)
    if not any(p == r or p.startswith(r + os.sep) for r in ALLOWED_ROOTS):
        # allow temp dir
        tmp = os.path.abspath(os.environ.get("TEMP", os.environ.get("TMP", "")))
        if tmp and (p == tmp or p.startswith(tmp + os.sep)):
            pass
        else:
            raise PermissionError("Path outside allowed roots")
    return p


def list_dir(path="."):
    p = _safe(path)
    entries = []
    for name in os.listdir(p):
        fp = os.path.join(p, name)
        entries.append({"name": name, "is_dir": os.path.isdir(fp), "size": os.path.getsize(fp) if os.path.isfile(fp) else None})
    return {"success": True, "path": p, "entries": entries}


def search_files(root, pattern):
    p = _safe(root)
    matches = []
    for dirpath, _, files in os.walk(p):
        for f in files:
            if pattern.lower() in f.lower():
                matches.append(os.path.join(dirpath, f))
        if len(matches) > 200:
            break
    return {"success": True, "matches": matches}


def read_text(path, max_bytes=100000):
    p = _safe(path)
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        data = f.read(max_bytes)
    return {"success": True, "path": p, "content": data}


def make_dir(path):
    p = _safe(path)
    os.makedirs(p, exist_ok=True)
    return {"success": True, "path": p}


def copy_file(src, dst):
    s = _safe(src); d = _safe(dst)
    shutil.copy2(s, d)
    return {"success": True}


def move_file(src, dst):
    s = _safe(src); d = _safe(dst)
    shutil.move(s, d)
    return {"success": True}


def delete_file(path):
    p = _safe(path)
    if os.path.isdir(p) and not os.path.islink(p):
        raise PermissionError("Directory deletion not allowed via this tool")
    os.remove(p)
    return {"success": True, "path": p}
