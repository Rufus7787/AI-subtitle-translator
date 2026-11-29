@echo off
REM ============================================================
REM  start-server.bat - llama-server voor de ondertitelvertaler
REM  Je eigen paden zet je in scripts\config.bat (zie config.example.bat).
REM  Dat bestand negeert git, dus 'git pull' botst er nooit mee.
REM ============================================================

REM Standaardwaarden (worden overschreven door config.bat)
set LLAMA=C:\llama.cpp\llama-server.exe
set MODEL=C:\models\Qwen3.8-27B-GSQ-RCO-IQ3_S.gguf

REM Contextlengte. Film bible + batch van ~30 regels + context past
REM ruim in 16k. Krijg je "out of memory": verlaag naar 12288 of 8192.
set CTX=16384

REM --- Sampling (standaardwaarden; vertaal.py stuurt ze ook per verzoek mee)
REM Vertalen wil je voorspelbaar, maar niet volledig greedy:
REM Qwen-modellen gaan bij temperature 0 soms herhalen.
set TEMP=0.4
set TOP_P=0.9
set TOP_K=40
set MIN_P=0.05

REM Eigen instellingen laden (paden, en eventueel CTX/TEMP enz.)
if exist "%~dp0config.bat" call "%~dp0config.bat"

REM Ander model kiezen:  start-server.bat hymt
if /i "%~1"=="hymt" (
  if not defined MODEL_HYMT ( echo Zet MODEL_HYMT in scripts\config.bat & pause & exit /b 1 )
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

REM Uitleg van de vlaggen:
REM   -ngl 99               alle lagen op de GPU
REM   -np 1                 een verzoek tegelijk, met de volle context
REM   --jinja               gebruik de chat-template van het model
REM   --reasoning-budget -1 thinking toegestaan; de scripts zetten het
REM                         per verzoek aan (polijst.py --denk) of uit
REM   --cache-type-k/v q8_0 KV-cache halveren zodat meer context
REM                         in je 16GB VRAM past

pause
