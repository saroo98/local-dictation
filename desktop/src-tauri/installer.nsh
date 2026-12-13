; Tauri's "none" skips /SOLID, whose uncompressed block would exceed 2 GiB.
; Enable the NSIS default (per-file zlib) for the payload instead.
SetCompress auto
