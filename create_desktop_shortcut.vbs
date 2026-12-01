Set oShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
desktopPath = oShell.SpecialFolders("Desktop")
startMenuPath = oShell.SpecialFolders("Programs")
iconPath = scriptDir & "\assets\ivtv.ico"
winDir = oShell.ExpandEnvironmentStrings("%SystemRoot%")
wscriptExe = winDir & "\System32\wscript.exe"

' 1. Delete all old standalone shortcuts and legacy variations from Desktop & Start Menu
Dim oldShortcuts, scName
oldShortcuts = Array( _
    desktopPath & "\IV - TV (App Mode).lnk", _
    desktopPath & "\IVTV.lnk", _
    desktopPath & "\IV - TV.lnk", _
    desktopPath & "\IV - TV 2.0.lnk", _
    desktopPath & "\IVTV 2.0.lnk", _
    desktopPath & "\IV-TV.lnk", _
    desktopPath & "\IVTV - Live TV.lnk", _
    desktopPath & "\Stop IV - TV.lnk", _
    desktopPath & "\Launch IV - TV.bat", _
    desktopPath & "\IV - TV (Standalone).bat", _
    startMenuPath & "\IV - TV.lnk", _
    startMenuPath & "\IV - TV 2.0.lnk", _
    startMenuPath & "\IVTV 2.0.lnk", _
    startMenuPath & "\IVTV.lnk", _
    startMenuPath & "\Stop IV - TV.lnk" _
)

For Each scName In oldShortcuts
    If fso.FileExists(scName) Then
        On Error Resume Next
        fso.DeleteFile scName, True
        On Error GoTo 0
    End If
Next

' 2. Create ONE fresh new Standalone App shortcut on Desktop: "IVTV 2.0.lnk"
Set scMain = oShell.CreateShortcut(desktopPath & "\IVTV 2.0.lnk")
scMain.TargetPath = wscriptExe
scMain.Arguments = """" & scriptDir & "\launch.vbs"" --theater"
scMain.WorkingDirectory = scriptDir
If fso.FileExists(iconPath) Then
    scMain.IconLocation = iconPath & ", 0"
End If
scMain.Description = "IVTV 2.0 - Cinematic UK Freeview & Sky TV Player (Opens Automatically in Theater Mode)"
scMain.Save

' 3. Register ONE fresh shortcut in Windows Start Menu Programs: "IVTV 2.0.lnk"
If fso.FolderExists(startMenuPath) Then
    Set scStart = oShell.CreateShortcut(startMenuPath & "\IVTV 2.0.lnk")
    scStart.TargetPath = wscriptExe
    scStart.Arguments = """" & scriptDir & "\launch.vbs"" --theater"
    scStart.WorkingDirectory = scriptDir
    If fso.FileExists(iconPath) Then
        scStart.IconLocation = iconPath & ", 0"
    End If
    scStart.Description = "IVTV 2.0 - Cinematic UK Freeview & Sky TV Player (Opens Automatically in Theater Mode)"
    scStart.Save
End If

WScript.Echo "========================================================"
WScript.Echo "  IVTV 2.0 Fresh Standalone Desktop App Installed!"
WScript.Echo "========================================================"
WScript.Echo "Desktop App Shortcut:      " & desktopPath & "\IVTV 2.0.lnk"
If fso.FolderExists(startMenuPath) Then
    WScript.Echo "Start Menu Shortcut:       " & startMenuPath & "\IVTV 2.0.lnk"
End If
WScript.Echo "========================================================"

