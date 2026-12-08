"""SLDAS Ultimate — Sri Lankan Atmospheric Alert System.

Combines the modern dashboard and climate tools with the official public
Meteorological Department API and CAP RSS feed.

Run with: python main.py
Core dependencies: PyQt5, requests
Optional: PyMuPDF (PDF previews), PyQtWebEngine (embedded radar)
"""

import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from PyQt5.QtCore import Qt, QSettings, QThread, QTimer, QUrl, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFormLayout, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QPushButton, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

try:
    from PyQt5.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None

API = "https://meteo.gov.lk/api"
ENDPOINTS = {
    "warnings": f"{API}/warnings/public",
    "settings": f"{API}/settings",
    "announcement": f"{API}/settings/announcement",
    "nwp_stations": f"{API}/nwp/stations",
    "stations_now": f"{API}/weather/public/stations-now",
    "now": f"{API}/weather/public/now",
    "forecast": f"{API}/forecast-products/general/latest",
    "rss": "https://was.meteo.gov.lk/cap/en/rss.xml",
}
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_FILE = os.path.join(os.path.expanduser("~"), ".sldas_cache.json")
REQUEST_TIMEOUT = (5, 20)
CITIES = [
    ("Thelijjawila", 6.7475, 80.1975), ("Colombo", 6.9271, 79.8612),
    ("Kandy", 7.2906, 80.6337), ("Galle", 6.0535, 80.2210),
    ("Jaffna", 9.6615, 80.0255), ("Negombo", 7.2008, 79.8737),
    ("Trincomalee", 8.5874, 81.2152), ("Batticaloa", 7.7310, 81.6747),
    ("Anuradhapura", 8.3114, 80.4037), ("Ratnapura", 6.6828, 80.4014),
    ("Badulla", 6.9934, 81.0550), ("Matara", 5.9549, 80.5550),
]


def fetch_json(session, url, params=None):
    response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise ValueError(f"Expected JSON from {response.url}") from exc


def fetch_rss(session):
    response = session.get(ENDPOINTS["rss"], timeout=REQUEST_TIMEOUT)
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


def pretty(value):
    if value is None:
        return "No data returned."
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


class OfficialDataWorker(QThread):
    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(str, dict)

    def run(self):
        data = {}
        errors = {}
        with requests.Session() as session:
            session.headers.update({
                "User-Agent": "SLDAS-Ultimate/3.0 (public weather client)",
                "Accept": "application/json, application/xml, text/xml, */*",
            })
            jobs = {
                "warnings": lambda: fetch_json(session, ENDPOINTS["warnings"]),
                "settings": lambda: fetch_json(session, ENDPOINTS["settings"]),
                "announcement": lambda: fetch_json(session, ENDPOINTS["announcement"]),
                "nwp_stations": lambda: fetch_json(session, ENDPOINTS["nwp_stations"]),
                "stations_now": lambda: fetch_json(session, ENDPOINTS["stations_now"]),
                "now": lambda: fetch_json(session, ENDPOINTS["now"], {
                    "lat": "6.84400", "lon": "80.00240",
                }),
                "forecast": lambda: fetch_json(session, ENDPOINTS["forecast"], {"lang": "en"}),
                "rss": lambda: fetch_rss(session),
            }
            for name, request_fn in jobs.items():
                try:
                    data[name] = request_fn()
                except Exception as exc:
                    errors[name] = f"{type(exc).__name__}: {exc}"

        data["_errors"] = errors
        data["_fetched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        if not any(key in data for key in ("warnings", "now", "forecast", "stations_now")):
            self.failed.emit(json.dumps(errors, ensure_ascii=False, indent=2), self.load_cache())
            return
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as cache:
                json.dump(data, cache, ensure_ascii=False)
        except OSError:
            pass
        self.succeeded.emit(data)

    @staticmethod
    def load_cache():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as cache:
                return json.load(cache)
        except (OSError, ValueError):
            return {}


class ClimateWorker(QThread):
    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, latitude, longitude, parent=None):
        super().__init__(parent)
        self.latitude = latitude
        self.longitude = longitude

    def run(self):
        try:
            response = requests.get(
                OPEN_METEO_URL,
                params={
                    "latitude": self.latitude,
                    "longitude": self.longitude,
                    "current_weather": True,
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,sunrise,sunset",
                    "hourly": "relativehumidity_2m,precipitation,surface_pressure",
                    "timezone": "auto",
                },
                timeout=12,
            )
            response.raise_for_status()
            self.succeeded.emit(response.json())
        except Exception as exc:
            self.failed.emit(str(exc))


class AIWorker(QThread):
    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, prompt, endpoint, key, parent=None):
        super().__init__(parent)
        self.prompt = prompt
        self.endpoint = endpoint
        self.key = key

    def run(self):
        try:
            if not self.key:
                raise ValueError("Add your Gemini API key in Settings first.")
            response = requests.post(
                self.endpoint,
                headers={"X-goog-api-key": self.key, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": self.prompt}]}]},
                timeout=25,
            )
            response.raise_for_status()
            body = response.json()
            texts = [
                part["text"]
                for candidate in body.get("candidates", [])
                for part in candidate.get("content", {}).get("parts", [])
                if part.get("text")
            ]
            if not texts:
                raise ValueError("Gemini returned no text.")
            self.succeeded.emit("\n".join(texts))
        except Exception as exc:
            self.failed.emit(str(exc))


class SLDASApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SLDAS Ultimate — Sri Lankan Atmospheric Alert System")
        self.resize(1180, 800)
        self.settings = QSettings("SLDAS", "SLDASUltimate")
        self.data = {}
        self.worker = None
        self.climate_worker = None
        self.ai_worker = None
        self.selected_city = CITIES[0]

        root = QWidget()
        layout = QVBoxLayout(root)
        self.setCentralWidget(root)
        header = QHBoxLayout()
        title = QLabel("⛈  SLDAS | Sri Lanka Weather Alerts")
        title.setStyleSheet("font-size:20px;font-weight:bold")
        header.addWidget(title)
        header.addStretch(1)
        self.status = QLabel("Not refreshed")
        header.addWidget(self.status)
        refresh = QPushButton("Refresh official data")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.views = {}
        self._add_text_tab("overview", "Overview")
        self._add_text_tab("warnings", "Warnings / CAP")
        self._add_text_tab("forecast", "Official Forecast")
        self._add_text_tab("observations", "Stations & NWP")
        self._build_climate_tab()
        self._build_ai_tab()
        self._build_emergency_tab()
        self._build_radar_tab()
        self._build_settings_tab()
        self.views["overview"].setPlainText("Fetching official weather data…")

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start(10 * 60 * 1000)
        self.refresh()

    def _add_text_tab(self, key, title):
        view = QTextEdit()
        view.setReadOnly(True)
        view.setPlaceholderText("Refresh to load data.")
        self.views[key] = view
        self.tabs.addTab(view, title)

    def _build_climate_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        self.city_combo = QComboBox()
        for city, latitude, longitude in CITIES:
            self.city_combo.addItem(city, (city, latitude, longitude))
        controls.addWidget(QLabel("City:"))
        controls.addWidget(self.city_combo)
        button = QPushButton("Load forecast")
        button.clicked.connect(self.load_climate)
        controls.addWidget(button)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.climate_status = QLabel("Choose a city and load a forecast.")
        layout.addWidget(self.climate_status)
        self.climate_view = QTextEdit()
        self.climate_view.setReadOnly(True)
        layout.addWidget(self.climate_view)
        self.tabs.addTab(page, "Climate Outlook")

    def _build_ai_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.ai_question = QLineEdit()
        self.ai_question.setPlaceholderText("Ask about the forecast or weather safety")
        self.ai_simple = QCheckBox("Use simple language")
        self.ai_simple.setChecked(True)
        form.addRow("Question", self.ai_question)
        form.addRow("Style", self.ai_simple)
        layout.addLayout(form)
        button = QPushButton("Ask Gemini")
        button.clicked.connect(self.ask_ai)
        layout.addWidget(button)
        self.ai_status = QLabel("Configure a Gemini API key in Settings to use AI analysis.")
        layout.addWidget(self.ai_status)
        self.ai_view = QTextEdit()
        self.ai_view.setReadOnly(True)
        layout.addWidget(self.ai_view)
        self.tabs.addTab(page, "AI Analysis")

    def _build_emergency_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("National Emergency Hotlines"))
        for name, number in [
            ("Disaster Management Center", "117"), ("Police Emergency", "119"),
            ("Ambulance", "1990"), ("Fire & Rescue", "110"),
        ]:
            layout.addWidget(QLabel(f"{name}: {number}"))
        layout.addSpacing(12)
        layout.addWidget(QLabel("Safety guidance"))
        for advice in [
            "Tsunami: Move to high ground or inland immediately after a strong earthquake or official alert.",
            "Floods: Do not walk or drive through floodwater; move to higher ground.",
            "Lightning: Stay indoors and away from open fields and isolated trees.",
            "Landslides: Evacuate if you see new ground cracks, leaning trees, or muddy hillside water.",
        ]:
            label = QLabel(advice)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addStretch(1)
        self.tabs.addTab(page, "Emergency Hub")

    def _build_radar_tab(self):
        if QWebEngineView is None:
            page = QLabel("Embedded radar is optional. Install PyQtWebEngine to enable it.")
            page.setAlignment(Qt.AlignCenter)
        else:
            page = QWebEngineView()
            page.setUrl(QUrl(
                "https://embed.windy.com/embed.html?type=map&location=coordinates"
                "&metricRain=mm&metricTemp=%C2%B0C&metricWind=km/h&zoom=7"
                "&overlay=rain&product=ecmwf&level=surface&lat=7.873&lon=80.772"
            ))
        self.tabs.addTab(page, "Live Radar")

    def _build_settings_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.gemini_endpoint = QLineEdit(self.settings.value(
            "gemini_api_endpoint",
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent",
        ))
        self.gemini_key = QLineEdit(self.settings.value("gemini_api_key", ""))
        self.gemini_key.setEchoMode(QLineEdit.Password)
        form.addRow("Gemini API endpoint", self.gemini_endpoint)
        form.addRow("Gemini API key", self.gemini_key)
        layout.addLayout(form)
        save = QPushButton("Save settings")
        save.clicked.connect(self.save_settings)
        layout.addWidget(save)
        layout.addWidget(QLabel("The API key is stored locally using QSettings."))
        layout.addStretch(1)
        self.tabs.addTab(page, "Settings")

    def save_settings(self):
        self.settings.setValue("gemini_api_endpoint", self.gemini_endpoint.text().strip())
        self.settings.setValue("gemini_api_key", self.gemini_key.text().strip())
        self.status.setText("Settings saved")

    def refresh(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self.status.setText("Loading official APIs…")
        self.worker = OfficialDataWorker(self)
        self.worker.succeeded.connect(self.show_data)
        self.worker.failed.connect(self.fetch_failed)
        self.worker.start()

    def show_data(self, data):
        self.data = data
        errors = data.get("_errors", {})
        self.status.setText(
            f"Updated {data.get('_fetched_at', '')} | {len(errors)} endpoint error(s)"
        )
        self.views["overview"].setPlainText(
            "OFFICIAL ANNOUNCEMENT\n" + pretty(data.get("announcement"))
            + "\n\nCURRENT CONDITIONS\n" + pretty(data.get("now"))
            + "\n\nPUBLIC WARNINGS\n" + pretty(data.get("warnings"))
        )
        self.views["warnings"].setPlainText(
            "PUBLIC WARNINGS API\n" + pretty(data.get("warnings"))
            + "\n\nCAP RSS FEED\n" + pretty(data.get("rss", []))
        )
        self.views["forecast"].setPlainText(pretty(data.get("forecast")))
        self.views["observations"].setPlainText(
            "STATIONS NOW\n" + pretty(data.get("stations_now"))
            + "\n\nNWP STATIONS\n" + pretty(data.get("nwp_stations"))
            + "\n\nENDPOINT ERRORS\n" + pretty(errors)
        )

    def fetch_failed(self, message, cached):
        if cached:
            self.show_data(cached)
            self.status.setText("Offline — showing cached data")
        else:
            self.status.setText("Unable to load public APIs")
            self.views["overview"].setPlainText(
                "All primary data requests failed:\n" + message
                + "\n\nCheck your connection and try again."
            )

    def load_climate(self):
        city, latitude, longitude = self.city_combo.currentData()
        self.climate_status.setText(f"Loading forecast for {city}…")
        self.climate_worker = ClimateWorker(latitude, longitude, self)
        self.climate_worker.succeeded.connect(self.show_climate)
        self.climate_worker.failed.connect(lambda error: self.climate_status.setText(f"Forecast failed: {error}"))
        self.climate_worker.start()

    def show_climate(self, data):
        current = data.get("current_weather", {})
        daily = data.get("daily", {})
        hourly = data.get("hourly", {})
        rain = sum((hourly.get("precipitation") or [])[:24])
        humidity_values = hourly.get("relativehumidity_2m") or []
        humidity = humidity_values[0] if humidity_values else "Unavailable"
        text = (
            f"Current temperature: {current.get('temperature', 'Unavailable')} °C\n"
            f"Wind speed: {current.get('windspeed', 'Unavailable')} km/h\n"
            f"Humidity: {humidity}\nRain in next 24 hours: {rain:.1f} mm\n\n"
            "DAILY OUTLOOK\n"
        )
        highs = daily.get("temperature_2m_max", [])
        lows = daily.get("temperature_2m_min", [])
        rain_days = daily.get("precipitation_sum", [])
        for index, high in enumerate(highs[:5]):
            low = lows[index] if index < len(lows) else "—"
            rain_day = rain_days[index] if index < len(rain_days) else "—"
            text += f"Day {index + 1}: high {high} °C, low {low} °C, rain {rain_day} mm\n"
        self.climate_view.setPlainText(text)
        self.climate_status.setText("Forecast loaded from Open-Meteo.")

    def ask_ai(self):
        question = self.ai_question.text().strip()
        if not question:
            self.ai_status.setText("Enter a question first.")
            return
        style = "Use plain, simple language." if self.ai_simple.isChecked() else "Use precise meteorological terminology."
        prompt = (
            f"{style} Answer in English. Use only this official forecast context when relevant:\n"
            f"{pretty(self.data.get('forecast', 'unavailable'))[:5000]}\n"
            f"User question: {question}"
        )
        self.ai_status.setText("Asking Gemini…")
        self.ai_worker = AIWorker(
            prompt,
            self.gemini_endpoint.text().strip(),
            self.gemini_key.text().strip(),
            self,
        )
        self.ai_worker.succeeded.connect(self._ai_succeeded)
        self.ai_worker.failed.connect(self._ai_failed)
        self.ai_worker.start()

    def _ai_succeeded(self, text):
        self.ai_view.setPlainText(text)
        self.ai_status.setText("Analysis complete.")

    def _ai_failed(self, error):
        self.ai_view.setPlainText(error)
        self.ai_status.setText("AI request failed.")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SLDAS Ultimate")
    window = SLDASApp()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
