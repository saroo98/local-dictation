; Tauri's "none" skips /SOLID, whose uncompressed block would exceed 2 GiB.
; Enable the NSIS default (per-file zlib) for the payload instead.
SetCompress auto

; A normal interactive upgrade may uninstall first, removing the Run entry.
!macro NSIS_HOOK_PREUNINSTALL
  ReadRegStr $0 HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${PRODUCTNAME}"
  ${If} $0 == ""
    WriteRegDWORD HKCU "${MANUPRODUCTKEY}" "StartupDisabled" 1
  ${Else}
    DeleteRegValue HKCU "${MANUPRODUCTKEY}" "StartupDisabled"
  ${EndIf}
!macroend

Var FreshInstall
!macro NSIS_HOOK_PREINSTALL
  ${IfNot} ${FileExists} "$INSTDIR\${MAINBINARYNAME}.exe"
  ${AndIf} $UpdateMode <> 1
    ReadRegDWORD $0 HKCU "${MANUPRODUCTKEY}" "StartupDisabled"
    ReadRegStr $1 HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${PRODUCTNAME}"
    ${If} $0 <> 1
    ${AndIf} $1 == ""
      StrCpy $FreshInstall 1
    ${EndIf}
    ClearErrors
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ${If} $FreshInstall == 1
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${PRODUCTNAME}" '$\"$INSTDIR\${MAINBINARYNAME}.exe$\" --startup'
  ${EndIf}
!macroend
