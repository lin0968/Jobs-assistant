; Windows installer for the desktop app: per user, no admin rights, Start menu + desktop shortcut, uninstaller.
; Built on Linux with makensis (no Wine): desktop/scripts/build.sh passes the defines below.
; The uninstaller is written by the installer itself on the user's PC (WriteUninstaller).
;
; Defines: PRODUCT_NAME, APP_ID, EXE_NAME (without .exe), VERSION (x.y.z), PUBLISHER, SRC_DIR (win-unpacked),
;          ICON (.ico), OUT_FILE

Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user
ManifestDPIAware true

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!define UNINST_EXE "Uninstall ${PRODUCT_NAME}.exe"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"
!define APP_KEY "Software\${APP_ID}"

Name "${PRODUCT_NAME}"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\${PRODUCT_NAME}"
InstallDirRegKey HKCU "${APP_KEY}" "InstallLocation"
BrandingText "${PRODUCT_NAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${PRODUCT_NAME}"
VIAddVersionKey "FileDescription" "${PRODUCT_NAME} Setup"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "© ${PUBLISHER}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE_NAME}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start ${PRODUCT_NAME}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "TradChinese"

Function .onInit
  SetShellVarContext current
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "${PRODUCT_NAME} needs 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
FunctionEnd

; Only an empty/new folder or an existing installation (the uninstaller removes the whole folder, so it must
; never be e.g. the Desktop or Documents).
Function .onVerifyInstDir
  ${DirState} "$INSTDIR" $0
  ${If} $0 == 1
  ${AndIfNot} ${FileExists} "$INSTDIR\${EXE_NAME}.exe"
    Abort
  ${EndIf}
FunctionEnd

; The app must not be running while its files are replaced.
!macro WAIT_UNTIL_CLOSED
  ${Do}
    ClearErrors
    ${If} ${FileExists} "$INSTDIR\${EXE_NAME}.exe"
      Rename "$INSTDIR\${EXE_NAME}.exe" "$INSTDIR\${EXE_NAME}.exe.check"
      ${If} ${Errors}
        MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${PRODUCT_NAME} is running. Please close it, then click Retry." /SD IDCANCEL IDRETRY +2
        Abort
        ${Continue}
      ${EndIf}
      Rename "$INSTDIR\${EXE_NAME}.exe.check" "$INSTDIR\${EXE_NAME}.exe"
    ${EndIf}
    ${Break}
  ${Loop}
!macroend

Section "Install"
  SetShellVarContext current
  !insertmacro WAIT_UNTIL_CLOSED
  ; Replace the program folder completely (an update must not leave old files behind). User data
  ; (settings, login cookie) lives in %APPDATA%\${PRODUCT_NAME} and is kept.
  RMDir /r "$INSTDIR\resources"
  RMDir /r "$INSTDIR\locales"
  SetOutPath "$INSTDIR"
  File /r "${SRC_DIR}\*.*"
  WriteUninstaller "$INSTDIR\${UNINST_EXE}"

  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}.lnk" "$INSTDIR\${EXE_NAME}.exe" "" "$INSTDIR\${EXE_NAME}.exe" 0
  CreateShortCut "$DESKTOP\${PRODUCT_NAME}.lnk" "$INSTDIR\${EXE_NAME}.exe" "" "$INSTDIR\${EXE_NAME}.exe" 0

  WriteRegStr HKCU "${APP_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${EXE_NAME}.exe,0"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\${UNINST_EXE}"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\${UNINST_EXE}" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"
SectionEnd

Function un.onInit
  SetShellVarContext current
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro WAIT_UNTIL_CLOSED
  Delete "$SMPROGRAMS\${PRODUCT_NAME}.lnk"
  Delete "$DESKTOP\${PRODUCT_NAME}.lnk"
  ${If} ${FileExists} "$INSTDIR\${EXE_NAME}.exe"   ; only a real installation folder
    RMDir /r "$INSTDIR"
  ${EndIf}
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "${APP_KEY}"
  ; Settings (server address) and the login cookie: ask (default: keep); a silent uninstall (/S) keeps them.
  ${If} ${FileExists} "$APPDATA\${PRODUCT_NAME}\*.*"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also remove your ${PRODUCT_NAME} settings and login data?$\r$\n($APPDATA\${PRODUCT_NAME})" /SD IDNO IDNO +2
    RMDir /r "$APPDATA\${PRODUCT_NAME}"
  ${EndIf}
SectionEnd
