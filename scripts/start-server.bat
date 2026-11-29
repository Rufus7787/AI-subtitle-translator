@echo off
REM ============================================================
REM  start-server.bat - llama-server for the subtitle translator
REM  Put your own paths in scripts\config.bat (see config.example.bat).
REM  git ignores that file, so 'git pull' never clashes with it.
REM ============================================================

REM Default values (overridden by config.bat)
set LLAMA=C:\llama.cpp\llama-server.exe
set MODEL=C:\models\Qwen3.8-27B-GSQ-RCO-IQ3_S.gguf

REM Context length. Film bible + a batch of ~30 lines + context fits
REM easily in 16k. Getting "out of memory"? Lower it to 12288 or 8192.
set CTX=16384

REM --- Sampling (defaults; translate.py also sends them with every request)
REM You want translation to be predictable, but not fully greedy:
REM Qwen models sometimes start repeating at temperature 0.
set TEMP=0.4
set TOP_P=0.9
set TOP_K=40
set MIN_P=0.05

REM Load your own settings (paths, and optionally CTX/TEMP etc.)
if exist "%~dp0config.bat" call "%~dp0config.bat"

REM Choose another model:  start-server.bat hymt
if /i "%~1"=="hymt" (
  if not defined MODEL_HYMT ( echo Set MODEL_HYMT in scripts\config.bat & pause & exit /b 1 )
  set MODEL=%MODEL_HYMT%
)
echo Model: %MODEL%

"%LLAMA%" ^
  -m "%MODEL%" ^
  --port 8080 ^
  -ngl 99 ^
  -c %CTX% ^
  -np 1 ^
  --jinja ^
  --reasoning-budget -1 ^
  --cache-type-k q8_0 --cache-type-v q8_0 ^
  --temp %TEMP% --top-p %TOP_P% --top-k %TOP_K% --min-p %MIN_P%

REM What the flags do:
REM   -ngl 99               all layers on the GPU
REM   -np 1                 one request at a time, with the full context
REM   --jinja               use the model's chat template
REM   --reasoning-budget -1 thinking allowed; the scripts turn it on
REM                         per request (polish.py --think) or off
REM   --cache-type-k/v q8_0 halve the KV cache so more context
REM                         fits in 16GB of VRAM

pause
