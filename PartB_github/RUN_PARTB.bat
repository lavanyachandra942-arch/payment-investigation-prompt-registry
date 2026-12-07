@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONPATH=.
set PYTHONIOENCODING=utf-8
echo [%date% %time%] local Ollama run > partb_log2.txt
for %%M in (qwen3:4b deepseek-r1:7b gpt-oss:20b) do (
  ollama pull %%M >> partb_log2.txt 2>&1 || ollama pull %%M >> partb_log2.txt 2>&1 || ollama pull %%M >> partb_log2.txt 2>&1
)
python eval\evaluate.py --model qwen3-4b >> partb_log2.txt 2>&1
python eval\evaluate.py --model qwen3-4b --prompts case_classifier --prompt-version case_classifier=1.0.0 >> partb_log2.txt 2>&1
python eval\evaluate.py --model deepseek-r1-7b >> partb_log2.txt 2>&1
python eval\evaluate.py --model gpt-oss-20b >> partb_log2.txt 2>&1
echo [%date% %time%] ALL DONE >> partb_log2.txt
echo ALL DONE
pause
