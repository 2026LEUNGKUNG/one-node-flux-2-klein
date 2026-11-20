import os, sys, time, socket, subprocess

# Resolve portable root from this file: <root>/ComfyUI/custom_nodes/one-node-flux-2-klein/restart_service.py
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.abspath(os.path.join(here, '..', '..', '..'))
logp = os.path.join(here, 'restart_debug.log')
# Backend stdout/stderr go here so the user can inspect server output after a
# silent restart (no visible console window is created).
backend_log = os.path.join(root, 'ComfyUI', 'user', 'comfyui_restart.log')

def log(m):
    try:
        with open(logp, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + str(m) + chr(10))
    except Exception:
        pass

def port_open(host, port):
    s = socket.socket(); s.settimeout(0.5)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()

def kill_main():
    import psutil
    me = os.getpid()
    for p in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if p.info['pid'] == me:
                continue
            cmd = ' '.join(p.info['cmdline'] or [])
            if 'main.py' in cmd and 'python' in (p.info['name'] or '').lower():
                log('kill pid=' + str(p.info['pid']))
                p.kill()
        except Exception:
            pass

log('=== restart_service start === root=' + root)
time.sleep(1.0)
kill_main()
for _ in range(40):
    if not port_open('127.0.0.1', 8188):
        break
    time.sleep(0.5)
log('port released, launching python directly')

py = os.path.join(root, 'python_embeded', 'python.exe')
args = [py, '-s', os.path.join('ComfyUI', 'main.py'), '--windows-standalone-build']
# Use CREATE_NO_WINDOW (not DETACHED_PROCESS) so child console processes
# (nvidia-smi, llama-server, ...) inherit a hidden console instead of Windows
# spawning a visible window for each one. DETACHED_PROCESS has no console at
# all, which makes Windows create a new visible console for any console child.
DETACHED = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP

# Redirect the relaunched server's output to a log file (append) so the user can
# read backend logs after a silent restart. Falls back to DEVNULL if the file
# cannot be opened. CREATE_NO_WINDOW keeps it windowless.
try:
    _blog = open(backend_log, 'ab')
except Exception:
    _blog = None
_out = _blog if _blog else subprocess.DEVNULL
_err = subprocess.STDOUT if _blog else subprocess.DEVNULL
try:
    proc = subprocess.Popen(args, cwd=root, creationflags=DETACHED, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=_out, stderr=_err)
    log('Popen ok pid=' + str(proc.pid))
except Exception as e:
    log('Popen FAILED: ' + repr(e))
    try:
        subprocess.Popen(['cmd', '/c', os.path.join(root, 'run_nvidia_gpu.bat')],
            cwd=root, creationflags=DETACHED, stdin=subprocess.DEVNULL,
            stdout=_out, stderr=_err)
        log('bat fallback launched')
    except Exception as e2:
        log('bat fallback FAILED: ' + repr(e2))
finally:
    if _blog:
        try:
            _blog.close()
        except Exception:
            pass
log('=== restart_service end ===')
