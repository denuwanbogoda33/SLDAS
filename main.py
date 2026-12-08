"""
SLDAS Ultimate — Sri Lankan Atmospheric Alert System
=====================================================
Modern PyQt5 desktop app that combines the official Meteorological Department
public API/CAP feed with Open-Meteo forecasts.

Run:
    python main.py
"""

import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

import requests

from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QSize, QSettings, QUrl, QPointF
from PyQt5.QtGui import QIcon, QPixmap, QPainter, QColor, QMovie, QImage, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QGridLayout, QFrame, QScrollArea, QStackedWidget,
    QTextEdit, QLineEdit, QSystemTrayIcon, QMenu, QAction, QSizePolicy,
    QGraphicsDropShadowEffect, QComboBox, QFormLayout, QCheckBox, QDialog,
)

try:
    from PyQt5.QtWebEngineWidgets import QWebEngineView
    HAS_WEBENGINE = True
except ImportError:
    QWebEngineView = None
    HAS_WEBENGINE = False

try:
    import fitz
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False

try:
    from PyQt5 import sip
except ImportError:
    import sip

# Official public API endpoints used by sldas_ultimate.py
METEO_API_BASE = "https://meteo.gov.lk/api"
METEO_ENDPOINTS = {
    "warnings": f"{METEO_API_BASE}/warnings/public",
    "settings": f"{METEO_API_BASE}/settings",
    "announcement": f"{METEO_API_BASE}/settings/announcement",
    "nwp_stations": f"{METEO_API_BASE}/nwp/stations",
    "stations_now": f"{METEO_API_BASE}/weather/public/stations-now",
    "now": f"{METEO_API_BASE}/weather/public/now",
    "forecast": f"{METEO_API_BASE}/forecast-products/general/latest",
    "rss": "https://was.meteo.gov.lk/cap/en/rss.xml",
}
BASE_SITE = "https://meteo.gov.lk/"
LOCAL_CACHE_FILE = os.path.join(os.path.expanduser("~"), ".sldas_cache.json")
MEDIA_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".sldas_media_cache")
os.makedirs(MEDIA_CACHE_DIR, exist_ok=True)

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_LAT, DEFAULT_LON = 6.84400, 80.00240
REQUEST_TIMEOUT = (5, 20)

SRI_LANKA_CITIES = [
    ("Thelijjawila", 6.7475, 80.1975), ("Colombo", 6.9271, 79.8612),
    ("Sri Jayawardenepura Kotte", 6.8833, 79.9072), ("Kandy", 7.2906, 80.6337),
    ("Galle", 6.0535, 80.2210), ("Jaffna", 9.6615, 80.0255),
    ("Negombo", 7.2008, 79.8737), ("Trincomalee", 8.5874, 81.2152),
    ("Batticaloa", 7.7310, 81.6747), ("Anuradhapura", 8.3114, 80.4037),
    ("Kurunegala", 7.4863, 80.3647), ("Ratnapura", 6.6828, 80.4014),
    ("Badulla", 6.9934, 81.0550), ("Matara", 5.9549, 80.5550),
    ("Nuwara Eliya", 6.9497, 80.7891), ("Dambulla", 7.8742, 80.6511),
    ("Matale", 7.4675, 80.6234), ("Kalmunai", 7.4167, 81.8167),
    ("Vavuniya", 8.7514, 80.4971), ("Hambantota", 6.1241, 81.1185),
    ("Puttalam", 8.0362, 79.8283),
]
PRIMARY_CLIMATE_LOCATION = {"name": "Thelijjawila, Sri Lanka", "latitude": 6.7475, "longitude": 80.1975}

WEATHER_CODE_MAP = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog", 51: "Light drizzle", 53: "Moderate drizzle",
    55: "Dense drizzle", 61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}
DEFAULT_AI_GEMINI_API_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"
FONT_SCALE_OPTIONS = {"Small": 0.85, "Medium": 1.0, "Large (Recommended)": 1.2, "Extra Large": 1.4}
AI_LANGUAGE_OPTIONS = {"English": "English", "සිංහල": "Sinhala"}
REFRESH_INTERVAL_OPTIONS = {"Every 5 minutes": 300000, "Every 10 minutes": 600000, "Every 15 minutes": 900000, "Every 30 minutes": 1800000}

EMERGENCY_HOTLINES = [("Disaster Management Center", "117"), ("Police Emergency", "119"), ("Ambulance", "1990"), ("Fire & Rescue", "110")]
SAFETY_SOPS = [
    ("Tsunami", "Move to high ground (10m+) or 2km inland immediately if you feel a strong quake or hear a siren. Don't wait for an official announcement."),
    ("Flash floods", "Never drive or walk through moving water. Move to higher floors or higher ground."),
    ("Lightning", "Unplug electronics, stay indoors, and avoid open fields and isolated trees until 30 minutes after the last thunder."),
    ("Heavy rain / landslide risk", "If you see new cracks, tilting trees or muddy water on a slope, evacuate immediately."),
]

COL_BG="#0f1420"; COL_BG_2="#141b2b"; COL_SIDEBAR="#0b0f18"; COL_CARD="#1a2334"
COL_CARD_HOVER="#212c42"; COL_CARD_BORDER="#26314a"; COL_ACCENT="#4fd1c5"; COL_ACCENT_2="#5b8def"
COL_WARN="#f6ad55"; COL_DANGER="#f56565"; COL_TEXT="#e8ecf3"; COL_TEXT_DIM="#8a93a6"; COL_TEXT_FAINT="#5c6478"

def build_qss(scale=1.0):
    def px(n): return f"{round(n*scale)}px"
    return f"""
QMainWindow {{ background:{COL_BG}; }} QWidget#Sidebar {{ background:{COL_SIDEBAR}; border-right:1px solid {COL_CARD_BORDER}; }}
QLabel#LogoTitle {{ color:{COL_ACCENT}; font-size:{px(22)}; font-weight:700; }} QLabel#LogoSub {{ color:{COL_TEXT_FAINT}; font-size:{px(11)}; }}
QPushButton#NavBtn {{ text-align:left; color:{COL_TEXT_DIM}; background:transparent; border:none; padding:12px 16px; font-size:{px(14)}; border-radius:8px; margin:2px 10px; }}
QPushButton#NavBtn:hover {{ background:{COL_CARD}; color:{COL_TEXT}; }} QPushButton#NavBtn:checked {{ background:{COL_CARD}; color:{COL_ACCENT}; font-weight:600; border-left:3px solid {COL_ACCENT}; }}
QWidget#TopBar {{ background:{COL_BG_2}; border-bottom:1px solid {COL_CARD_BORDER}; }} QLabel#PageTitle {{ color:{COL_TEXT}; font-size:{px(19)}; font-weight:700; }} QLabel#Countdown,QLabel#LastUpdated {{ color:{COL_TEXT_DIM}; font-size:{px(12)}; }}
QPushButton#RefreshBtn {{ background:{COL_ACCENT}; color:#04211f; border:none; border-radius:8px; padding:10px 20px; font-weight:700; font-size:{px(13)}; }} QPushButton#RefreshBtn:hover {{ background:{COL_ACCENT_2}; color:white; }}
QPushButton.ActionBtn {{ background:{COL_CARD_HOVER}; color:{COL_TEXT}; border:1px solid {COL_CARD_BORDER}; border-radius:8px; padding:10px 18px; font-size:{px(13)}; font-weight:600; }} QPushButton.ActionBtn:hover {{ border:1px solid {COL_ACCENT}; color:{COL_ACCENT}; }}
QWidget#Content,QScrollArea {{ background:{COL_BG}; border:none; }} QFrame.Card {{ background:{COL_CARD}; border:1px solid {COL_CARD_BORDER}; border-radius:12px; }} QFrame.DangerCard {{ background:#241417; border:1px solid #3d1c22; border-radius:12px; }}
QLabel.SectionTitle {{ color:{COL_TEXT}; font-size:{px(22)}; font-weight:700; }} QLabel.SectionSubtitle,QLabel.Faint {{ color:{COL_TEXT_FAINT}; font-size:{px(12)}; }} QLabel.CardHeading {{ color:{COL_ACCENT}; font-size:{px(16)}; font-weight:700; }} QLabel.DangerHeading {{ color:{COL_DANGER}; font-size:{px(16)}; font-weight:700; }} QLabel.CardLabel,QLabel.Body {{ color:{COL_TEXT}; font-size:{px(14)}; }} QLabel.CardStatus {{ color:{COL_TEXT_DIM}; font-size:{px(13)}; }}
QTextEdit {{ background:transparent; color:{COL_TEXT}; border:none; font-size:{px(14)}; padding:8px; }} QComboBox,QLineEdit {{ background:{COL_CARD}; color:{COL_TEXT}; border:1px solid {COL_CARD_BORDER}; border-radius:8px; padding:8px 12px; font-size:{px(13)}; min-width:200px; }}
QCheckBox {{ color:{COL_TEXT}; font-size:{px(13)}; spacing:8px; }}
"""

_ACTIVE_MEDIA_WORKERS=[]
def _track_worker(w):
    _ACTIVE_MEDIA_WORKERS.append(w)
    w.finished.connect(lambda: _ACTIVE_MEDIA_WORKERS.remove(w) if w in _ACTIVE_MEDIA_WORKERS else None)

def resolve_url(path):
    if not path: return None
    if path.startswith(("http://","https://")): return path
    return BASE_SITE+path.lstrip("/")

def clickable_link(text,url,parent=None):
    lbl=QLabel(parent)
    if url:
        lbl.setText(f'<a href="{url}" style="color:{COL_ACCENT_2};text-decoration:none">{text}</a>'); lbl.setTextFormat(Qt.RichText); lbl.setTextInteractionFlags(Qt.TextBrowserInteraction); lbl.setOpenExternalLinks(True)
    else:
        lbl.setText(f"{text} (unavailable)"); lbl.setStyleSheet(f"color:{COL_TEXT_FAINT}")
    return lbl

def add_drop_shadow(widget,blur=20,alpha=70):
    e=QGraphicsDropShadowEffect(widget); e.setBlurRadius(blur); e.setOffset(0,4); e.setColor(QColor(0,0,0,alpha)); widget.setGraphicsEffect(e)

def risk_badge(rain_mm=0,wind_kmh=0):
    rain_mm=rain_mm or 0; wind_kmh=wind_kmh or 0
    if rain_mm>=50 or wind_kmh>=60: text,color="High risk",COL_DANGER
    elif rain_mm>=15 or wind_kmh>=35: text,color="Moderate risk",COL_WARN
    else: text,color="Low risk",COL_ACCENT
    lbl=QLabel(f"● {text}"); lbl.setStyleSheet(f"color:{color};font-size:12px;font-weight:700;"); return lbl

class Card(QFrame):
    def __init__(self,parent=None,danger=False): super().__init__(parent); self.setProperty("class","DangerCard" if danger else "Card"); add_drop_shadow(self)

class MarkdownView(QTextEdit):
    def __init__(self,text="",parent=None):
        super().__init__(parent); self.setReadOnly(True); self.setFrameShape(QFrame.NoFrame); self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.MinimumExpanding); self.document().setDocumentMargin(0); self.document().documentLayout().documentSizeChanged.connect(self._adjust); self.setMinimumHeight(120); self.set_markdown(text)
    def set_markdown(self,text):
        text=text or ""
        try: self.setMarkdown(text)
        except AttributeError: self.setPlainText(text.replace("#","").replace("**",""))
        self.document().setTextWidth(self.viewport().width()); self._adjust()
    def resizeEvent(self,e): super().resizeEvent(e); self.document().setTextWidth(self.viewport().width()); self._adjust()
    def _adjust(self,*a): self.setFixedHeight(int(self.document().size().height())+16)

class Sparkline(QFrame):
    def __init__(self,values=None,color=COL_ACCENT,parent=None): super().__init__(parent); self.values=values or []; self.color=QColor(color); self.setMinimumHeight(90); self.setStyleSheet("background:#101622;border-radius:12px;")
    def setValues(self,v): self.values=v or []; self.update()
    def paintEvent(self,e):
        super().paintEvent(e)
        if not self.values:return
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing); w,h=self.width(),self.height(); vals=list(self.values); lo,hi=min(vals),max(vals)
        if lo==hi:lo-=1;hi+=1
        pts=[QPointF(12+(w-24)*i/max(1,len(vals)-1),12+(h-24)*(1-(v-lo)/(hi-lo))) for i,v in enumerate(vals)]
        p.setPen(QPen(self.color,2)); p.drawPolyline(QPolygonF(pts))
        for pt in pts:p.setBrush(self.color);p.drawEllipse(pt,3,3)

def section_title(text,subtitle=None):
    w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(0,0,0,0); t=QLabel(text); t.setProperty("class","SectionTitle"); l.addWidget(t)
    if subtitle:s=QLabel(subtitle); s.setProperty("class","SectionSubtitle"); l.addWidget(s)
    return w

def scroll_wrap(inner): s=QScrollArea(); s.setWidgetResizable(True); s.setWidget(inner); s.setFrameShape(QFrame.NoFrame); return s

def placeholder_page(title,sub,icon="🗺"):
    w=QWidget(); l=QVBoxLayout(w); l.addStretch(); a=QLabel(icon); a.setAlignment(Qt.AlignCenter); a.setStyleSheet(f"font-size:60px;color:{COL_TEXT_FAINT}"); l.addWidget(a); b=QLabel(title); b.setAlignment(Qt.AlignCenter); b.setStyleSheet(f"font-size:21px;font-weight:700;color:{COL_TEXT_DIM}"); l.addWidget(b); c=QLabel(sub); c.setAlignment(Qt.AlignCenter); c.setStyleSheet(f"font-size:14px;color:{COL_TEXT_FAINT}"); l.addWidget(c); l.addStretch(); return w

class MediaFetchWorker(QThread):
    finished_ok=pyqtSignal(str,bytes); finished_err=pyqtSignal(str,str)
    def __init__(self,url,parent=None): super().__init__(parent); self.url=url
    def run(self):
        try:
            r=requests.get(self.url,timeout=20,headers={"User-Agent":"SLDAS-Ultimate/2.0"}); r.raise_for_status(); data=r.content
            key=__import__('hashlib').sha1(self.url.encode()).hexdigest(); path=os.path.join(MEDIA_CACHE_DIR,key+(".pdf" if self.url.lower().endswith(".pdf") else ".gif"))
            try:
                with open(path,"wb") as f:f.write(data)
            except OSError:pass
            self.finished_ok.emit(self.url,data)
        except Exception as e:self.finished_err.emit(self.url,str(e))

class GifPreview(QFrame):
    def __init__(self,url,max_width=900,parent=None):
        super().__init__(parent); self.url=url; self.max_width=max_width; self.movie=None; l=QVBoxLayout(self); l.setContentsMargins(0,0,0,0); self.img=QLabel("Loading preview…"); self.img.setAlignment(Qt.AlignCenter); self.img.setMinimumHeight(320); self.img.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding); l.addWidget(self.img)
        if url:self.worker=MediaFetchWorker(url); self.worker.finished_ok.connect(self._ok); self.worker.finished_err.connect(lambda u,e:setattr(self.img,"text",f"Preview unavailable ({e})")); _track_worker(self.worker); self.worker.start()
        else:self.img.setText("No preview available")
    def _ok(self,u,data):
        key=__import__('hashlib').sha1(u.encode()).hexdigest(); path=os.path.join(MEDIA_CACHE_DIR,key+".gif"); self.movie=QMovie(path); self._size(); self.img.setMovie(self.movie); self.movie.start()
    def resizeEvent(self,e): super().resizeEvent(e); self._size() if self.movie else None
    def _size(self):
        w=min(max(100,self.width()),self.max_width); h=int(w*.62); self.movie.setScaledSize(QSize(w,h)); self.img.setMinimumHeight(h)

class PdfViewerDialog(QDialog):
    def __init__(self,url,parent=None):
        super().__init__(parent); self.setWindowTitle("PDF Viewer"); self.resize(920,700); self.pages=[]; self.index=0
        l=QVBoxLayout(self); self.label=QLabel("Loading PDF…"); self.label.setAlignment(Qt.AlignCenter); l.addWidget(self.label,1); nav=QHBoxLayout(); self.prev=QPushButton("◀ Prev"); self.next=QPushButton("Next ▶"); self.page=QLabel(""); nav.addWidget(self.prev);nav.addStretch();nav.addWidget(self.page);nav.addStretch();nav.addWidget(self.next);l.addLayout(nav)
        if not HAS_FITZ:self.label.setText("Install pymupdf to view PDFs.");return
        self.worker=MediaFetchWorker(url); self.worker.finished_ok.connect(self._ok); self.worker.finished_err.connect(lambda u,e:self.label.setText(f"Failed to load: {e}")); _track_worker(self.worker); self.worker.start(); self.prev.clicked.connect(lambda:self._move(-1)); self.next.clicked.connect(lambda:self._move(1))
    def _ok(self,u,data):
        try:
            doc=fitz.open(stream=data,filetype="pdf")
            for i in range(doc.page_count):
                p=doc.load_page(i); zoom=max(1,(self.width()-80)/p.rect.width); pix=p.get_pixmap(matrix=fitz.Matrix(zoom,zoom)); self.pages.append(QPixmap.fromImage(QImage(pix.samples,pix.width,pix.height,pix.stride,QImage.Format_RGB888)))
            doc.close(); self._show()
        except Exception as e:self.label.setText(f"Preview failed: {e}")
    def _move(self,d):
        ni=max(0,min(len(self.pages)-1,self.index+d))
        if ni!=self.index:self.index=ni;self._show()
    def _show(self):
        if not self.pages:return
        self.label.setPixmap(self.pages[self.index].scaled(self.label.width(),self.label.height(),Qt.KeepAspectRatio,Qt.SmoothTransformation));self.page.setText(f"Page {self.index+1} / {len(self.pages)}")
    def resizeEvent(self,e):super().resizeEvent(e);self._show()

# Official Meteorological Department API and CAP RSS worker
def fetch_json(session,url,params=None):
    r=session.get(url,params=params,timeout=REQUEST_TIMEOUT); r.raise_for_status()
    try:return r.json()
    except ValueError as exc:raise ValueError(f"Expected JSON from {r.url}; got {r.headers.get('Content-Type','unknown')}") from exc

def fetch_rss(session,url):
    r=session.get(url,timeout=REQUEST_TIMEOUT); r.raise_for_status(); root=ET.fromstring(r.content); out=[]
    for item in root.findall(".//item"):
        out.append({"title":item.findtext("title",""),"description":item.findtext("description",""),"link":item.findtext("link",""),"pubDate":item.findtext("pubDate","")})
    if not out:
        ns={"atom":"http://www.w3.org/2005/Atom"}
        for e in root.findall(".//atom:entry",ns):
            link=e.find("atom:link",ns);out.append({"title":e.findtext("atom:title","",ns),"description":e.findtext("atom:summary","",ns),"link":link.get("href","") if link is not None else "","pubDate":e.findtext("atom:updated","",ns)})
    return out

class FetchWorker(QThread):
    finished_ok=pyqtSignal(dict); finished_err=pyqtSignal(str,dict)
    def run(self):
        session=requests.Session(); session.headers.update({"User-Agent":"SLDAS-Ultimate/2.0","Accept":"application/json,application/xml,text/xml,*/*"})
        jobs=[("warnings",lambda:fetch_json(session,METEO_ENDPOINTS["warnings"])),("settings",lambda:fetch_json(session,METEO_ENDPOINTS["settings"])),("announcement",lambda:fetch_json(session,METEO_ENDPOINTS["announcement"])),("nwp_stations",lambda:fetch_json(session,METEO_ENDPOINTS["nwp_stations"])),("stations_now",lambda:fetch_json(session,METEO_ENDPOINTS["stations_now"])),("now",lambda:fetch_json(session,METEO_ENDPOINTS["now"],{"lat":f"{DEFAULT_LAT:.5f}","lon":f"{DEFAULT_LON:.5f}"})),("forecast",lambda:fetch_json(session,METEO_ENDPOINTS["forecast"],{"lang":"en"})),("rss",lambda:fetch_rss(session,METEO_ENDPOINTS["rss"]))]
        data={};errors={}
        for name,fn in jobs:
            try:data[name]=fn()
            except Exception as exc:errors[name]=f"{type(exc).__name__}: {exc}"
        session.close(); data["_errors"]=errors; data["_fetched_at"]=datetime.now().astimezone().isoformat(timespec="seconds")
        if not any(k in data for k in ("warnings","now","forecast","stations_now")):self.finished_err.emit(json.dumps(errors,ensure_ascii=False),{}) ;return
        try:
            with open(LOCAL_CACHE_FILE,"w",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False)
        except OSError:pass
        self.finished_ok.emit(data)
    @staticmethod
    def load_cache():
        try:
            with open(LOCAL_CACHE_FILE,"r",encoding="utf-8") as f:return json.load(f)
        except Exception:return {}

class WeatherFetchWorker(QThread):
    finished_ok=pyqtSignal(dict); finished_err=pyqtSignal(str)
    def __init__(self,lat,lon,parent=None):super().__init__(parent);self.lat=lat;self.lon=lon
    def run(self):
        try:
            r=requests.get(OPEN_METEO_FORECAST_URL,params={"latitude":self.lat,"longitude":self.lon,"current_weather":True,"daily":"temperature_2m_max,temperature_2m_min,precipitation_sum,sunrise,sunset","hourly":"temperature_2m,relativehumidity_2m,precipitation,surface_pressure,windspeed_10m,winddirection_10m","timezone":"auto"},timeout=12,headers={"User-Agent":"SLDAS-Ultimate/2.0"});r.raise_for_status();self.finished_ok.emit(r.json())
        except Exception as e:self.finished_err.emit(str(e))

def format_data(value):
    if value is None:return "No data returned."
    return json.dumps(value,ensure_ascii=False,indent=2,default=str)

SIMPLE_MODE_INSTRUCTION="Explain like you're talking to a curious teenager in Sri Lanka. Use short sentences, everyday words and simple examples."
ADVANCED_MODE_INSTRUCTION="Provide a precise, technically detailed meteorological analysis."
def build_ai_prompt(mode,simple,national,city_name,city_summary,question=None,language="English"):
    tone=SIMPLE_MODE_INSTRUCTION if simple else ADVANCED_MODE_INSTRUCTION; lang="Write the answer in Sinhala." if language=="Sinhala" else "Write the answer in English."
    p=f"{tone}\n{lang}\nNational weather: {national}\n{city_name} forecast: {city_summary}\n"
    if mode=="summary":p+= "Summarize today's weather and the next two days in a Markdown bullet list under 120 words."
    elif mode=="action_plan":p+= "Give a practical Markdown checklist of what someone should do today, justified by the data, under 100 words."
    else:p+=f"The user asked: {question}\nAnswer using this context."
    return p
class AIWorker(QThread):
    finished_ok=pyqtSignal(str);finished_err=pyqtSignal(str)
    def __init__(self,prompt,endpoint,key,parent=None):super().__init__(parent);self.prompt=prompt;self.endpoint=endpoint;self.key=key
    def run(self):
        try:
            if not self.key:raise ValueError("Add your Gemini API key in Settings first.")
            r=requests.post(self.endpoint,headers={"X-goog-api-key":self.key,"Content-Type":"application/json"},json={"contents":[{"parts":[{"text":self.prompt}]}]},timeout=25);r.raise_for_status();b=r.json();texts=[]
            for c in b.get("candidates",[]):
                content=c.get("content",{})
                for part in content.get("parts",[]) if isinstance(content,dict) else []:
                    if part.get("text"):texts.append(part["text"])
            if texts:self.finished_ok.emit("\n".join(texts).strip())
            else:raise ValueError("Gemini returned an unexpected response format.")
        except Exception as e:self.finished_err.emit(str(e))

class SLDASApp(QMainWindow):
    NAV_ITEMS=[("Dashboard","⌂"),("Public Forecast","☁"),("Climate Outlook","📈"),("Marine & Fleet","⛵"),("AI Analysis","✨"),("Live Radar","🗺"),("Emergency Hub","⚠"),("Advisories & Links","⚠"),("Weather Graphics","🗺"),("Settings","⚙")]
    def __init__(self):
        super().__init__();self.setWindowTitle("SLDAS Ultimate — Sri Lankan Atmospheric Alert System");self.resize(1360,860);self.setMinimumSize(1080,700)
        self.settings=QSettings("SLDAS","SLDASUltimate");self.font_scale_name=self.settings.value("font_scale_name","Large (Recommended)",type=str);self.refresh_interval_name=self.settings.value("refresh_interval_name","Every 10 minutes",type=str);self.refresh_interval_ms=REFRESH_INTERVAL_OPTIONS.get(self.refresh_interval_name,600000);self.gemini_api_endpoint=self.settings.value("gemini_api_endpoint",DEFAULT_AI_GEMINI_API_ENDPOINT,type=str);self.gemini_api_key=self.settings.value("gemini_api_key","",type=str);self.simple_mode=self.settings.value("simple_mode",True,type=bool);self.ai_language_name=self.settings.value("ai_language_name","English",type=str);self.setStyleSheet(build_qss(FONT_SCALE_OPTIONS.get(self.font_scale_name,1.2)))
        self.data={};self.last_updated=None;self.last_error=None;self.last_advisories_hash="";self.seconds_to_refresh=self.refresh_interval_ms//1000;self.worker=None;self.ai_worker=None;self.weather_worker=None;self.nav_buttons={};self.page_widgets={}
        self._build_ui();self._build_tray();self.countdown_timer=QTimer(self);self.countdown_timer.timeout.connect(self._tick_countdown);self.countdown_timer.start(1000);self.refresh_timer=QTimer(self);self.refresh_timer.timeout.connect(self.refresh_now);self.refresh_timer.start(self.refresh_interval_ms);self.refresh_now()

    def apply_font_scale(self,n):self.settings.setValue("font_scale_name",n);self.setStyleSheet(build_qss(FONT_SCALE_OPTIONS[n]))
    def apply_refresh_interval(self,n):self.refresh_interval_name=n;self.refresh_interval_ms=REFRESH_INTERVAL_OPTIONS[n];self.settings.setValue("refresh_interval_name",n);self.refresh_timer.setInterval(self.refresh_interval_ms);self.seconds_to_refresh=self.refresh_interval_ms//1000
    def apply_gemini_settings(self):
        e=self.gemini_endpoint_input.text().strip();k=self.gemini_key_input.text().strip()
        if e:self.gemini_api_endpoint=e;self.settings.setValue("gemini_api_endpoint",e)
        if k:self.gemini_api_key=k;self.settings.setValue("gemini_api_key",k)
    def apply_simple_mode(self,v):self.simple_mode=bool(v);self.settings.setValue("simple_mode",self.simple_mode)
    def apply_ai_language(self,n):self.ai_language_name=n;self.settings.setValue("ai_language_name",n)

    def _build_ui(self):
        central=QWidget();self.setCentralWidget(central);root=QHBoxLayout(central);root.setContentsMargins(0,0,0,0);root.setSpacing(0);root.addWidget(self._build_sidebar())
        main=QWidget();ml=QVBoxLayout(main);ml.setContentsMargins(0,0,0,0);ml.setSpacing(0);ml.addWidget(self._build_topbar());self.stack=QStackedWidget();ml.addWidget(self.stack,1);root.addWidget(main,1);self._build_pages();self.show_page("Dashboard")
    def _build_sidebar(self):
        s=QWidget();s.setObjectName("Sidebar");s.setFixedWidth(230);l=QVBoxLayout(s);l.setContentsMargins(0,24,0,18);logo=QWidget();ll=QVBoxLayout(logo);ll.setContentsMargins(20,0,20,20);t=QLabel("⛈  SLDAS");t.setObjectName("LogoTitle");ll.addWidget(t);sb=QLabel("Sri Lankan Atmospheric\nAlert System");sb.setObjectName("LogoSub");ll.addWidget(sb);l.addWidget(logo)
        for name,icon in self.NAV_ITEMS:
            b=QPushButton(f"   {icon}    {name}");b.setObjectName("NavBtn");b.setCheckable(True);b.clicked.connect(lambda _,n=name:self.show_page(n));l.addWidget(b);self.nav_buttons[name]=b
        l.addStretch();status=QWidget();sl=QHBoxLayout(status);sl.setContentsMargins(20,10,20,6);self.status_dot=QLabel("●");self.status_dot.setStyleSheet(f"color:{COL_TEXT_FAINT};font-size:11px");sl.addWidget(self.status_dot);self.status_text=QLabel("Initializing...");self.status_text.setStyleSheet(f"color:{COL_TEXT_FAINT};font-size:9px");sl.addWidget(self.status_text,1);l.addWidget(status);return s
    def _build_topbar(self):
        t=QWidget();t.setObjectName("TopBar");t.setFixedHeight(60);l=QHBoxLayout(t);l.setContentsMargins(24,0,20,0);self.page_title_lbl=QLabel("Dashboard");self.page_title_lbl.setObjectName("PageTitle");l.addWidget(self.page_title_lbl);l.addStretch();self.last_updated_lbl=QLabel("Never updated");l.addWidget(self.last_updated_lbl);l.addSpacing(16);self.countdown_lbl=QLabel("");l.addWidget(self.countdown_lbl);l.addSpacing(16);rb=QPushButton("↻  Refresh Now");rb.setObjectName("RefreshBtn");rb.clicked.connect(self.refresh_now);l.addWidget(rb);return t
    def _build_tray(self):
        self.tray=QSystemTrayIcon(self);pix=QPixmap(32,32);pix.fill(Qt.transparent);p=QPainter(pix);p.setBrush(QColor(COL_ACCENT));p.setPen(Qt.NoPen);p.drawEllipse(2,2,28,28);p.end();self.tray.setIcon(QIcon(pix));menu=QMenu();show=QAction("Show SLDAS",self);show.triggered.connect(self.showNormal);refresh=QAction("Refresh Now",self);refresh.triggered.connect(self.refresh_now);quit_=QAction("Quit",self);quit_.triggered.connect(QApplication.quit);menu.addAction(show);menu.addAction(refresh);menu.addSeparator();menu.addAction(quit_);self.tray.setContextMenu(menu);self.tray.show()
    def show_page(self,n):self.stack.setCurrentWidget(self.page_widgets[n]);self.page_title_lbl.setText(n);[b.setChecked(name==n) for name,b in self.nav_buttons.items()]

    def _build_pages(self):
        for name,w in [("Dashboard",self._page_dashboard()),("Public Forecast",self._page_public_forecast()),("Climate Outlook",self._page_climate()),("Marine & Fleet",self._page_marine()),("AI Analysis",self._page_ai()),("Live Radar",self._page_radar()),("Emergency Hub",self._page_emergency()),("Advisories & Links",self._page_advisories()),("Weather Graphics",self._page_graphics()),("Settings",self._page_settings())]:self.page_widgets[name]=w;self.stack.addWidget(w)

    def _page_dashboard(self):
        i=QWidget();l=QVBoxLayout(i);l.setContentsMargins(24,20,24,24);l.setSpacing(14);l.addWidget(section_title("Live Overview","Official meteo.gov.lk APIs + CAP RSS"));self.dash_banner=Card();bl=QVBoxLayout(self.dash_banner);bl.setContentsMargins(20,16,20,16);self.dash_banner_lbl=QLabel("Fetching latest official data...");self.dash_banner_lbl.setWordWrap(True);bl.addWidget(self.dash_banner_lbl);l.addWidget(self.dash_banner)
        cards=QGridLayout();cards.setSpacing(14);self.dash_cards={}
        for idx,(key,title,icon) in enumerate([("warnings","Public Warnings","⚠"),("forecast","Official Forecast","☁"),("stations","Stations Now","📡"),("rss","CAP Alerts","🚨")]):
            c=Card();cl=QVBoxLayout(c);cl.setContentsMargins(14,18,14,18);ico=QLabel(icon);ico.setAlignment(Qt.AlignCenter);ico.setStyleSheet(f"color:{COL_ACCENT};font-size:26px");cl.addWidget(ico);name=QLabel(title);name.setAlignment(Qt.AlignCenter);name.setProperty("class","CardLabel");cl.addWidget(name);status=QLabel("–");status.setAlignment(Qt.AlignCenter);status.setProperty("class","CardStatus");cl.addWidget(status);cards.addWidget(c,0,idx);self.dash_cards[key]=status
        l.addLayout(cards)
        row=QHBoxLayout();self.dash_severe=Card(danger=True);al=QVBoxLayout(self.dash_severe);al.setContentsMargins(16,16,16,16);h=QLabel("Severe Alerts");h.setProperty("class","DangerHeading");al.addWidget(h);self.dash_severe_text=QLabel("Checking official warnings...");self.dash_severe_text.setWordWrap(True);al.addWidget(self.dash_severe_text);row.addWidget(self.dash_severe,1)
        self.dash_official=Card();ol=QVBoxLayout(self.dash_official);ol.setContentsMargins(16,16,16,16);oh=QLabel("Official Announcement");oh.setProperty("class","CardHeading");ol.addWidget(oh);self.dash_official_text=QLabel("Loading...");self.dash_official_text.setWordWrap(True);ol.addWidget(self.dash_official_text);row.addWidget(self.dash_official,2);l.addLayout(row)
        l.addWidget(section_title("Emergency reminder","Official alerts first, then practical action"));tip=Card();tl=QVBoxLayout(tip);b=QLabel("If a warning is active, use the Emergency Hub and follow guidance from the Disaster Management Center.");b.setWordWrap(True);tl.addWidget(b);l.addWidget(tip);l.addStretch();return scroll_wrap(i)

    def _page_public_forecast(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.addWidget(section_title("Public Weather Forecast","Official latest forecast product"));c=Card();cl=QVBoxLayout(c);cl.setContentsMargins(4,4,4,4);self.forecast_text=QTextEdit();self.forecast_text.setReadOnly(True);self.forecast_text.setPlainText("Loading...");cl.addWidget(self.forecast_text);l.addWidget(c,1);return w
    def _page_marine(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.addWidget(section_title("Marine & Fleet Weather","Official station and forecast data"));row=QHBoxLayout();c1=Card();a=QVBoxLayout(c1);a.addWidget(QLabel("Warnings"));self.sea_text=QTextEdit();self.sea_text.setReadOnly(True);a.addWidget(self.sea_text);c2=Card();b=QVBoxLayout(c2);b.addWidget(QLabel("NWP Stations"));self.fleet_text=QTextEdit();self.fleet_text.setReadOnly(True);b.addWidget(self.fleet_text);row.addWidget(c1,1);row.addWidget(c2,1);l.addLayout(row,1);return w

    def _page_climate(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(12);l.addWidget(section_title("Climate Outlook","City-by-city Open-Meteo forecast"));top=QHBoxLayout();top.addWidget(QLabel("Location:"));self.location_info=QLabel(PRIMARY_CLIMATE_LOCATION["name"]);top.addWidget(self.location_info);top.addStretch();l.addLayout(top);quick=QGridLayout();quick.setSpacing(12);self.climate_status=QLabel("Loading...");l.addWidget(self.climate_status)
        def stat(title):
            c=Card();v=QVBoxLayout(c);v.setContentsMargins(14,14,14,14);h=QLabel(title);h.setProperty("class","CardLabel");x=QLabel("--");x.setProperty("class","SectionTitle");v.addWidget(h);v.addWidget(x);quick.addWidget(c,0,len(getattr(self,'_stats',[])));setattr(self,'_stats',getattr(self,'_stats',[])+[title]);return x
        self.temp_value=stat("Temperature");self.humidity_value=stat("Humidity");self.wind_value=stat("Wind");self.rain_value=stat("Rain today");l.addLayout(quick);risk=Card();rl=QHBoxLayout(risk);rl.addWidget(QLabel("Overall risk:"));self.risk_badge=risk_badge();rl.addWidget(self.risk_badge);rl.addStretch();l.addWidget(risk)
        trend=QHBoxLayout();tc=Card();tl=QVBoxLayout(tc);tl.addWidget(QLabel("5-Day Temperature Trend"));self.temp_spark=Sparkline(color=COL_ACCENT);tl.addWidget(self.temp_spark);trend.addWidget(tc,1);rc=Card();rl=QVBoxLayout(rc);rl.addWidget(QLabel("5-Day Rain Trend"));self.rain_spark=Sparkline(color=COL_WARN);rl.addWidget(self.rain_spark);trend.addWidget(rc,1);l.addLayout(trend)
        city=Card();cl=QGridLayout(city);cl.setContentsMargins(18,16,18,16)
        for i,(name,lat,lon) in enumerate(SRI_LANKA_CITIES):
            b=QPushButton(name);b.setProperty("class","ActionBtn");b.clicked.connect(lambda _,n=name,a=lat,o=lon:self._load_climate(n,a,o));cl.addWidget(b,i//3,i%3)
        l.addWidget(city);l.addStretch();self._load_climate(PRIMARY_CLIMATE_LOCATION["name"],PRIMARY_CLIMATE_LOCATION["latitude"],PRIMARY_CLIMATE_LOCATION["longitude"]);return scroll_wrap(w)
    def _load_climate(self,name,lat,lon):
        self.location_info.setText(name);self.climate_status.setText("Fetching forecast…");w=WeatherFetchWorker(lat,lon);w.finished_ok.connect(self._on_climate);w.finished_err.connect(lambda e:self.climate_status.setText(f"Forecast failed: {e}"));_track_worker(w);w.start()
    def _on_climate(self,d):
        cur=d.get("current_weather",{});daily=d.get("daily",{});hour=d.get("hourly",{});temp=cur.get("temperature");wind=cur.get("windspeed");hum=(hour.get("relativehumidity_2m") or [None])[0];rain=sum((hour.get("precipitation") or [])[:24]);self.temp_value.setText(f"{temp:.1f}°C" if temp is not None else "--");self.humidity_value.setText(f"{hum:.0f}%" if hum is not None else "--");self.wind_value.setText(f"{wind:.1f} km/h" if wind is not None else "--");self.rain_value.setText(f"{rain:.1f} mm");temps=daily.get("temperature_2m_max",[]);rains=daily.get("precipitation_sum",[]);self.temp_spark.setValues(temps[:5]);self.rain_spark.setValues(rains[:5]);new=risk_badge(rain,wind);self.risk_badge.setParent(None);self.risk_badge=new;self.risk_badge.setParent(self.stack.currentWidget());self.climate_status.setText("Forecast loaded.")

    def _page_ai(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(12);l.addWidget(section_title("AI Weather Analysis","Gemini with live official/Open-Meteo context"));c=Card();cl=QVBoxLayout(c);cl.setContentsMargins(18,16,18,16);self.ai_status=QLabel("Choose a city and run an analysis.");cl.addWidget(self.ai_status);self.ai_city=QComboBox();self.ai_city.addItem("Sri Lanka regional",None)
        for n,lat,lon in SRI_LANKA_CITIES:self.ai_city.addItem(n,(n,lat,lon))
        cl.addWidget(self.ai_city);self.ai_simple=QCheckBox("Simple mode");self.ai_simple.setChecked(self.simple_mode);self.ai_simple.stateChanged.connect(self.apply_simple_mode);cl.addWidget(self.ai_simple);row=QHBoxLayout();sum_b=QPushButton("Summarize");sum_b.setProperty("class","ActionBtn");sum_b.clicked.connect(lambda:self._run_ai("summary"));plan_b=QPushButton("Action Plan");plan_b.setProperty("class","ActionBtn");plan_b.clicked.connect(lambda:self._run_ai("action_plan"));row.addWidget(sum_b);row.addWidget(plan_b);row.addStretch();cl.addLayout(row);l.addWidget(c);out=Card();ol=QVBoxLayout(out);ol.addWidget(QLabel("Result"));self.ai_result=MarkdownView("Nothing here yet.");ol.addWidget(self.ai_result);l.addWidget(out);chat=Card();ql=QVBoxLayout(chat);ql.addWidget(QLabel("Ask a follow-up"));self.ai_chat=MarkdownView("Ask a weather question.");ql.addWidget(self.ai_chat);qr=QHBoxLayout();self.ai_input=QLineEdit();self.ai_input.returnPressed.connect(self._ai_chat);qbtn=QPushButton("Ask");qbtn.setProperty("class","ActionBtn");qbtn.clicked.connect(self._ai_chat);qr.addWidget(self.ai_input,1);qr.addWidget(qbtn);ql.addLayout(qr);l.addWidget(chat);l.addStretch();return scroll_wrap(w)
    def _current_ai_city(self):
        v=self.ai_city.currentData();return v if v else (PRIMARY_CLIMATE_LOCATION["name"],PRIMARY_CLIMATE_LOCATION["latitude"],PRIMARY_CLIMATE_LOCATION["longitude"])
    def _run_ai(self,mode):
        name,lat,lon=self._current_ai_city();self.ai_status.setText("Fetching forecast and asking Gemini…")
        try:
            r=requests.get(OPEN_METEO_FORECAST_URL,params={"latitude":lat,"longitude":lon,"current_weather":True,"daily":"temperature_2m_max,temperature_2m_min,precipitation_sum","timezone":"auto"},timeout=12);r.raise_for_status();d=r.json()
            cur=d.get("current_weather",{});summary=f"Temperature {cur.get('temperature')}C, wind {cur.get('windspeed')} km/h"
        except Exception as e:self.ai_status.setText(f"Forecast failed: {e}");return
        prompt=build_ai_prompt(mode,self.simple_mode,format_data(self.data.get("forecast","unavailable")),name,summary,language=AI_LANGUAGE_OPTIONS.get(self.ai_language_name,"English"));w=AIWorker(prompt,self.gemini_api_endpoint,self.gemini_api_key);w.finished_ok.connect(lambda t:(self.ai_result.set_markdown(t),self.ai_status.setText("Done.")));w.finished_err.connect(lambda e:(self.ai_result.set_markdown(f"**Error:** {e}"),self.ai_status.setText("Check Settings.")));_track_worker(w);w.start()
    def _ai_chat(self):
        q=self.ai_input.text().strip()
        if not q:return
        self.ai_input.clear();name,lat,lon=self._current_ai_city();self.ai_chat.set_markdown(f"**You asked:** {q}\n\n*Thinking…*");prompt=build_ai_prompt("chat",self.simple_mode,format_data(self.data.get("forecast","unavailable")),name,"Live weather context unavailable",q,AI_LANGUAGE_OPTIONS.get(self.ai_language_name,"English"));w=AIWorker(prompt,self.gemini_api_endpoint,self.gemini_api_key);w.finished_ok.connect(lambda t:self.ai_chat.set_markdown(f"**You asked:** {q}\n\n{t}"));w.finished_err.connect(lambda e:self.ai_chat.set_markdown(f"**You asked:** {q}\n\n*Error: {e}*"));_track_worker(w);w.start()

    def _page_radar(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(0,0,0,0)
        if not HAS_WEBENGINE:return placeholder_page("Interactive Radar Unavailable","Install PyQtWebEngine: pip install PyQtWebEngine")
        v=QWebEngineView();v.setUrl(QUrl("https://embed.windy.com/embed.html?type=map&location=coordinates&metricRain=mm&metricTemp=%C2%B0C&metricWind=km/h&zoom=7&overlay=rain&level=surface&lat=7.873&lon=80.772"));l.addWidget(v);return w
    def _page_emergency(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(14);l.addWidget(section_title("Emergency Hub","Hotlines and immediate safety actions"));c=Card(danger=True);cl=QVBoxLayout(c);cl.setContentsMargins(20,16,20,16);h=QLabel("Current alert status");h.setProperty("class","DangerHeading");cl.addWidget(h);self.emergency_status=QLabel("Checking official warnings…");self.emergency_status.setWordWrap(True);cl.addWidget(self.emergency_status);l.addWidget(c)
        h=Card();hl=QVBoxLayout(h);hl.addWidget(QLabel("National Emergency Hotlines"));g=QGridLayout()
        for i,(name,num) in enumerate(EMERGENCY_HOTLINES):g.addWidget(QLabel(name),i//2,(i%2)*2);g.addWidget(QLabel(num),i//2,(i%2)*2+1)
        hl.addLayout(g);l.addWidget(h);s=Card();sl=QVBoxLayout(s);sl.addWidget(QLabel("What To Do — By Situation"));[sl.addWidget(QLabel(f"• {n}: {b}")) for n,b in SAFETY_SOPS];l.addWidget(s);l.addStretch();return scroll_wrap(w)

    def _page_advisories(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(14);l.addWidget(section_title("Official Advisories & Links","CAP feed, public warnings and links"));self.advisory_layout=QVBoxLayout();c=Card();c.setLayout(self.advisory_layout);l.addWidget(c);l.addWidget(section_title("Useful Resources","Official weather portals"));self.links_layout=QVBoxLayout();lc=Card();lc.setLayout(self.links_layout);l.addWidget(lc);l.addStretch();return scroll_wrap(w)
    def _page_graphics(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(14);l.addWidget(section_title("Weather Graphics","Official forecast products and public links"));self.graphics_layout=QVBoxLayout();c=Card();c.setLayout(self.graphics_layout);l.addWidget(c);l.addStretch();return scroll_wrap(w)
    def _page_settings(self):
        w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(24,20,24,24);l.setSpacing(14);l.addWidget(section_title("Settings & Preferences","Auto-refresh and AI configuration"));c=Card();cl=QVBoxLayout(c);cl.setContentsMargins(20,18,20,18);f=QFormLayout();font=QComboBox();font.addItems(list(FONT_SCALE_OPTIONS));font.setCurrentText(self.font_scale_name);font.currentTextChanged.connect(self.apply_font_scale);interval=QComboBox();interval.addItems(list(REFRESH_INTERVAL_OPTIONS));interval.setCurrentText(self.refresh_interval_name);interval.currentTextChanged.connect(self.apply_refresh_interval);f.addRow("App font size",font);f.addRow("Refresh interval",interval);cl.addLayout(f);l.addWidget(c)
        ai=Card();al=QVBoxLayout(ai);al.setContentsMargins(20,18,20,18);simple=QCheckBox("Simple AI language");simple.setChecked(self.simple_mode);simple.stateChanged.connect(self.apply_simple_mode);al.addWidget(simple);af=QFormLayout();lang=QComboBox();lang.addItems(list(AI_LANGUAGE_OPTIONS));lang.setCurrentText(self.ai_language_name);lang.currentTextChanged.connect(self.apply_ai_language);self.gemini_endpoint_input=QLineEdit(self.gemini_api_endpoint);self.gemini_key_input=QLineEdit(self.gemini_api_key);self.gemini_key_input.setEchoMode(QLineEdit.Password);af.addRow("Language",lang);af.addRow("Gemini endpoint",self.gemini_endpoint_input);af.addRow("Gemini API key",self.gemini_key_input);al.addLayout(af);save=QPushButton("Save AI Settings");save.setProperty("class","ActionBtn");save.clicked.connect(self.apply_gemini_settings);al.addWidget(save);l.addWidget(ai);l.addStretch();return scroll_wrap(w)

    def refresh_now(self):
        if self.worker and self.worker.isRunning():return
        self.status_text.setText("Refreshing...");self.status_dot.setStyleSheet(f"color:{COL_WARN};font-size:11px");self.seconds_to_refresh=self.refresh_interval_ms//1000;self.worker=FetchWorker();self.worker.finished_ok.connect(self._fetch_ok);self.worker.finished_err.connect(self._fetch_err);_track_worker(self.worker);self.worker.start()
    def _fetch_ok(self,d):self.data=d;self.last_updated=datetime.now();self.last_error=None;self.status_text.setText("Live – connected");self.status_dot.setStyleSheet(f"color:{COL_ACCENT};font-size:11px");self._after_fetch()
    def _fetch_err(self,err,cached):
        self.last_error=err
        if cached:self.data=cached;self.status_text.setText("Using cached data");self.status_dot.setStyleSheet(f"color:{COL_WARN};font-size:11px")
        else:self.status_text.setText("Offline – no data");self.status_dot.setStyleSheet(f"color:{COL_DANGER};font-size:11px")
        self._after_fetch()
    def _after_fetch(self):
        if self.last_updated:self.last_updated_lbl.setText("Last updated: "+self.last_updated.strftime("%Y-%m-%d %H:%M:%S"))
        if not self.data:return
        d=self.data;announcement=d.get("announcement",{});self.dash_official_text.setText(format_data(announcement)[:800]);forecast=d.get("forecast","No official forecast returned.");self.forecast_text.setPlainText(format_data(forecast));
        self.dash_cards["warnings"].setText("Active" if d.get("warnings") else "No public warnings");self.dash_cards["forecast"].setText("Updated" if d.get("forecast") else "No data");self.dash_cards["stations"].setText("Updated" if d.get("stations_now") else "No data");rss=d.get("rss",[]);self.dash_cards["rss"].setText(f"{len(rss)} CAP item(s)" if rss else "No CAP items")
        active_titles=[x.get("title","CAP warning") for x in rss if x.get("title")]
        if active_titles:self.dash_severe_text.setText("Active CAP/RSS alerts:\n"+"\n".join(active_titles[:6]));self.emergency_status.setText("⚠ Active official alerts: "+", ".join(active_titles[:6]))
        else:self.dash_severe_text.setText("No active CAP RSS warnings detected.");self.emergency_status.setText("✅ No active CAP RSS warnings detected.")
        self._populate_advisory_layout(d);self._populate_graphics_layout(d)
    def _tick_countdown(self):
        self.seconds_to_refresh=max(0,self.seconds_to_refresh-1);m,s=divmod(self.seconds_to_refresh,60);self.countdown_lbl.setText(f"Next refresh in {m:02d}:{s:02d}")
    def _clear_layout(self,l):
        while l.count():
            it=l.takeAt(0);w=it.widget()
            if w:w.deleteLater()
    def _populate_advisory_layout(self,d):
        self._clear_layout(self.advisory_layout);w=d.get("warnings");rss=d.get("rss",[])
        if w:self.advisory_layout.addWidget(QLabel("PUBLIC WARNINGS API\n"+format_data(w)[:5000]))
        if rss:
            for item in rss:self.advisory_layout.addWidget(QLabel(f"{item.get('title','Warning')}\n{item.get('description','')}"));link=item.get("link")
            if link:self.advisory_layout.addWidget(clickable_link("Open official alert",link))
        if not w and not rss:self.advisory_layout.addWidget(QLabel("No public warnings or CAP items are currently available."))
        self._clear_layout(self.links_layout);for title,url in [("Weather portal",BASE_SITE),("PRISM drought/climate","https://prism.water.gov.lk/"),("Anawaki app","https://play.google.com/store/search?q=Anawaki")]:self.links_layout.addWidget(clickable_link(title,url))
    def _populate_graphics_layout(self,d):
        self._clear_layout(self.graphics_layout);forecast=d.get("forecast");if forecast:self.graphics_layout.addWidget(QLabel(format_data(forecast)[:5000]))
        else:self.graphics_layout.addWidget(QLabel("No official forecast product available."))
    def closeEvent(self,e):e.ignore();self.hide();self.tray.showMessage("SLDAS","Running in the background.",QSystemTrayIcon.Information,3000)

def main():
    app=QApplication(sys.argv);app.setQuitOnLastWindowClosed(False);app.setApplicationName("SLDAS Ultimate");window=SLDASApp();window.show();sys.exit(app.exec_())
if __name__=="__main__":main()
