' Start the pipeline watcher without a console window.
' Put a shortcut into:
'   %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
' Change the path below to your checkout.
Set sh = CreateObject("WScript.Shell")
sh.Run """C:\speech-diary\pc\run_watch.bat""", 0, False
