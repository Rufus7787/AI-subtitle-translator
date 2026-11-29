@echo off
REM Kopieer dit bestand naar config.bat en vul je eigen paden in.
REM config.bat wordt niet meegecommit (staat in .gitignore).

set LLAMA=C:\llama.cpp\llama-server.exe
set MODEL=C:\models\llm\jouw-model.gguf

REM Tweede model, starten met:  start-server.bat hymt
set MODEL_HYMT=C:\models\llm\Hy-MT2-7B\Hy-MT2-7B-Q8_0.gguf

REM Optioneel: andere waarden dan in start-server.bat
REM set CTX=12288
REM set TEMP=0.4
