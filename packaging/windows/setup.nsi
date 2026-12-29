; SPDX-License-Identifier: GPL-3.0-only
Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!ifndef VERSION
  !error "Pass VERSION to makensis"
!endif
!define RUN "Software\Microsoft\Windows\CurrentVersion\Run"
!define VALUE "Triton Steam Controller"
!define PERMS "Software\Triton\Monitor\permissions"
!define UNINSTALL "Software\Microsoft\Windows\CurrentVersion\Uninstall\TritonMonitor"
Name "Triton"
OutFile "..\..\dist\Triton-${VERSION}-windows-x86_64-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Triton"
SetCompressor /SOLID lzma
!define MUI_ICON "..\triton.ico"
!define MUI_UNICON "..\triton.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\Triton.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open Triton"
!insertmacro MUI_PAGE_WELCOME
Page custom Choices SaveChoices
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Var Startup
Var Display
Var Steam
Var Apps
Var Triton
Var StartBox
Var DisplayBox
Var SteamBox
Var AppsBox
Var TritonBox

!macro CheckRunning
  IfFileExists "$INSTDIR\Triton.exe" 0 done
  retry:
    ClearErrors
    FileOpen $0 "$INSTDIR\Triton.exe" a
    IfErrors 0 available
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Right-click the Triton tray icon and choose Quit Triton before continuing." /SD IDCANCEL IDRETRY retry
    Abort
  available:
    FileClose $0
  done:
!macroend

!macro ReadPermission NAME
  StrCpy $${NAME} 0
  ReadRegDWORD $0 HKCU "${PERMS}" "${NAME}"
  ${If} $0 == 1
    StrCpy $${NAME} 1
  ${EndIf}
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK "Triton requires 64-bit Windows."
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext current
  StrCpy $Startup 0
  ReadRegStr $0 HKCU "${RUN}" "${VALUE}"
  ${If} $0 != ""
    StrCpy $Startup 1
  ${EndIf}
  !insertmacro ReadPermission Display
  !insertmacro ReadPermission Steam
  !insertmacro ReadPermission Apps
  !insertmacro ReadPermission Triton
FunctionEnd

Function Choices
  !insertmacro MUI_HEADER_TEXT "Startup and automation" "Choose what Triton can do for this Windows account."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateCheckbox} 0 0 100% 13u "Start Triton when I sign in"
  Pop $StartBox
  ${NSD_SetState} $StartBox $Startup
  ${NSD_CreateLabel} 0 16u 100% 22u "Triton opens its window at launch. Close it to keep monitoring in the tray. Choose Quit Triton to stop everything."
  Pop $0
  ${NSD_CreateLabel} 0 43u 100% 12u "Allow live controller rules to perform these actions"
  Pop $0
  ${NSD_CreateCheckbox} 6u 58u 96% 12u "Wake the display while the PC is running"
  Pop $DisplayBox
  ${NSD_SetState} $DisplayBox $Display
  ${NSD_CreateCheckbox} 6u 73u 96% 12u "Open Steam Big Picture"
  Pop $SteamBox
  ${NSD_SetState} $SteamBox $Steam
  ${NSD_CreateCheckbox} 6u 88u 96% 12u "Launch applications I select"
  Pop $AppsBox
  ${NSD_SetState} $AppsBox $Apps
  ${NSD_CreateCheckbox} 6u 103u 96% 12u "Show notifications and bring Triton forward"
  Pop $TritonBox
  ${NSD_SetState} $TritonBox $Triton
  ${NSD_CreateLabel} 0 121u 100% 28u "All choices are optional. New profiles start with automation off. You can review permissions later from the tray menu."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function SaveChoices
  ${NSD_GetState} $StartBox $Startup
  ${NSD_GetState} $DisplayBox $Display
  ${NSD_GetState} $SteamBox $Steam
  ${NSD_GetState} $AppsBox $Apps
  ${NSD_GetState} $TritonBox $Triton
FunctionEnd

Section "Triton"
  !insertmacro CheckRunning
  SetOutPath "$INSTDIR"
  File /r "..\..\dist\Triton\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Triton.lnk" "$INSTDIR\Triton.exe"
  WriteRegDWORD HKCU "${PERMS}" "Display" $Display
  WriteRegDWORD HKCU "${PERMS}" "Steam" $Steam
  WriteRegDWORD HKCU "${PERMS}" "Apps" $Apps
  WriteRegDWORD HKCU "${PERMS}" "Triton" $Triton
  ${If} $Startup == 1
    WriteRegStr HKCU "${RUN}" "${VALUE}" '"$INSTDIR\Triton.exe"'
  ${Else}
    DeleteRegValue HKCU "${RUN}" "${VALUE}"
  ${EndIf}
  WriteRegStr HKCU "${UNINSTALL}" "DisplayName" "Triton"
  WriteRegStr HKCU "${UNINSTALL}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL}" "DisplayIcon" "$INSTDIR\Triton.exe"
  WriteRegStr HKCU "${UNINSTALL}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetRegView 64
  SetShellVarContext current
  !insertmacro CheckRunning
  ReadRegStr $0 HKCU "${RUN}" "${VALUE}"
  ${If} $0 == '"$INSTDIR\Triton.exe"'
  ${OrIf} $0 == "$INSTDIR\Triton.exe"
    DeleteRegValue HKCU "${RUN}" "${VALUE}"
  ${EndIf}
  DeleteRegKey HKCU "${UNINSTALL}"
  DeleteRegKey HKCU "${PERMS}"
  Delete "$SMPROGRAMS\Triton.lnk"
  !include "..\..\dist\uninstall-files.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
