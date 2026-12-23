@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  uv venv --python 3.13 .venv || exit /b 1
)
uv pip install --python .venv\Scripts\python.exe -r engine\requirements.txt || exit /b 1
uv pip check --python .venv\Scripts\python.exe || exit /b 1
.venv\Scripts\python.exe -B -X utf8 tools\restore.py || exit /b 1
call facelab.cmd mcp-config || exit /b 1
call facelab.cmd list
popd
