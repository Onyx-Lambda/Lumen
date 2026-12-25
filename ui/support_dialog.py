"""Diálogo discreto de apoyo / donaciones opcionales (BTC y SOL) para Lumen."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DonationWallet:
    key: str
    label: str
    network: str
    address: str


def configured_wallets(cfg=None) -> list[DonationWallet]:
    """Devuelve las direcciones de donación configuradas en ``config.py``."""
    if cfg is None:
        import config as cfg  # noqa: PLC0415

    btc = (getattr(cfg, "DONATION_BTC_ADDRESS", "") or "").strip()
    sol = (getattr(cfg, "DONATION_SOL_ADDRESS", "") or "").strip()
    return [
        DonationWallet(key="btc", label="Bitcoin (BTC)", network="Red Bitcoin", address=btc),
        DonationWallet(key="sol", label="Solana (SOL)", network="Red Solana", address=sol),
    ]


def open_support_dialog(parent=None) -> None:
    """Abre un diálogo minimalista y no invasivo con direcciones BTC y SOL."""
    import config as _cfg  # noqa: PLC0415
    from PySide6.QtWidgets import (  # noqa: PLC0415
        QApplication,
        QDialog,
        QDialogButtonBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
    )

    wallets = configured_wallets(_cfg)

    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Apoyar {_cfg.APP}")
    dlg.setMinimumWidth(480)
    layout = QVBoxLayout(dlg)

    intro = QLabel(
        f"{_cfg.APP} es local y gratuito. Si te resulta útil y quieres apoyar su desarrollo, "
        "puedes hacerlo de forma totalmente opcional mediante estas redes:"
    )
    intro.setWordWrap(True)
    layout.addWidget(intro)

    status_lbl = QLabel("")
    status_lbl.setStyleSheet("color: #6b7280; font-size: 12px;")

    for w in wallets:
        header = QLabel(
            f"<b>{w.label}</b> — <span style='color:#6b7280;'>{w.network} "
            "(verifica la red antes de enviar)</span>"
        )
        from PySide6.QtCore import QSize as _SupQSize
        from PySide6.QtWidgets import QHBoxLayout as _SupQHBox
        from theme import load_icon as _load_sup_icon
        _sup_theme = "night" if dlg.palette().color(dlg.backgroundRole()).lightness() < 128 else "day"
        _coin_svg = {"btc": "btc.svg", "sol": "sol.svg"}.get(getattr(w, "key", ""), "")
        _hdr_row = _SupQHBox()
        _hdr_row.setSpacing(6)
        if _coin_svg:
            _coin_lbl = QLabel()
            _coin_lbl.setPixmap(_load_sup_icon(_coin_svg, _sup_theme).pixmap(_SupQSize(18, 18)))
            _hdr_row.addWidget(_coin_lbl)
        _hdr_row.addWidget(header, 1)
        layout.addLayout(_hdr_row)

        row = QHBoxLayout()
        field = QLineEdit()
        field.setReadOnly(True)
        btn = QPushButton("Copiar")
        if w.address:
            field.setText(w.address)
            field.setCursorPosition(0)
            btn.clicked.connect(
                lambda _checked=False, addr=w.address, lbl=w.label: (
                    QApplication.clipboard().setText(addr),
                    status_lbl.setText(f"Dirección de {lbl} copiada al portapapeles."),
                )
            )
        else:
            field.setPlaceholderText("Sin configurar (edita config.py)")
            btn.setEnabled(False)

        row.addWidget(field, 1)
        row.addWidget(btn)
        layout.addLayout(row)

    layout.addWidget(status_lbl)

    if not any(w.address for w in wallets):
        hint = QLabel(
            "Configura DONATION_BTC_ADDRESS y DONATION_SOL_ADDRESS en config.py "
            "para habilitar el botón de copia."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6b7280; font-size: 12px;")
        layout.addWidget(hint)

    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    close_btn = buttons.button(QDialogButtonBox.Close)
    if close_btn is not None:
        close_btn.setText("Cerrar")
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    dlg.exec()
