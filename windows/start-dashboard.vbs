' Запуск дашборда без окна. Положить ярлык в папку автозагрузки:
'   %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
' Путь заменить на свой.
Set sh = CreateObject("WScript.Shell")
sh.Run """C:\speech-diary\pc\run_web.bat""", 0, False
