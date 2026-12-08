#!/usr/bin/env bash
# Gera DiskScope-x86_64.AppImage
# Requisitos: python3, pip install PySide6-Essentials pyinstaller, appimagetool no PATH (ou APPIMAGETOOL=...)
set -euo pipefail
cd "$(dirname "$0")"
VERSION=$(python3 -c "import re;print(re.search(r'VERSION = \"(.+?)\"', open('diskscope/app_common.py').read()).group(1))")
TOOL=${APPIMAGETOOL:-appimagetool}

rm -rf build AppDir
pyinstaller --noconfirm --clean --onedir --windowed --name diskscope \
  --distpath build/dist --workpath build/work --specpath build \
  --exclude-module tkinter --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml \
  --exclude-module PySide6.QtQuick --exclude-module PySide6.QtPdf --exclude-module PySide6.QtOpenGL \
  run.py

INT=build/dist/diskscope/_internal
# Mantém apenas Qt, Python e libs que o Arch nomeia de forma diferente (ICU);
# o restante (glib, X11, libstdc++, fontconfig...) vem do sistema, evitando conflitos.
shopt -s nullglob
for f in "$INT"/*.so*; do
  b=$(basename "$f")
  case "$b" in
    libQt6*|libpyside6*|libshiboken6*|libpython3*|libffi.so*|libbz2.so*|liblzma.so*|libexpat.so*|\
    libicu*|libxcb-cursor*|libxcb-icccm*|libxcb-image*|libxcb-keysyms*|libxcb-render-util*|libxcb-util*|\
    libmpdec*) ;;
    *) rm -f "$f" ;;
  esac
done
P=$INT/PySide6/Qt/plugins
rm -f "$P"/platformthemes/libqgtk3.so
for x in libqeglfs libqlinuxfb libqminimal libqminimalegl libqvkkhrdisplay libqvnc; do rm -f "$P/platforms/$x.so"; done
rm -rf "$P"/egldeviceintegrations "$INT"/libQt6EglFS* "$INT"/PySide6/Qt/translations

mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/256x256/apps
cp -a build/dist/diskscope AppDir/usr/bin/
cp packaging/AppRun AppDir/AppRun
cp packaging/diskscope.desktop AppDir/diskscope.desktop
cp packaging/diskscope.desktop AppDir/usr/share/applications/
cp packaging/diskscope.png AppDir/diskscope.png
cp packaging/diskscope.png AppDir/usr/share/icons/hicolor/256x256/apps/
ln -sf diskscope.png AppDir/.DirIcon

ARCH=x86_64 "$TOOL" --no-appstream AppDir "DiskScope-${VERSION}-x86_64.AppImage"
echo "Pronto: DiskScope-${VERSION}-x86_64.AppImage"
