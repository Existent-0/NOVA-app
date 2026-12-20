"""About: version, credits, the non-affiliation notice, and the third-party notices."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPushButton, QVBoxLayout

from dudecmd import CONTACT_EMAIL, FEEDBACK_URL, REFERRAL_CODE, __version__
from dudecmd.ui.widgets.common import label, row
from dudecmd.update import REPO

DISCLAIMER = (
    "NOVA is an unofficial fan-made tool. It is not affiliated with, endorsed by, "
    "supported by, or connected to Cloud Imperium Games or Roberts Space Industries. "
    "Star Citizen®, Roberts Space Industries® and Cloud Imperium® are trademarks of Cloud "
    "Imperium Rights LLC. Some Macro Pad keys use Star Citizen icons that Cloud Imperium "
    "Games licenses for community tools; they belong to Cloud Imperium Games."
)


def install_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2]


class AboutDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About NOVA")
        self.resize(540, 470)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)
        lay.addWidget(label("NOVA", "title"))
        lay.addWidget(label(f"Version {__version__}  ·  Created by Existent_0", "subtitle"))
        lay.addWidget(
            label(
                "Voice commands for Star Citizen. Speech recognition runs on your own PC, so it "
                "works offline.",
                wrap=True,
            )
        )
        lay.addWidget(label(DISCLAIMER, "muted", wrap=True))
        lay.addWidget(
            label(
                "Built with faster-whisper, CTranslate2, the Whisper models, Qt (PySide6), "
                "RapidFuzz, PortAudio, SDL2, and other open-source parts. Their licenses are "
                "in the third-party notices.",
                "muted",
                wrap=True,
            )
        )
        lay.addWidget(
            label(
                "New to Star Citizen? Use my referral code "
                f"<b>{REFERRAL_CODE}</b> when you sign up.",
                wrap=True,
            )
        )
        # Discord for help; the email only for formal, direct correspondence.
        from dudecmd.ui.widgets.common import PALETTE

        link = f'style="color: {PALETTE.get("accent_light", "#B497E0")}"'
        contact = label(
            f'Help, bugs and feedback: the <a {link} href="{FEEDBACK_URL}">NOVA Discord</a>, '
            "the quickest way to reach me.<br>"
            "For professional inquiries or formal correspondence with the developer: "
            f'<a {link} href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>',
            wrap=True,
        )
        contact.setObjectName("aboutContact")
        contact.setOpenExternalLinks(True)
        lay.addWidget(contact)
        self.copy_code = QPushButton("Copy Referral Code")
        self.copy_code.clicked.connect(self._copy_code)
        lay.addLayout(row(self.copy_code))
        notices = QPushButton("Third-Party Notices")
        notices.clicked.connect(self._notices)
        site = QPushButton("Project Page")
        site.clicked.connect(self._site)
        lay.addLayout(row(notices, site))
        lay.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _copy_code(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(REFERRAL_CODE)
        self.copy_code.setText("Copied")

    def _notices(self) -> None:
        path = install_dir() / "THIRD_PARTY_NOTICES.txt"
        if path.exists():
            os.startfile(str(path))  # noqa: S606
        else:
            self._site()

    def _site(self) -> None:
        import webbrowser

        webbrowser.open(f"https://github.com/{REPO}")
