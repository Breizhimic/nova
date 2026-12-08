' ====================================================================
'  Lanceur de Nova SANS fenetre terminal.
'  Double-clique sur ce fichier pour demarrer Nova en arriere-plan.
' ====================================================================
' Ce script :
'   1. se place dans le dossier de l'agent
'   2. active l'environnement virtuel (venv)
'   3. lance agent.py avec pythonw (= python sans console)

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Dossier ou se trouve ce script
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

' pythonw.exe du venv (python SANS fenetre console)
pythonw = scriptDir & "\venv\Scripts\pythonw.exe"
agent = scriptDir & "\agent.py"

' Lance Nova en arriere-plan (0 = fenetre cachee, False = ne pas attendre)
shell.CurrentDirectory = scriptDir
shell.Run """" & pythonw & """ """ & agent & """", 0, False
