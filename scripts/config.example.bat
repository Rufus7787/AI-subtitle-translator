@echo off
REM Copy this file to config.bat and fill in your own paths.
REM config.bat is not committed (it is in .gitignore).

set LLAMA=C:\llama.cpp\llama-server.exe
set MODEL=C:\models\llm\your-model.gguf

REM Second model, start with:  start-server.bat hymt
set MODEL_HYMT=C:\models\llm\Hy-MT2-7B\Hy-MT2-7B-Q8_0.gguf

REM Optional: values other than those in start-server.bat
REM set CTX=12288
REM set TEMP=0.4
