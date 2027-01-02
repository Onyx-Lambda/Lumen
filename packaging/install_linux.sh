#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
DESKTOP_DEST="$APP_DIR/arfex.desktop"
ICON_DEST="$ICON_DIR/arfex.svg"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$DESKTOP_DEST" "$ICON_DEST"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" >/dev/null 2>&1 || true
  echo "Entrada de escritorio e ícono de ArfeX eliminados."
  exit 0
fi

# Funciona tanto desde el .tar.gz extraído como desde el repositorio
if [[ -x "$SCRIPT_DIR/ArfeX" && -f "$SCRIPT_DIR/arfex.desktop" ]]; then
  EXEC_LINE="Exec=\"$SCRIPT_DIR/ArfeX\" %F"
  DESKTOP_SRC="$SCRIPT_DIR/arfex.desktop"
  ICON_SRC="$SCRIPT_DIR/_internal/assets/arfex_desktop.svg"
  [[ -f "$ICON_SRC" ]] || ICON_SRC="$SCRIPT_DIR/assets/arfex_desktop.svg"
elif [[ -f "$SCRIPT_DIR/../ArfeX.py" && -f "$SCRIPT_DIR/arfex.desktop" ]]; then
  ROOT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
  PY_BIN="$(command -v python3)"
  EXEC_LINE="Exec=\"$PY_BIN\" \"$ROOT_DIR/ArfeX.py\" %F"
  DESKTOP_SRC="$SCRIPT_DIR/arfex.desktop"
  ICON_SRC="$ROOT_DIR/assets/arfex_desktop.svg"
else
  echo "ERROR: No se encontró el binario ArfeX ni el repositorio en $SCRIPT_DIR" >&2
  exit 1
fi

[[ -f "$ICON_SRC" ]] || { echo "ERROR: No se encontró $ICON_SRC" >&2; exit 1; }

mkdir -p "$APP_DIR" "$ICON_DIR"
cp "$ICON_SRC" "$ICON_DEST"

{
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == Exec=* ]]; then
      printf '%s\n' "$EXEC_LINE"
    else
      printf '%s\n' "$line"
    fi
  done < "$DESKTOP_SRC"
} > "$DESKTOP_DEST"
chmod 644 "$DESKTOP_DEST"

command -v desktop-file-validate >/dev/null 2>&1 && desktop-file-validate "$DESKTOP_DEST" || true
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 --noincremental >/dev/null 2>&1 || true

echo "ArfeX registrado en $DESKTOP_DEST"
echo "Ícono instalado en $ICON_DEST"
