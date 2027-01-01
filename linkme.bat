@echo off
chcp 65001 >nul
cd /d "%~dp0"
set CWD=%~dp0
if "%CWD:~-1%"=="\" set CWD=%CWD:~0,-1%

set PROJECT_NAME=LiaoTian Voice 豆包語音繁中浮球
set PROJECT_DESC=Typeless 風格常駐置頂語音按鈕，橋接 Chrome 豆包網頁、預設翻譯 Prompt、OpenCC 台灣繁中轉換與自動貼回目標對話框
set EXEC_FILE=%CWD%\main.py

echo 正在註冊 "%PROJECT_NAME%" 至 AI Tool Launcher...
python -c "import json; reg_path = r'g:\python\toolLauncher\resources\config\registry.json'; d = json.load(open(reg_path, 'r', encoding='utf-8')); d.setdefault('tools', []); target_exec = r'%EXEC_FILE%'; match = [t for t in d['tools'] if t.get('executable', '').lower() == target_exec.lower() or t.get('name') == '%PROJECT_NAME%']; entry = {'name': '%PROJECT_NAME%', 'description': '%PROJECT_DESC%', 'executable': target_exec, 'working_dir': r'%CWD%', 'is_local': True}; match[0].update(entry) if match else d['tools'].append(entry); open(reg_path, 'w', encoding='utf-8').write(json.dumps(d, indent=4, ensure_ascii=False))"
if /i "%~1"=="--register-only" exit /b %ERRORLEVEL%

echo.
echo 註冊完成！您現在可以開啟 AI Tool Launcher 啟動此工具。
pause
