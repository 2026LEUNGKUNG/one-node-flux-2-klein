import os, sys, time, socket, subprocess

# Resolve the portable root from this file's location:
# <root>/ComfyUI/custom_nodes/one-node-flux-2-klein/restart_service.py
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.abspath(os.path.join(here, "..", "..", ".."))

def port_open(host, port):
    s = socket.socket(); s.settimeout(0.5)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()

def kill_main():
    import psutil
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if "main.py" in cmd and "python" in (p.info["name"] or "").lower():
                p.kill()
        except Exception:
            pass

# give the HTTP response a moment to flush before we kill ourselves
time.sleep(1.0)
kill_main()
for _ in range(40):
    if not port_open("127.0.0.1", 8188):
        break
    time.sleep(0.5)

bat = os.path.join(root, "run_nvidia_gpu.bat")
DETACHED = 0x00000008 | 0x00000200
subprocess.Popen(["cmd", "/c", bat], cwd=root, creationflags=DETACHED,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
