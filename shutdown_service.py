import time

def kill_main():
    import psutil
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if "main.py" in cmd and "python" in (p.info["name"] or "").lower():
                p.kill()
        except Exception:
            pass

time.sleep(1.0)
kill_main()
