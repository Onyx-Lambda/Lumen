"""Catálogo de recorridos guiados y guía buscable de botones para ArfeX.

Importable sin PySide6: la definición de pasos, secciones y metadatos es
Python puro. Los target_getter y prepare solo se ejecutan cuando el overlay
Qt está activo.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

from ui.tour import (
    TourScope,
    TourStep,
    get_scope,
    register_scope,
)

SCOPE_MAIN = "main_window"
SCOPE_EDITOR = "editor"
SCOPE_QUANT_IDE = "quant_ide"
SCOPE_THESIS_STUDIO = "thesis_studio"

_REGISTERED = False


def tour_state_path() -> Path:
    """Ruta multiplataforma de tour_state.json dentro de la carpeta de datos."""
    try:
        from paths import DATA  # noqa: PLC0415
        return Path(DATA) / "tour_state.json"
    except Exception:
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        return base / "arfex" / "tour_state.json"


def _tb_widget(host: Any, action_attr: str, tb_attr: str = "tb") -> Any:
    tb = getattr(host, tb_attr, None)
    act = getattr(host, action_attr, None)
    if tb is None or act is None:
        return None
    try:
        return tb.widgetForAction(act)
    except Exception:
        return None


def _tb_action_dict_widget(host: Any, key: str, dict_attr: str = "_tb_actions", tb_attr: str = "tb") -> Any:
    tb = getattr(host, tb_attr, None)
    mapping = getattr(host, dict_attr, None)
    if tb is None or not isinstance(mapping, dict):
        return None
    act = mapping.get(key)
    if act is None:
        return None
    try:
        return tb.widgetForAction(act)
    except Exception:
        return None


def _editor_attr(host: Any, attr: str) -> Any:
    ed = getattr(host, "editor", None)
    return getattr(ed, attr, None) if ed is not None else None


def _editor_tb_widget(host: Any, action_attr: str) -> Any:
    ed = getattr(host, "editor", None)
    if ed is None:
        return None
    tb = getattr(ed, "toolbar", None)
    act = getattr(ed, action_attr, None)
    if tb is None or act is None:
        return None
    try:
        return tb.widgetForAction(act)
    except Exception:
        return None


def _select_tab_for_widget(host: Any, widget: Any) -> None:
    """Activa la pestaña de cualquier QTabWidget ancestro que contenga a widget."""
    if host is None or widget is None:
        return
    try:
        from PySide6.QtWidgets import QTabWidget  # noqa: PLC0415
    except Exception:
        return
    try:
        tab_widgets = host.findChildren(QTabWidget)
    except Exception:
        return
    for tabs in tab_widgets:
        for idx in range(tabs.count()):
            page = tabs.widget(idx)
            if page is widget or page.isAncestorOf(widget):
                tabs.setCurrentIndex(idx)
                break


def _mw_prep_library(host: Any) -> None:
    fn = getattr(host, "_tour_show_library_chrome", None)
    if callable(fn):
        fn()


def _lib_attr(host: Any, attr: str) -> Any:
    lib = getattr(host, "library", None)
    return getattr(lib, attr, None) if lib is not None else None


def _mw_prep_library_sidebar(host: Any) -> None:
    _mw_prep_library(host)
    lib = getattr(host, "library", None)
    if lib is not None and hasattr(lib, "set_sidebar_visible"):
        try:
            lib.set_sidebar_visible(True)
        except Exception:
            pass


def _mw_prep_reader(host: Any) -> None:
    fn = getattr(host, "_tour_show_reader_chrome", None)
    if callable(fn):
        fn()


def _mw_prep_annot(host: Any) -> None:
    fn = getattr(host, "_tour_show_annot_tab", None)
    if callable(fn):
        fn()


def _prep_tab(host: Any, attr: str) -> None:
    _select_tab_for_widget(host, getattr(host, attr, None))


def build_scopes() -> tuple[TourScope, ...]:
    main_steps = (
        TourStep(
            step_id="mw_sidebar_toggle",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Barra lateral de biblioteca",
            description="Muestra u oculta los accesos rápidos (Retomar, Favoritos, Por leer y Crear una colección), categorías, autores, materias, semestres, etiquetas, pendientes de tarea y utilidades (Editor, IDE, .tex y .bib).",
            target_getter=lambda w: getattr(w, "_btn_sb_toggle", None),
            prepare=_mw_prep_library,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_quick_resume",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Retomar lectura",
            description="Filtra los libros ya empezados y aún sin terminar (progreso mayor a 0 % y menor a 100 %). Pulsa de nuevo para volver a toda la biblioteca.",
            target_getter=lambda w: _lib_attr(w, "btn_resume"),
            prepare=_mw_prep_library_sidebar,
            preferred_side="right",
        ),
        TourStep(
            step_id="mw_quick_favorite",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Favoritos (estrella)",
            description="Muestra únicamente los libros marcados como favoritos. Para añadir o quitar uno, haz clic derecho sobre el libro y elige Añadir/Quitar de favoritos.",
            target_getter=lambda w: _lib_attr(w, "btn_fav"),
            prepare=_mw_prep_library_sidebar,
            preferred_side="right",
        ),
        TourStep(
            step_id="mw_quick_to_read",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Por leer",
            description="Filtra automáticamente los libros que todavía no has empezado (progreso en 0 %). Pulsa de nuevo para quitar el filtro.",
            target_getter=lambda w: _lib_attr(w, "btn_to_read"),
            prepare=_mw_prep_library_sidebar,
            preferred_side="right",
        ),
        TourStep(
            step_id="mw_quick_new_collection",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Crear una colección",
            description="Abre el diálogo para crear una nueva colección raíz dentro de Categorías sin usar el menú contextual.",
            target_getter=lambda w: _lib_attr(w, "btn_new_col"),
            prepare=_mw_prep_library_sidebar,
            preferred_side="right",
        ),
        TourStep(
            step_id="mw_nav_library",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Biblioteca",
            description=(
                "Vista principal (Tarjetas / Portadas) para indexar PDF, EPUB, MOBI, FB2, XPS, CBZ, TXT y .tex, "
                "con chips de filtro, ordenación y búsqueda global."
            ),
            shortcut="Ctrl+Shift+F",
            target_getter=lambda w: getattr(w, "_nav_library", None),
            prepare=_mw_prep_library,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_settings_backup",
            scope=SCOPE_MAIN,
            section="Ajustes y respaldo",
            title="Ajustes y respaldo de biblioteca",
            description=(
                "Configura el editor externo, el motor LaTeX, entorno y motores y el asistente inicial. "
                "Desde Configuración → Respaldo puedes ejecutar Exportar biblioteca… "
                "(carpeta ligera o respaldo completo .zip portable)."
            ),
            shortcut="Ctrl+Shift+B",
            target_getter=lambda w: getattr(getattr(w, "library", None), "settings_btn", None),
            prepare=_mw_prep_library,
            preferred_side="right",
        ),
        TourStep(
            step_id="mw_nav_reader",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Lector y notas",
            description="Alterna al lector con desplazamiento continuo, vista de doble página, índice, marcadores y notas.",
            target_getter=lambda w: getattr(w, "_nav_reader", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_nav_editor",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Editor LaTeX",
            description=(
                "Abre ArfeX Editor para archivos LaTeX y Markdown con vista previa lado a lado "
                "(ventana aparte: Ctrl+Alt+E)."
            ),
            shortcut="Ctrl+Shift+E",
            target_getter=lambda w: getattr(w, "_nav_editor", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_nav_ide",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="IDE cuantitativo",
            description=(
                "Abre el IDE en Python con SymPy, gráficas Matplotlib, Macros TikZ de economía "
                "(Ctrl+Shift+K) y exportación al proyecto activo."
            ),
            shortcut="Ctrl+Shift+I",
            target_getter=lambda w: getattr(w, "_nav_ide", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_nav_projects",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Proyectos (Thesis Studio)",
            description="Gestiona proyectos de tesis, artículos (APA/IEEE) y reportes con citas BibTeX/Biber.",
            target_getter=lambda w: getattr(w, "_nav_projects", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_nav_present",
            scope=SCOPE_MAIN,
            section="Navegación",
            title="Presentación",
            description="Abre el modo presentación del documento actual.",
            target_getter=lambda w: getattr(w, "_nav_present", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_help_btn",
            scope=SCOPE_MAIN,
            section="Ayuda",
            title="Ayuda y guía de botones",
            description="Lanza este tutorial guiado o abre la guía buscable de controles y atajos.",
            shortcut="F1",
            target_getter=lambda w: getattr(w, "_btn_help", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_panel",
            scope=SCOPE_MAIN,
            section="Lector",
            title="Panel de lectura",
            description="Alterna el panel lateral con índice, marcadores, búsqueda interna y anotaciones.",
            target_getter=lambda w: _tb_action_dict_widget(w, "panel"),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_page",
            scope=SCOPE_MAIN,
            section="Lector",
            title="Selector de página",
            description="Permite saltar directamente a una página específica del documento.",
            target_getter=lambda w: getattr(w, "spin", None),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_double",
            scope=SCOPE_MAIN,
            section="Lector",
            title="Vista doble",
            description="Activa la vista de dos páginas lado a lado con opción de desplazamiento de portada.",
            target_getter=lambda w: _tb_widget(w, "act_double"),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_view_menu",
            scope=SCOPE_MAIN,
            section="Lector",
            title="Menú Vista",
            description="Opciones de ajuste de visualización (ancho, página completa y vista de lectura).",
            target_getter=lambda w: getattr(w, "_view_btn", None),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_theme",
            scope=SCOPE_MAIN,
            section="Lector",
            title="Tema del documento",
            description="Cambia el tema de lectura del documento (Noche, Día y Sepia) sin afectar el resto de la interfaz.",
            target_getter=lambda w: _tb_widget(w, "theme_act"),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_underline",
            scope=SCOPE_MAIN,
            section="Anotaciones",
            title="Subrayar y anotar",
            description="Subraya texto seleccionado, consulta definiciones (botón Definir / Ctrl+Shift+D) y guarda notas con renderizado de fórmulas.",
            target_getter=lambda w: _tb_action_dict_widget(w, "underline"),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_tb_more",
            scope=SCOPE_MAIN,
            section="Herramientas",
            title="Más acciones (⋮)",
            description=(
                "Acceso a herramientas del documento, metadatos, OCR (Ctrl+Shift+O), "
                "Ajustes (respaldo y exportación con Ctrl+Shift+B, entorno y motores, "
                "asistente inicial, editor externo y motor LaTeX) y Ayuda."
            ),
            target_getter=lambda w: getattr(w, "_more_btn", None),
            prepare=_mw_prep_reader,
            preferred_side="bottom",
        ),
        TourStep(
            step_id="mw_ann_export",
            scope=SCOPE_MAIN,
            section="Anotaciones",
            title="Exportar anotaciones",
            description="Exporta tus subrayados y notas desde el panel lateral de anotaciones.",
            target_getter=lambda w: getattr(w, "_btn_ann_md", None),
            prepare=_mw_prep_annot,
            preferred_side="left",
        ),
        TourStep(
            step_id="mw_ann_pdf",
            scope=SCOPE_MAIN,
            section="Anotaciones",
            title="Guardar PDF anotado",
            description="Guarda una copia del PDF con tus anotaciones incorporadas.",
            target_getter=lambda w: getattr(w, "_btn_ann_pdf", None),
            prepare=_mw_prep_annot,
            preferred_side="left",
        ),
    )

    editor_steps = (
        TourStep(
            step_id="ed_files",
            scope=SCOPE_EDITOR,
            section="Editor LaTeX/MD",
            title="Archivos",
            description="Crea, abre o guarda archivos LaTeX y Markdown (UTF-8, final de línea LF).",
            target_getter=lambda w: _editor_tb_widget(w, "act_save"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ed_autocompile",
            scope=SCOPE_EDITOR,
            section="Editor LaTeX/MD",
            title="Auto-compilar",
            description="Activa la compilación automática mientras editas documentos LaTeX.",
            target_getter=lambda w: _editor_attr(w, "btn_autocompile"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ed_compile",
            scope=SCOPE_EDITOR,
            section="Editor LaTeX/MD",
            title="Compilar (F5)",
            description="Compila el archivo .tex usando el motor seleccionado (auto, pdflatex, xelatex o lualatex).",
            shortcut="F5",
            target_getter=lambda w: _editor_attr(w, "btn_compile"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ed_preview",
            scope=SCOPE_EDITOR,
            section="Editor LaTeX/MD",
            title="Vista previa lado a lado",
            description="Alterna la vista previa PDF o Markdown (Ctrl+Shift+M) junto al editor.",
            target_getter=lambda w: _editor_attr(w, "btn_mode_pdf"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ed_help",
            scope=SCOPE_EDITOR,
            section="Editor LaTeX/MD",
            title="Ayuda del editor",
            description="Repite este mini-tour o abre la guía buscable de botones.",
            shortcut="F1",
            target_getter=lambda w: getattr(w, "_btn_help", None) or _editor_attr(w, "btn_help"),
            preferred_side="bottom",
        ),
    )

    ide_steps = (
        TourStep(
            step_id="ide_files",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Nuevo, Abrir y Guardar",
            description="Gestiona scripts de Python para cálculo cuantitativo, economía y gráficas.",
            target_getter=lambda w: _tb_widget(w, "_act_save", tb_attr="_tb"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ide_templates",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Plantillas economía…",
            description="Carga plantillas predefinidas de economía directamente en el editor.",
            target_getter=lambda w: getattr(w, "tpl_combo", None),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ide_run",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Ejecutar y Detener",
            description="Ejecuta el script en un subproceso aislado con límite de tiempo o detén la ejecución actual.",
            shortcut="F5",
            target_getter=lambda w: _tb_widget(w, "act_run", tb_attr="_tb"),
            preferred_side="bottom",
        ),
        TourStep(
            step_id="ide_tabs",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Consola, Simbólico, Gráficas y Macros TikZ",
            description=(
                "Revisa la salida de consola, el módulo simbólico (SymPy), las gráficas con Matplotlib (Agg) "
                "y la pestaña Macros TikZ de economía (Ctrl+Shift+K)."
            ),
            target_getter=lambda w: getattr(w, "tabs", None),
            preferred_side="left",
        ),
        TourStep(
            step_id="ide_tikz",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Macros TikZ de economía",
            description=(
                "Genera gráficas 2D/3D, Caja de Edgeworth y FPP con paletas ArfeX "
                "(claro, sepia y noche), vista previa y compilación TeX real "
                "para insertar directamente en tu proyecto."
            ),
            shortcut="Ctrl+Shift+K",
            target_getter=lambda w: getattr(w, "tikz_panel", None),
            prepare=lambda w: _prep_tab(w, "tikz_panel"),
            preferred_side="left",
        ),
        TourStep(
            step_id="ide_table_export",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Tabla → proyecto…",
            description="Convierte la selección o salida (CSV/TSV/tabular) en tablas/<nombre>.tex (booktabs).",
            target_getter=lambda w: getattr(w, "b_table_export", None),
            prepare=lambda w: _prep_tab(w, "b_table_export"),
            preferred_side="top",
        ),
        TourStep(
            step_id="ide_help",
            scope=SCOPE_QUANT_IDE,
            section="IDE cuantitativo",
            title="Ayuda del IDE",
            description="Repite este mini-tour o abre la guía buscable de botones.",
            shortcut="F1",
            target_getter=lambda w: getattr(w, "_btn_help", None),
            preferred_side="bottom",
        ),
    )

    studio_steps = (
        TourStep(
            step_id="ts_new",
            scope=SCOPE_THESIS_STUDIO,
            section="Proyectos",
            title="Nuevo proyecto…",
            description="Crea un proyecto con main.tex, referencias.bib, secciones/, figuras/, tablas/, reportes/ y arfex_project.json.",
            target_getter=lambda w: getattr(w, "btn_new", None),
            preferred_side="right",
        ),
        TourStep(
            step_id="ts_open",
            scope=SCOPE_THESIS_STUDIO,
            section="Proyectos",
            title="Abrir carpeta…",
            description="Abre una carpeta de proyecto existente para continuar escribiendo.",
            target_getter=lambda w: getattr(w, "btn_open", None),
            preferred_side="right",
        ),
        TourStep(
            step_id="ts_root",
            scope=SCOPE_THESIS_STUDIO,
            section="Proyectos",
            title="Carpeta raíz…",
            description="Define la carpeta raíz donde descubrir tus proyectos recientes.",
            target_getter=lambda w: getattr(w, "btn_root", None),
            preferred_side="right",
        ),
        TourStep(
            step_id="ts_refresh",
            scope=SCOPE_THESIS_STUDIO,
            section="Proyectos",
            title="Actualizar",
            description="Refresca la lista de proyectos descubiertos y los archivos del proyecto activo.",
            target_getter=lambda w: getattr(w, "btn_refresh", None),
            preferred_side="right",
        ),
        TourStep(
            step_id="ts_bib",
            scope=SCOPE_THESIS_STUDIO,
            section="Proyectos",
            title="Fuentes y citas (BibTeX/Biber)",
            description=r"Sincroniza referencias.bib con claves congeladas e inserta citas (\citep/\citet o \parencite/\textcite).",
            target_getter=lambda w: getattr(w, "proj_list", None),
            preferred_side="right",
        ),
    )

    return (
        TourScope(
            scope_id=SCOPE_MAIN,
            label="Recorrido principal",
            steps=main_steps,
            auto_first_time=False,
            summary="Biblioteca, navegación superior, lector, anotaciones y Ajustes.",
        ),
        TourScope(
            scope_id=SCOPE_EDITOR,
            label="Editor LaTeX / MD",
            steps=editor_steps,
            auto_first_time=True,
            summary="Mini-tour de primera vez para editar, auto-compilar y previsualizar.",
        ),
        TourScope(
            scope_id=SCOPE_QUANT_IDE,
            label="IDE cuantitativo",
            steps=ide_steps,
            auto_first_time=True,
            summary="Mini-tour de primera vez para scripts Python, SymPy y exportación.",
        ),
        TourScope(
            scope_id=SCOPE_THESIS_STUDIO,
            label="Proyectos (Thesis Studio)",
            steps=studio_steps,
            auto_first_time=True,
            summary="Mini-tour de primera vez para proyectos, carpetas y bibliografía.",
        ),
    )


def register_all_scopes() -> tuple[TourScope, ...]:
    """Registra de forma idempotente los ámbitos de tutorial de ArfeX."""
    global _REGISTERED
    scopes = build_scopes()
    for sc in scopes:
        register_scope(sc)
    _REGISTERED = True
    return scopes


def ensure_registered() -> None:
    if not _REGISTERED or get_scope(SCOPE_MAIN) is None:
        register_all_scopes()
