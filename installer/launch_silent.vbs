' Runs launch.bat without showing a console window
Dim shell
Set shell = CreateObject("WScript.Shell")
shell.Run """" & Replace(WScript.ScriptFullName, "launch_silent.vbs", "launch.bat") & """", 0, False
Set shell = Nothing
