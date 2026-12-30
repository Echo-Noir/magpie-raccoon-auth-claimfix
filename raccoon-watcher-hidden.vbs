Option Explicit
Dim sh, nodePath, watcherPath, cmd
If WScript.Arguments.Count < 2 Then WScript.Quit 1
nodePath = WScript.Arguments(0)
watcherPath = WScript.Arguments(1)
Set sh = CreateObject("WScript.Shell")
cmd = Chr(34) & nodePath & Chr(34) & " " & Chr(34) & watcherPath & Chr(34)
' 0 = SW_HIDE: start node.exe without a visible cmd console window
sh.Run cmd, 0, False
