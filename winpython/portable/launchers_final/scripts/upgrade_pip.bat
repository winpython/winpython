@echo off
call "%~dp0env.bat"
echo this will upgrade pip to the latest version at least 7 days old, then patch it for WinPython portability ok ?
pause
"%WINPYDIR%\python.exe" -P -m pip install --upgrade --force-reinstall pip --uploaded-prior-to P7D
"%WINPYDIR%\python.exe" -c "from wppm import wppm;dist=wppm.Distribution(r'%WINPYDIR%');dist.patch_standard_packages('pip', to_movable=True)
pause