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

def kill_ollama():
    import psutil
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            nm = (p.info["name"] or "").lower()
            cmd = " ".join(p.info["cmdline"] or []).lower()
            if nm == "ollama.exe" or "ollama.exe" in cmd or "ollama serve" in cmd:
                p.kill()
        except Exception:
            pass

time.sleep(1.0)
kill_main()
kill_ollama()
