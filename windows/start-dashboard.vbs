' Start the dashboard without a console window.
' Put a shortcut into:
'   %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
' Change the path below to your checkout.
Set sh = CreateObject("WScript.Shell")
sh.Run """C:\speech-diary\pc\run_web.bat""", 0, False
