"""Contenido estático, emblema SVG y portadas del tema secreto Nevermore."""
from __future__ import annotations

from typing import Any

NEVERMORE_THEME = "nevermore"

NEVERMORE_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none">
  <rect x="1.5" y="1.5" width="29" height="29" rx="7" fill="#0e0b12" stroke="#4a3d56" stroke-width="1.2"/>
  <path d="M7 25L10.5 11.5L16.5 7L22 9.5L28 12.5L21.5 16L19.5 20.5L21 25H7Z"
        fill="#16111c" stroke="#6e6178" stroke-width="1" stroke-linejoin="round"/>
  <path d="M7 25L15.5 27.5L21 25H7Z" fill="#6E1423"/>
  <path d="M17.2 10.5L18.05 12.65L20.2 13.5L18.05 14.35L17.2 16.5L16.35 14.35L14.2 13.5L16.35 12.65L17.2 10.5Z"
        fill="#a8243c"/>
</svg>"""

NEVERMORE_CARDS: tuple[dict[str, Any], ...] = (
    {
        "id": "wales",
        "section": "archivo",
        "cover_kicker": "CONOCIMIENTO LIBRE",
        "cover_title": "El democratizador\ndel conocimiento",
        "cover_author": "Jimmy Wales",
        "cover_palette": ("#1c1526", "#2c1e38", "#c9a96e"),
        "name": "Jimmy Wales",
        "meta": "Wikipedia · Enciclopedia colaborativa",
        "tag": "Conocimiento libre",
        "title": "El democratizador del conocimiento",
        "summary": (
            "Cofundador de Wikipedia. Impulsó un modelo enciclopédico abierto y "
            "colaborativo que materializó la idea de acercar el saber humano a "
            "cualquier persona con acceso a la red."
        ),
        "body_kind": "quote",
        "body_label": "Citas",
        "body_text": (
            "«Imagina un mundo en el que a cada persona del planeta se le conceda acceso libre "
            "a la suma de todo el conocimiento humano. Eso es lo que estamos haciendo.»\n\n"
            "«El conocimiento es nuestro recurso más importante: la única manera en que podemos "
            "progresar, mejorar la sociedad y, por consiguiente, hacer un mundo mejor.»"
        ),
        "doc_path": "",
        "doc_note": "Ficha de referencia · ranura lista para un texto con licencia libre (p. ej. CC BY-SA).",
    },
    {
        "id": "elbakyan",
        "section": "archivo",
        "cover_kicker": "ACCESO ABIERTO",
        "cover_title": "La «Robin Hood»\nde la ciencia",
        "cover_author": "Alexandra Elbakyan",
        "cover_palette": ("#23121b", "#3a1626", "#d46b7e"),
        "name": "Alexandra Elbakyan",
        "meta": "Sci-Hub · Publicación científica (2011)",
        "tag": "Acceso abierto",
        "title": "La «Robin Hood» de la ciencia",
        "summary": (
            "Creó Sci-Hub en 2011, a los 22 años, para paliar la falta de acceso a "
            "artículos científicos en su universidad de Kazajistán. Describe el "
            "proyecto como una vía para «liberar el conocimiento para democratizar "
            "la educación»."
        ),
        "body_kind": "quote",
        "body_label": "Cita",
        "body_text": "«La gente debería tener acceso al conocimiento sin ninguna restricción.»",
        "doc_path": "",
        "doc_note": "Ficha de referencia · ranura lista para un texto propio o con licencia libre verificada.",
    },
    {
        "id": "anna",
        "section": "archivo",
        "cover_kicker": "ARCHIVO DIGITAL",
        "cover_title": "La guardiana\ndel conocimiento",
        "cover_author": "Anna Archivist",
        "cover_palette": ("#141923", "#1e2736", "#9fb4d1"),
        "name": "Anna (Anna's Archive)",
        "meta": "Anna's Archive · Metabuscador abierto",
        "tag": "Archivo digital",
        "title": "La guardiana del conocimiento",
        "summary": (
            "Fundadora bajo el seudónimo «Anna Archivist» del metabuscador abierto "
            "y descentralizado Anna's Archive. Su meta declarada es «catalogar todos "
            "los libros que existen» y «seguir el progreso de la humanidad hacia la "
            "meta de que todos estos libros estén fácilmente disponibles en formato digital»."
        ),
        "body_kind": "quote",
        "body_label": "Lema",
        "body_text": "«El conocimiento está siendo monopolizado permanentemente en servidores privados.»",
        "doc_path": "",
        "doc_note": "Ficha de referencia · ranura lista para documentación abierta verificada.",
    },
)

NEVERMORE_DETRACTORS: tuple[dict[str, Any], ...] = (
    {
        "id": "big_5",
        "section": "detractores",
        "cover_kicker": "EXPEDIENTE · 01",
        "cover_title": "El «Big 5»\neditorial",
        "cover_author": "Revistas académicas",
        "cover_palette": ("#1c1a1f", "#262129", "#b08b82"),
        "name": "Elsevier, Springer Nature, Wiley, Taylor & Francis y SAGE",
        "meta": "Big 5 · Concentración editorial",
        "tag": "Revistas académicas",
        "title": "El «Big 5» de la edición académica",
        "summary": (
            "Los cinco mayores grupos editoriales —Elsevier, Springer Nature, Wiley, "
            "Taylor & Francis y SAGE— concentran más del 50 % del mercado de revistas "
            "académicas."
        ),
        "body_kind": "thesis",
        "body_label": "Modelo de negocio",
        "body_text": (
            "Su modelo de negocio se basa en cercar el conocimiento público y "
            "explotar el trabajo gratuito de los académicos."
        ),
        "doc_path": "",
        "doc_note": "Expediente de referencia · ranura lista para un estudio en acceso abierto.",
    },
    {
        "id": "palantir",
        "section": "detractores",
        "cover_kicker": "EXPEDIENTE · 02",
        "cover_title": "Palantir",
        "cover_author": "Datos y vigilancia",
        "cover_palette": ("#181b1d", "#21272b", "#8ea1a8"),
        "name": "Palantir Technologies",
        "meta": "Fundada en 2003 · Software propietario",
        "tag": "Datos y vigilancia",
        "title": "Analítica masiva de datos y plataformas cerradas",
        "summary": (
            "Empresa de software fundada en 2003, especializada en integración y "
            "análisis masivo de datos e inteligencia para gobiernos, fuerzas armadas "
            "y corporaciones (plataformas como Gotham y Foundry)."
        ),
        "body_kind": "thesis",
        "body_label": "Nota",
        "body_text": (
            "Opera mediante plataformas cerradas y opacas orientadas a centralizar "
            "grandes volúmenes de información bajo control estatal y corporativo."
        ),
        "doc_path": "",
        "doc_note": "Expediente de referencia · ranura lista para un informe o ensayo en acceso abierto.",
    },
    {
        "id": "friedman",
        "section": "detractores",
        "cover_kicker": "EXPEDIENTE · 03",
        "cover_title": "Capitalism\nand Freedom",
        "cover_author": "Milton Friedman",
        "cover_palette": ("#1c1a17", "#29251e", "#b29c76"),
        "name": "Milton Friedman",
        "meta": "1962 · Escuela de Chicago",
        "tag": "Educación y mercado",
        "title": "Capitalism and Freedom (1962)",
        "summary": (
            "Economista estadounidense asociado a la Escuela de Chicago. En su obra "
            "Capitalism and Freedom (1962) planteó reorganizar el sistema escolar "
            "bajo mecanismos de mercado."
        ),
        "body_kind": "thesis",
        "body_label": "Propuesta clave",
        "body_text": (
            "Propuso separar la financiación de la provisión educativa mediante "
            "vales o vouchers que las familias pudieran usar para elegir escuela, "
            "incluidas las privadas."
        ),
        "doc_path": "",
        "doc_note": "La obra original de 1962 tiene derechos de autor · ranura lista para reseña abierta.",
    },
)
