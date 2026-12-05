import platform, psutil, socket, shutil


def system_info():
    disk = []
    for d in psutil.disk_partitions():
        try:
            usage = shutil.disk_usage(d.mountpoint)
            disk.append({"device": d.device, "mountpoint": d.mountpoint, "total_gb": round(usage.total / 1e9, 2), "used_gb": round(usage.used / 1e9, 2), "free_gb": round(usage.free / 1e9, 2), "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0})
        except Exception:
            continue
    battery = psutil.sensors_battery()
    return {
        "os": platform.platform(),
        "cpu": platform.processor(),
        "cpu_count": psutil.cpu_count(),
        "ram_total_gb": round(psutil.virtual_memory().total / 1e9, 2),
        "ram_used_gb": round(psutil.virtual_memory().used / 1e9, 2),
        "ram_percent": psutil.virtual_memory().percent,
        "disk": disk,
        "battery": ({"percent": battery.percent, "charging": battery.power_plugged} if battery else None),
        "hostname": socket.gethostname(),
        "network": socket.gethostbyname(socket.gethostname()),
    }


def list_processes(limit=50):
    out = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            out.append(p.info)
        except Exception:
            pass
        if len(out) >= limit:
            break
    return out
