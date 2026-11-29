' Pokrece bot_u_pozadini.bat bez ikakvog prozora
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = dir
sh.Run "cmd /c """ & dir & "\bot_u_pozadini.bat""", 0, False
