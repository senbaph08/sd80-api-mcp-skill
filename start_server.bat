@echo off
rem Start the SD-80 Control API (REST server for LLMs)
cd /d %~dp0
py -m sd80ctl serve --port 8760
