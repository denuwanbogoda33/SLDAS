"""SLDAS — Sri Lankan Atmospheric Alert System.

Dependencies: pip install PyQt5 requests
Free local AI (optional): install Ollama, then run `ollama pull qwen2.5:3b`.
Ollama runs on localhost and does not require an API key or paid AI service.
"""

import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from PyQt5.QtCore import QThread, pyqtSignal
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
HTTP.headers.update({"User-Agent": "SLDAS/2.1 (public weather client)", "Accept": "application/json, application/xml, text/xml, */*"})


def fetch_json(url, params=None):
    response = HTTP.get(url, params=params, timeout=(5, 20))
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise ValueError(f"Expected JSON from {response.url}; got {response.headers.get('Content-Type', 'unknown content type')}") from exc


def fetch_rss(url):
    response = HTTP.get(url, timeout=(5, 20))
    response.raise_for_status()
    root = ET.fromstring(response.content)
    items = []
    for item in root.findall(".//item"):
        items.append({"title": item.findtext("title", ""), "description": item.findtext("description", ""), "link": item.findtext("link", ""), "pubDate": item.findtext("pubDate", "")})
    if not items:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns):
            link = entry.find("atom:link", ns)
            items.append({"title": entry.findtext("atom:title", "", ns), "description": entry.findtext("atom:summary", "", ns), "link": link.get("href", "") if link is not None else "", "pubDate": entry.findtext("atom:updated", "", ns)})
    return items


def pretty(value, limit=30000):
    if value is None:
        return "No data returned."
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "\n\n… (display truncated)"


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

    def __init__(self, prompt, model, parent=None):
        super().__init__(parent)
        self.prompt, self.model = prompt, model

    def run(self):
        try:
            # Ollama's local HTTP API: no API key, subscription, or cloud request.
            response = requests.post(
                "http://127.0.0.1:11434/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": "You are a cautious weather-information assistant. Use only supplied official data. Do not invent warnings, forecasts, or certainty. Clearly say when data is missing, and direct people to follow official Sri Lankan authorities for emergencies."},
                        {"role": "user", "content": self.prompt},
                    ],
                    "options": {"temperature": 0.2},
                },
                timeout=(5, 180),
            )
            response.raise_for_status()
            content = response.json().get("message", {}).get("content", "")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Ollama returned an empty answer. Check that the selected model is installed.")
            self.succeeded.emit(content.strip())
        except requests.exceptions.ConnectionError:
            self.failed.emit("Cannot connect to Ollama at http://127.0.0.1:11434. Install/start Ollama, then run `ollama pull qwen2.5:3b`.")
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
        for key, label in [("overview", "Overview"), ("warnings", "Warnings / CAP"), ("forecast", "Official forecast"), ("observations", "Stations"), ("other", "Settings & NWP"), ("ai", "Free local AI")]:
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
        layout = self.tabs.widget(5).layout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Free local Ollama model:"))
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(["qwen2.5:3b", "llama3.2:3b", "gemma3:4b"])
        row.addWidget(self.model, 1)
        layout.insertLayout(0, row)
        self.ai_question = QLineEdit()
        self.ai_question.setPlaceholderText("Ask about the latest official weather data…")
        layout.insertWidget(1, self.ai_question)
        self.ai_button = QPushButton("Ask local AI")
        self.ai_button.clicked.connect(self.ask_ai)
        layout.insertWidget(2, self.ai_button)
        self.views["ai"].setPlainText("Free, local AI via Ollama. Install Ollama and run `ollama pull qwen2.5:3b`. The model runs on your computer; no API key or paid cloud AI is used. Weather data is still fetched from the Department of Meteorology.")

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
        now_text, warning_text = pretty(data.get("now")), pretty(data.get("warnings"))
        self.views["overview"].setPlainText("OFFICIAL ANNOUNCEMENT\n" + pretty(data.get("announcement")) + "\n\nCURRENT CONDITIONS (6.84400, 80.00240)\n" + now_text + "\n\nACTIVE PUBLIC WARNINGS\n" + warning_text + "\n\nRefresh time: " + data.get("_fetched_at", ""))
        self.views["warnings"].setPlainText("PUBLIC WARNINGS API\n" + warning_text + "\n\nCAP RSS FEED\n" + pretty(data.get("rss", [])))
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
        context = {key: self.data.get(key) for key in ("warnings", "announcement", "now", "stations_now", "forecast", "rss") if key in self.data}
        prompt = "Official Sri Lankan weather data, as received (JSON):\n" + pretty(context, 18000) + "\n\nQuestion: " + question
        self.ai_button.setEnabled(False)
        self.views["ai"].setPlainText("Asking your local Ollama model…")
        self.ai_worker = AIWorker(prompt, self.model.currentText().strip(), self)
        self.ai_worker.succeeded.connect(lambda text: self.views["ai"].setPlainText(text))
        self.ai_worker.failed.connect(lambda message: self.views["ai"].setPlainText("Local AI request failed:\n" + message))
        self.ai_worker.finished.connect(lambda: self.ai_button.setEnabled(True))
        self.ai_worker.start()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SLDAS")
    window = SLDAS()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
