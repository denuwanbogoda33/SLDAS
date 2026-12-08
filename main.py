"""SLDAS — Sri Lankan Atmospheric Alert System.

Dependencies: pip install PyQt5 requests
Optional AI: set DEEPSEEK_API_KEY in the environment (do not hard-code keys).
"""

import html
import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from PyQt5.QtCore import QThread, pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

BASE = "https://meteo.gov.lk/api"
URLS = {
    "warnings": f"{BASE}/warnings/public",
    "settings": f"{BASE}/settings",
    "announcement": f"{BASE}/settings/announcement",
    "nwp_stations": f"{BASE}/nwp/stations",
    "stations_now": f"{BASE}/weather/public/stations-now",
    "forecast": f"{BASE}/forecast-products/general/latest",
    "rss": "https://was.meteo.gov.lk/cap/en/rss.xml",
}
NOW_URL = f"{BASE}/weather/public/now"
DEFAULT_LAT, DEFAULT_LON = 6.84400, 80.00240
HTTP = requests.Session()
HTTP.headers.update({"User-Agent": "SLDAS/2.0 (public weather client)", "Accept": "application/json, application/xml, text/xml, */*"})


def fetch_json(url, params=None):
    response = HTTP.get(url, params=params, timeout=(5, 20))
    response.raise_for_status()
    try:
        return response.json()
    except (requests.exceptions.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Expected JSON from {response.url}; got {response.headers.get('Content-Type', 'unknown content type')}") from exc


def fetch_rss(url):
    response = HTTP.get(url, timeout=(5, 20))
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
    # CAP feeds may be Atom-like; keep a useful fallback instead of crashing.
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns):
            link = entry.find("atom:link", ns)
            items.append({
                "title": entry.findtext("atom:title", "", ns),
                "description": entry.findtext("atom:summary", "", ns),
                "link": link.get("href", "") if link is not None else "",
                "pubDate": entry.findtext("atom:updated", "", ns),
            })
    return items


def pretty(value, limit=30000):
    """Render unknown/upgraded API schemas without assuming a fixed shape."""
    if value is None:
        return "No data returned."
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        text = str(value)
    if len(text) > limit:
        text = text[:limit] + "\n\n… (display truncated)"
    return text


class DataWorker(QThread):
    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, latitude, longitude, parent=None):
        super().__init__(parent)
        self.latitude, self.longitude = latitude, longitude

    def run(self):
        data, errors = {}, {}
        tasks = [
            ("warnings", lambda: fetch_json(URLS["warnings"])),
            ("settings", lambda: fetch_json(URLS["settings"])),
            ("announcement", lambda: fetch_json(URLS["announcement"])),
            ("nwp_stations", lambda: fetch_json(URLS["nwp_stations"])),
            ("stations_now", lambda: fetch_json(URLS["stations_now"])),
            ("now", lambda: fetch_json(NOW_URL, {"lat": f"{self.latitude:.5f}", "lon": f"{self.longitude:.5f}"})),
            ("forecast", lambda: fetch_json(URLS["forecast"], {"lang": "en"})),
            ("rss", lambda: fetch_rss(URLS["rss"])),
        ]
        for name, request_fn in tasks:
            try:
                data[name] = request_fn()
            except Exception as exc:
                errors[name] = f"{type(exc).__name__}: {exc}"
        data["_errors"] = errors
        data["_fetched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        if not any(k in data for k in ("warnings", "now", "forecast", "stations_now")):
            self.failed.emit(pretty(errors))
        else:
            self.succeeded.emit(data)


class AIWorker(QThread):
    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, prompt, api_key, model, parent=None):
        super().__init__(parent)
        self.prompt, self.api_key, self.model = prompt, api_key, model

    def run(self):
        if not self.api_key:
            self.failed.emit("No DeepSeek key configured. Set DEEPSEEK_API_KEY or enter a key in Settings.")
            return
        try:
            response = HTTP.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": "You are a cautious weather-information assistant. Use only supplied official data. Do not invent warnings, forecasts, or certainty. Clearly say when data is missing, and direct people to follow official Sri Lankan authorities for emergencies."},
                        {"role": "user", "content": self.prompt},
                    ],
                    "temperature": 0.2,
                },
                timeout=(8, 60),
            )
            response.raise_for_status()
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("DeepSeek returned an empty answer.")
            self.succeeded.emit(content.strip())
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class SLDAS(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SLDAS — Sri Lankan Atmospheric Alert System")
        self.resize(1100, 760)
        self.data = {}
        self.data_worker = None
        self.ai_worker = None
        self.api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()

        root = QWidget()
        outer = QVBoxLayout(root)
        self.setCentralWidget(root)
        header = QHBoxLayout()
        title = QLabel("⛈  SLDAS | Sri Lanka weather alerts")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        header.addWidget(title)
        header.addStretch(1)
        self.status = QLabel("Not refreshed")
        header.addWidget(self.status)
        self.refresh_button = QPushButton("Refresh official data")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        outer.addLayout(header)

        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self.views = {}
        for key, label in [
            ("overview", "Overview"), ("warnings", "Warnings / CAP"),
            ("forecast", "Official forecast"), ("observations", "Stations"),
            ("other", "Settings & NWP"), ("ai", "DeepSeek AI"),
        ]:
            page = QWidget()
            layout = QVBoxLayout(page)
            view = QTextEdit()
            view.setReadOnly(True)
            view.setPlaceholderText("Refresh to load data.")
            layout.addWidget(view)
            self.views[key] = view
            self.tabs.addTab(page, label)

        self.views["overview"].setPlainText("Fetching the latest official data…")
        self.setup_ai_tab()
        self.setStyleSheet("QMainWindow { background: #101725; color: #e8edf5; } QWidget { color: #e8edf5; } QTextEdit, QLineEdit, QComboBox { background: #182337; border: 1px solid #33425a; padding: 8px; } QPushButton { background: #36b9ad; color: #071b1a; padding: 9px 14px; font-weight: bold; } QTabBar::tab { background: #182337; padding: 10px; } QTabBar::tab:selected { background: #285154; }")
        self.refresh()

    def setup_ai_tab(self):
        page = self.tabs.widget(5)
        layout = page.layout()
        bar = QHBoxLayout()
        self.model = QComboBox()
        self.model.addItems(["deepseek-chat", "deepseek-reasoner"])
        bar.addWidget(QLabel("Model:"))
        bar.addWidget(self.model)
        self.key_input = QLineEdit(self.api_key)
        self.key_input.setEchoMode(QLineEdit.Password)
        self.key_input.setPlaceholderText("DeepSeek API key (or set DEEPSEEK_API_KEY)")
        self.key_input.setToolTip("Key is used in memory only and is not saved to disk.")
        bar.addWidget(self.key_input, 1)
        layout.insertLayout(0, bar)
        self.ai_question = QLineEdit()
        self.ai_question.setPlaceholderText("Ask about the latest official weather data…")
        layout.insertWidget(1, self.ai_question)
        self.ai_button = QPushButton("Ask DeepSeek")
        self.ai_button.clicked.connect(self.ask_ai)
        layout.insertWidget(2, self.ai_button)
        self.views["ai"].setPlainText("AI answers are generated from the currently loaded official API responses. Verify urgent advice with official alerts.")

    def refresh(self):
        if self.data_worker and self.data_worker.isRunning():
            return
        self.refresh_button.setEnabled(False)
        self.status.setText("Loading official APIs…")
        self.data_worker = DataWorker(DEFAULT_LAT, DEFAULT_LON, self)
        self.data_worker.succeeded.connect(self.show_data)
        self.data_worker.failed.connect(self.fetch_failed)
        self.data_worker.finished.connect(lambda: self.refresh_button.setEnabled(True))
        self.data_worker.start()

    def show_data(self, data):
        self.data = data
        errors = data.get("_errors", {})
        self.status.setText(f"Updated {data.get('_fetched_at', '')} | {len(errors)} endpoint error(s)")
        now_text = pretty(data.get("now"))
        warning_text = pretty(data.get("warnings"))
        announcement = pretty(data.get("announcement"))
        self.views["overview"].setPlainText(
            "OFFICIAL ANNOUNCEMENT\n" + announcement +
            "\n\nCURRENT CONDITIONS (6.84400, 80.00240)\n" + now_text +
            "\n\nACTIVE PUBLIC WARNINGS\n" + warning_text +
            "\n\nRefresh time: " + data.get("_fetched_at", "")
        )
        rss = data.get("rss", [])
        self.views["warnings"].setPlainText("PUBLIC WARNINGS API\n" + warning_text + "\n\nCAP RSS FEED\n" + pretty(rss))
        self.views["forecast"].setPlainText(pretty(data.get("forecast")))
        self.views["observations"].setPlainText("STATIONS NOW\n" + pretty(data.get("stations_now")) + "\n\nLOCAL CURRENT WEATHER\n" + now_text)
        self.views["other"].setPlainText("SETTINGS\n" + pretty(data.get("settings")) + "\n\nNWP STATIONS\n" + pretty(data.get("nwp_stations")))
        if errors:
            self.views["overview"].append("\n\nENDPOINT ERRORS (other feeds may still be available)\n" + pretty(errors))

    def fetch_failed(self, message):
        self.status.setText("Unable to load public APIs")
        self.views["overview"].setPlainText("All primary data requests failed:\n" + message + "\n\nCheck your connection and try refresh again.")

    def ask_ai(self):
        question = self.ai_question.text().strip()
        if not question:
            QMessageBox.information(self, "Question needed", "Enter a question first.")
            return
        if self.ai_worker and self.ai_worker.isRunning():
            return
        # Send only relevant public feed data; omit settings and API errors.
        context = {key: self.data.get(key) for key in ("warnings", "announcement", "now", "stations_now", "forecast", "rss") if key in self.data}
        prompt = "Official Sri Lankan weather data, as received (JSON):\n" + pretty(context, 18000) + "\n\nQuestion: " + question
        key = self.key_input.text().strip() or os.getenv("DEEPSEEK_API_KEY", "").strip()
        self.ai_button.setEnabled(False)
        self.views["ai"].setPlainText("Asking DeepSeek…")
        self.ai_worker = AIWorker(prompt, key, self.model.currentText(), self)
        self.ai_worker.succeeded.connect(self.ai_succeeded)
        self.ai_worker.failed.connect(self.ai_failed)
        self.ai_worker.finished.connect(lambda: self.ai_button.setEnabled(True))
        self.ai_worker.start()

    def ai_succeeded(self, text):
        self.views["ai"].setPlainText(text)

    def ai_failed(self, message):
        self.views["ai"].setPlainText("DeepSeek request failed:\n" + message + "\n\nCheck the key, model availability, network, and DeepSeek account quota.")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SLDAS")
    window = SLDAS()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
