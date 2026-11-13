@echo off
rem Launcher copy kept in plugin repo for version tracking.
rem The real one lives at the portable root: ../../../../Start_All.bat
rem It starts bundled Ollama (ollama-runtime + ollama-models) then ComfyUI,
rem all via %%~dp0 relative paths so it works on any PC/drive letter.
cd /d "%%~dp0"
set "OLLAMA_MODELS=%%~dp0..\..\..\..\ollama-models"
set "OLLAMA_HOST=127.0.0.1:11434"
start "Ollama" /min "%%~dp0..\..\..\..\ollama-runtime\ollama.exe" serve
timeout /t 3 /nobreak >NUL
call "%%~dp0..\..\..\..\run_nvidia_gpu.bat"
