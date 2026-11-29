@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYEXE="
where py >nul 2>&1 && set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>&1 && set "PYEXE=python"
)
if not defined PYEXE (
  echo [错误] 没找到 Python。请先安装 Python 3.10+ 并勾选 Add Python to PATH。
  pause
  exit /b 1
)

rem 首次运行自动生成图标（已存在则跳过，不覆盖）
%PYEXE% 生成图标.py >nul 2>&1

echo 正在启动守护进程（每 20 秒巡检，服务掉了自动拉起）...
%PYEXE% -c "import sys,os,subprocess; d=os.path.dirname(sys.executable); w=os.path.join(d,'pythonw.exe'); exe=w if os.path.exists(w) else sys.executable; subprocess.Popen([exe,os.path.join(os.getcwd(),'guardian.py')],cwd=os.getcwd(),creationflags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)"
echo 已启动。
exit
