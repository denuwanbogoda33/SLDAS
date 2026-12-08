"""SLDAS Ultimate — Sri Lankan Atmospheric Alert System.

Fetches the Department of Meteorology's public APIs and CAP RSS feed.
Dependencies: pip install PyQt5 requests
Run: python sldas_ultimate.py
"""

import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

BASE = "https://meteo.gov.lk/api"
ENDPOINTS = {
    "warnings": f"{BASE}/warnings/public",
    "settings": f"{BASE}/settings",
    "announcement": f"{BASE}/settings/announcement",
    "nwp_stations": f"{BASE}/nwp/stations",
    "stations_now": f"{BASE}/weather/public/stations-now",
    "now": f"{BASE}/weather/public/now",
    "forecast": f"{BASE}/forecast-products/general/latest",
    "rss": "https://was.meteo.gov.lk/cap/en/rss.xml",
}
DEFAULT_LAT, DEFAULT_LON = 6.84400, 80.00240
REQUEST_TIMEOUT = (5, 20)


def fetch_json(session, url, params=None):
    response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise ValueError(
            f"Expected JSON from {response.url}; received "
            f"{response.headers.get('Content-Type', 'unknown content type')}"
        ) from exc


def fetch_rss(session, url):
    response = session.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    root = ET.fromstring(response.content)
    items = []
    for item in root.findall(".//item"):
        items.append({
            "title": item.findtext("title", ""),
            "description": item.findtext("description", ""),
            "link": item.findtext("link", ""),
            "pubDate": item.findtext("pubDate", ""),
        })
    if not items:
        namespace = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", namespace):
            link = entry.find("atom:link", namespace)
            items.append({
                "title": entry.findtext("atom:title", "", namespace),
                "description": entry.findtext("atom:summary", "", namespace),
                "link": link.get("href", "") if link is not None else "",
                "pubDate": entry.findtext("atom:updated", "", namespace),
            })
    return items


def format_data(value):
    if value is None:
        return "No data returned."
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


class DataWorker(QThread):
    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def run(self):
        session = requests.Session()
        session.headers.update({
            "User-Agent": "SLDAS-Ultimate/2.0 (public weather client)",
            "Accept": "application/json, application/xml, text/xml, */*",
        })
        requests_to_run = [
            ("warnings", lambda: fetch_json(session, ENDPOINTS["warnings"])),
            ("settings", lambda: fetch_json(session, ENDPOINTS["settings"])),
            ("announcement", lambda: fetch_json(session, ENDPOINTS["announcement"])),
            ("nwp_stations", lambda: fetch_json(session, ENDPOINTS["nwp_stations"])),
            ("stations_now", lambda: fetch_json(session, ENDPOINTS["stations_now"])),
            ("now", lambda: fetch_json(session, ENDPOINTS["now"], {
                "lat": f"{DEFAULT_LAT:.5f}", "lon": f"{DEFAULT_LON:.5f}"
            })),
            ("forecast", lambda: fetch_json(session, ENDPOINTS["forecast"], {"lang": "en"})),
            ("rss", lambda: fetch_rss(session, ENDPOINTS["rss"])),
        ]
        data, errors = {}, {}
        for name, request_fn in requests_to_run:
            try:
                data[name] = request_fn()
            except Exception as exc:
                errors[name] = f"{type(exc).__name__}: {exc}"
        session.close()
        data["_errors"] = errors
        data["_fetched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        if not any(key in data for key in ("warnings", "now", "forecast", "stations_now")):
            self.failed.emit(format_data(errors))
        else:
            self.succeeded.emit(data)


class SLDASApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SLDAS Ultimate — Sri Lankan Atmospheric Alert System")
        self.resize(1100, 760)
        self.worker = None
        self.data = {}

        root = QWidget()
        layout = QVBoxLayout(root)
        self.setCentralWidget(root)

        header = QHBoxLayout()
        header.addWidget(QLabel("⛈  SLDAS | Sri Lanka weather alerts"))
        header.addStretch(1)
        self.status = QLabel("Not refreshed")
        header.addWidget(self.status)
        self.refresh_button = QPushButton("Refresh official data")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.views = {}
        for key, title in (
            ("overview", "Overview"), ("warnings", "Warnings / CAP"),
            ("forecast", "Official forecast"), ("observations", "Stations"),
            ("other", "Settings & NWP"),
        ):
            view = QTextEdit()
            view.setReadOnly(True)
            view.setPlaceholderText("Refresh to load data.")
            self.views[key] = view
            self.tabs.addTab(view, title)
        self.views["overview"].setPlainText("Fetching the latest official data…")
        self.refresh()

    def refresh(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self.refresh_button.setEnabled(False)
        self.status.setText("Loading official APIs…")
        self.worker = DataWorker(self)
        self.worker.succeeded.connect(self.show_data)
        self.worker.failed.connect(self.fetch_failed)
        self.worker.finished.connect(lambda: self.refresh_button.setEnabled(True))
        self.worker.start()

    def show_data(self, data):
        self.data = data
        errors = data.get("_errors", {})
        self.status.setText(
            f"Updated {data.get('_fetched_at', '')} | {len(errors)} endpoint error(s)"
        )
        self.views["overview"].setPlainText(
            "OFFICIAL ANNOUNCEMENT\n" + format_data(data.get("announcement"))
            + "\n\nCURRENT CONDITIONS (6.84400, 80.00240)\n"
            + format_data(data.get("now"))
            + "\n\nPUBLIC WARNINGS\n" + format_data(data.get("warnings"))
        )
        self.views["warnings"].setPlainText(
            "PUBLIC WARNINGS API\n" + format_data(data.get("warnings"))
            + "\n\nCAP RSS FEED\n" + format_data(data.get("rss", []))
        )
        self.views["forecast"].setPlainText(format_data(data.get("forecast")))
        self.views["observations"].setPlainText(
            "STATIONS NOW\n" + format_data(data.get("stations_now"))
            + "\n\nNWP STATIONS\n" + format_data(data.get("nwp_stations"))
            + "\n\nLOCAL CURRENT WEATHER\n" + format_data(data.get("now"))
        )
        self.views["other"].setPlainText(
            "SETTINGS\n" + format_data(data.get("settings"))
            + "\n\nENDPOINT ERRORS\n" + format_data(errors)
        )

    def fetch_failed(self, message):
        self.status.setText("Unable to load public APIs")
        self.views["overview"].setPlainText(
            "All primary data requests failed:\n" + message
            + "\n\nCheck your connection and try again."
        )


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SLDAS Ultimate")
    window = SLDASApp()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
