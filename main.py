import arabic_reshaper
import hashlib
import json
import math
import os
import re
import requests
import sys
import threading
import time
import urllib.parse
import urllib3
from bidi.algorithm import get_display
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from PIL import Image, ImageOps
from requests.adapters import HTTPAdapter

# ======================= 1. ENVIRONNEMENT, POLICES & PONTS ANDROID =====================================

DEBUG = False
os.environ['KIVY_LOG_LEVEL'] = 'info' if DEBUG else 'error'
os.environ['KIVY_NO_CONSOLELOG'] = '0' if DEBUG else '1'

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from kivy.animation import Animation
from kivy.clock import Clock, mainthread
from kivy.config import Config
from kivy.core.clipboard import Clipboard
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.graphics.context_instructions import PopMatrix, PushMatrix, Rotate
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import (
    BooleanProperty,
    ColorProperty,
    ListProperty,
    ObjectProperty,
    StringProperty,
)
from kivy.storage.jsonstore import JsonStore
from kivy.uix.camera import Camera
from kivy.uix.recycleview import RecycleView
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.stencilview import StencilView
from kivy.utils import platform
from kivymd import fonts_path
from kivymd.app import MDApp
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDIconButton
from kivymd.uix.card import MDCard, MDSeparator
from kivymd.uix.dialog import MDDialog
from kivymd.uix.floatlayout import MDFloatLayout
from kivymd.uix.gridlayout import MDGridLayout
from kivymd.uix.label import MDIcon, MDLabel
from kivymd.uix.list import MDList
from kivymd.uix.pickers import MDDatePicker
from kivymd.uix.progressbar import MDProgressBar
from kivymd.uix.screen import MDScreen
from kivymd.uix.screenmanager import MDScreenManager
from kivymd.uix.scrollview import MDScrollView
from kivymd.uix.selectioncontrol import MDCheckbox
from kivymd.uix.textfield import MDTextField

Config.set('kivy', 'log_level', 'info' if DEBUG else 'error')
Config.set('kivy', 'log_enable', 1 if DEBUG else 0)
try:
    Config.write()
except Exception:
    pass

try:
    from pyzbar.pyzbar import ZBarSymbol, decode as zbar_decode
except Exception:
    ZBarSymbol = None
    zbar_decode = None

PythonActivity = None
ToneGenerator = None
autoclass = None

if platform == 'android':
    try:
        from jnius import autoclass as _jni_autoclass
        autoclass = _jni_autoclass
        PythonActivity = autoclass('org.kivy.android.PythonActivity')
        ToneGenerator = autoclass('android.media.ToneGenerator')
    except Exception:
        pass

APP_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_FILE = os.path.join(APP_DIR, 'font.ttf')
_custom_font_loaded = False
try:
    if os.path.exists(FONT_FILE) and os.path.isfile(FONT_FILE):
        for _fname in ('ArabicFont', 'Roboto', 'RobotoMedium', 'RobotoBold'):
            LabelBase.register(name=_fname, fn_regular=FONT_FILE, fn_bold=FONT_FILE)
        _custom_font_loaded = True
except Exception:
    _custom_font_loaded = False

if not _custom_font_loaded:
    _win_arial = os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts', 'arial.ttf')
    _win_arial_b = os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts', 'arialbd.ttf')
    if os.path.exists(_win_arial):
        for _fname in ('ArabicFont', 'Roboto', 'RobotoMedium', 'RobotoBold'):
            LabelBase.register(
                name=_fname,
                fn_regular=_win_arial,
                fn_bold=_win_arial_b if os.path.exists(_win_arial_b) else _win_arial,
            )
    else:
        _fb_reg = os.path.join(fonts_path, 'Roboto-Regular.ttf')
        _fb_bold = os.path.join(fonts_path, 'Roboto-Bold.ttf')
        try:
            LabelBase.register(name='ArabicFont', fn_regular=_fb_reg, fn_bold=_fb_bold)
        except Exception:
            LabelBase.register(name='ArabicFont', fn_regular=None, fn_bold=None)

_DEFAULT_RESHAPER = arabic_reshaper.ArabicReshaper(
    configuration={
        'delete_harakat': True,
        'support_ligatures': True,
        'use_unshaped_instead_of_isolated': True,
    }
)
_INPUT_RESHAPER = arabic_reshaper.ArabicReshaper(
    configuration={
        'delete_harakat': True,
        'support_ligatures': False,
        'use_unshaped_instead_of_isolated': True,
    }
)
_AR_ANTI_LIGATURE = '\u200c'
_AR_LAM_ALEF_RE = re.compile('([لﻝﻞﻟﻠ])([آأإاٱﭐﭑﺁﺂﺃﺄﺇﺈﺍﺎ])')
_AR_RAW_RE = re.compile('[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]')


def ar_visual(text, shaper=None) -> str:
    if text is None:
        return ''
    if not isinstance(text, str):
        text = str(text)
    if not text or not _AR_RAW_RE.search(text):
        return text
    try:
        visual = get_display((shaper or _DEFAULT_RESHAPER).reshape(text))
        return _AR_LAM_ALEF_RE.sub(lambda m: m.group(1) + _AR_ANTI_LIGATURE + m.group(2), visual)
    except Exception:
        return text


def _get_telegram_credentials() -> tuple:
    bot_token = 'GITHUB_SECRET_TELEGRAM_BOT_TOKEN'
    master_admin_id = 'GITHUB_SECRET_TELEGRAM_ADMIN_ID'
    if 'GITHUB_SECRET' in bot_token:
        bot_token = os.environ.get('TELEGRAM_BOT_TOKEN', bot_token)
    if 'GITHUB_SECRET' in str(master_admin_id):
        master_admin_id = os.environ.get('TELEGRAM_ADMIN_ID', master_admin_id)
    bot_token = str(bot_token or '').strip()
    master_admin_id = str(master_admin_id or '').strip()
    is_valid = bool(
        bot_token
        and master_admin_id
        and 'GITHUB_SECRET' not in bot_token
        and 'GITHUB_SECRET' not in master_admin_id
        and ':' in bot_token
    )
    return bot_token, master_admin_id, is_valid


# ========================= 2. PROTOCOLE SERVEUR PARCPRO & CONSTANTES ===================================

APP_NAME = 'ParcPro Mobile'
SERVER_APP_NAME = 'ParcPro'
APP_VERSION = '8.1.0.1'
DEVELOPER_NAME = 'R.SEIFEDDINE'
COPYRIGHT_YEAR = '2027'
API_PORT = 5000
CURRENCY_SYM = 'DA'
HIGH_AMOUNT_WARNING_LIMIT = Decimal('1000')
MAX_SINGLE_OP_AMOUNT = Decimal('50000')
ROLE_ADMIN_ALIASES = ('Administrateur', 'Gérant', 'Admin', 'Manager', 'Administrator')
LAZY_BATCH_SIZE = 30

OP_RECHARGE = 'RECHARGE'
OP_REFUND = 'REFUND'
OP_DEDUCT = 'DEDUCT'
OP_REMOVE = 'REMOVE'
OP_ADJUST = 'ADJUST'

OP_VISUALS = {
    OP_RECHARGE: {
        'label': 'Recharge',
        'icon': 'plus-circle-outline',
        'color': (0.04, 0.58, 0.22, 1),
        'bg': (0.93, 0.99, 0.94, 1),
    },
    OP_REFUND: {
        'label': 'Remboursement',
        'icon': 'cash-refund',
        'color': (0.82, 0.14, 0.14, 1),
        'bg': (1.0, 0.94, 0.94, 1),
    },
    OP_DEDUCT: {
        'label': 'Consommation',
        'icon': 'minus-circle-outline',
        'color': (0.82, 0.14, 0.14, 1),
        'bg': (1, 0.94, 0.94, 1),
    },
    OP_REMOVE: {
        'label': 'Retrait',
        'icon': 'cash-minus',
        'color': (0.85, 0.42, 0.0, 1),
        'bg': (1, 0.96, 0.90, 1),
    },
    OP_ADJUST: {
        'label': 'Ajustement',
        'icon': 'tune-vertical',
        'color': (0.09, 0.44, 0.84, 1),
        'bg': (0.93, 0.96, 1, 1),
    },
}


class ServerProtocol:

    @classmethod
    def is_seller_role(cls, role: str) -> bool:
        clean = str(role or '').strip()
        if clean in ROLE_ADMIN_ALIASES or clean.lower() in (
            'administrateur',
            'admin',
            'gérant',
            'gerant',
            'manager',
            'administrator',
        ):
            return False
        return True

    @classmethod
    def translate_server_error_fr(cls, raw_msg: str) -> str:
        msg = str(raw_msg or '').strip()
        if not msg:
            return "Une erreur s'est produite lors de l'opération."
        low = msg.lower()
        if 'pin' in low and ('invalide' in low or 'refusé' in low or 'manquant' in low):
            return 'Accès refusé : Code PIN invalide ou manquant.'
        return msg


# ======================= 3. MOTEUR FINANCIER (EXCLUSIVEMENT EN DA) =====================================

class FinancialEngine:
    TWO_PLACES = Decimal('0.01')

    @staticmethod
    def to_decimal(value, default: str = '0.00') -> Decimal:
        if value is None or value == '':
            return Decimal(default)
        if isinstance(value, Decimal):
            return value if value.is_finite() else Decimal(default)
        try:
            d = Decimal(str(value).strip().replace(' ', '').replace(',', '.'))
            return d if d.is_finite() else Decimal(default)
        except (InvalidOperation, ValueError, TypeError):
            return Decimal(default)

    @classmethod
    def format_amount(cls, value) -> str:
        d = cls.to_decimal(value)
        if d == d.to_integral_value():
            return f'{int(d):,}'.replace(',', ' ')
        q = d.quantize(cls.TWO_PLACES, rounding=ROUND_HALF_UP)
        return f'{q:,.2f}'.replace(',', ' ').replace('.', ',')

    @classmethod
    def format_da(cls, value) -> str:
        return f'{cls.format_amount(value)} {CURRENCY_SYM}'


# =================== 4. STOCKAGE LOCAL SÉCURISÉ (ATOMIC JSON + ANDROID VAULT) ==========================

_STORE_LOCKS = {}
_STORE_LOCKS_GUARD = threading.Lock()
_CRITICAL_SETTINGS_KEYS = (
    'license',
    'servers_config',
    'config',
    'credentials',
    'deduction_config',
    'screen_config',
    'scanner_config',
    'last_login',
)


def _get_store_lock(filepath: str) -> threading.RLock:
    abs_path = os.path.abspath(filepath)
    with _STORE_LOCKS_GUARD:
        lock = _STORE_LOCKS.get(abs_path)
        if lock is None:
            lock = threading.RLock()
            _STORE_LOCKS[abs_path] = lock
        return lock


def _atomic_write_json(filepath: str, data: dict, indent=None, sort_keys: bool = False):
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload_str = json.dumps(data, indent=indent, sort_keys=sort_keys, ensure_ascii=False)
    tmp_path = f'{filepath}.tmp.{os.getpid()}.{threading.get_ident()}'
    with open(tmp_path, 'w', encoding='utf-8') as fd:
        fd.write(payload_str)
        fd.flush()
        os.fsync(fd.fileno())
    os.replace(tmp_path, filepath)


def _read_json_dict(filepath: str):
    if not filepath or not os.path.exists(filepath):
        return None
    try:
        if os.path.getsize(filepath) <= 0:
            return None
        with open(filepath, 'r', encoding='utf-8') as fd:
            parsed = json.load(fd)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _get_android_vault_prefs():
    if platform != 'android':
        return None
    try:
        act = PythonActivity.mActivity if PythonActivity is not None else None
        if act is None:
            from jnius import autoclass as _jni_autoclass
            act = _jni_autoclass('org.kivy.android.PythonActivity').mActivity
        if act is None:
            return None
        return act.getSharedPreferences('parcpro_mobile_vault', 0)
    except Exception:
        return None


def _read_critical_vault(data_dir: str) -> dict:
    vault = {}
    prefs = _get_android_vault_prefs()
    if prefs is not None:
        try:
            raw_sp = prefs.getString('critical_settings_json', '')
            if raw_sp:
                parsed_sp = json.loads(str(raw_sp))
                if isinstance(parsed_sp, dict):
                    for k in _CRITICAL_SETTINGS_KEYS:
                        if k in parsed_sp:
                            vault[k] = parsed_sp[k]
        except Exception:
            pass

    vault_path = os.path.join(data_dir, 'app_settings_vault.json')
    for cand in (vault_path, f'{vault_path}.bak'):
        parsed_file = _read_json_dict(cand)
        if parsed_file is not None:
            for k in _CRITICAL_SETTINGS_KEYS:
                if k in parsed_file:
                    vault[k] = parsed_file[k]
            break
    return vault


def _write_critical_vault(data_dir: str, store_data: dict):
    snapshot = {k: store_data[k] for k in _CRITICAL_SETTINGS_KEYS if k in store_data}
    vault_path = os.path.join(data_dir, 'app_settings_vault.json')
    existing = _read_json_dict(vault_path)
    if existing != snapshot:
        try:
            _atomic_write_json(vault_path, snapshot)
            _atomic_write_json(f'{vault_path}.bak', snapshot)
        except Exception:
            pass

    prefs = _get_android_vault_prefs()
    if prefs is not None:
        try:
            serialized = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
            cur_sp = str(prefs.getString('critical_settings_json', '') or '')
            if cur_sp != serialized:
                editor = prefs.edit()
                editor.putString('critical_settings_json', serialized)
                editor.commit()
        except Exception:
            pass


class SafeJsonStore(JsonStore):

    def __init__(self, filename, indent=None, sort_keys=False, **kwargs):
        self._lock = _get_store_lock(filename)
        self._is_app_settings = os.path.basename(filename) == 'app_settings.json'
        self._data_dir = os.path.dirname(os.path.abspath(filename))
        super().__init__(filename, indent=indent, sort_keys=sort_keys, **kwargs)

    def store_load(self):
        with self._lock:
            bak_path = f'{self.filename}.bak'
            loaded_data = None
            recovered_from_backup = False

            primary_data = _read_json_dict(self.filename)
            if primary_data is not None:
                loaded_data = primary_data
            else:
                bak_data = _read_json_dict(bak_path)
                if bak_data is not None:
                    loaded_data = bak_data
                    recovered_from_backup = True
                else:
                    parent_dir = os.path.dirname(os.path.abspath(self.filename))
                    base_name = os.path.basename(self.filename)
                    if os.path.isdir(parent_dir):
                        tmp_candidates = [
                            os.path.join(parent_dir, f)
                            for f in os.listdir(parent_dir)
                            if f.startswith(f'{base_name}.tmp')
                        ]
                        tmp_candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                        for tmp_c in tmp_candidates:
                            tmp_data = _read_json_dict(tmp_c)
                            if tmp_data is not None:
                                loaded_data = tmp_data
                                recovered_from_backup = True
                                break

            if loaded_data is None:
                if os.path.exists(self.filename):
                    try:
                        if os.path.getsize(self.filename) > 0:
                            corrupt_copy = f'{self.filename}.corrupt'
                            if not os.path.exists(corrupt_copy):
                                os.replace(self.filename, corrupt_copy)
                    except Exception:
                        pass
                loaded_data = {}

            self._data = loaded_data
            self._is_changed = False

            if recovered_from_backup:
                try:
                    _atomic_write_json(self.filename, self._data, indent=self.indent, sort_keys=self.sort_keys)
                except Exception:
                    pass
            elif self._data and _read_json_dict(bak_path) is None:
                try:
                    _atomic_write_json(bak_path, self._data, indent=self.indent, sort_keys=self.sort_keys)
                except Exception:
                    pass

            if self._is_app_settings:
                vault_data = _read_critical_vault(self._data_dir)
                restored_any = False
                for k, v in vault_data.items():
                    if k not in self._data or not self._data[k]:
                        self._data[k] = v
                        restored_any = True
                if restored_any:
                    try:
                        _atomic_write_json(self.filename, self._data, indent=self.indent, sort_keys=self.sort_keys)
                        _atomic_write_json(bak_path, self._data, indent=self.indent, sort_keys=self.sort_keys)
                    except Exception:
                        pass
                if self._data:
                    _write_critical_vault(self._data_dir, self._data)

    def store_sync(self):
        with self._lock:
            if not self._is_changed:
                return
            data_snapshot = json.loads(json.dumps(self._data, ensure_ascii=False))
            _atomic_write_json(self.filename, data_snapshot, indent=self.indent, sort_keys=self.sort_keys)
            bak_path = f'{self.filename}.bak'
            if not (self._is_app_settings and not data_snapshot and _read_json_dict(bak_path) is not None):
                try:
                    _atomic_write_json(bak_path, data_snapshot, indent=self.indent, sort_keys=self.sort_keys)
                except Exception:
                    pass
            if self._is_app_settings:
                _write_critical_vault(self._data_dir, data_snapshot)
            self._is_changed = False

    def store_exists(self, key):
        with self._lock:
            return key in self._data

    def store_get(self, key):
        with self._lock:
            val = self._data[key]
            return dict(val) if isinstance(val, dict) else val

    def store_put(self, key, values):
        with self._lock:
            self._data[key] = values
            self._is_changed = True
            return True

    def store_delete(self, key):
        with self._lock:
            if key in self._data:
                del self._data[key]
                self._is_changed = True
                return True
            return False

    def store_keys(self):
        with self._lock:
            return list(self._data.keys())

    def exists(self, key):
        with self._lock:
            return super().exists(key)

    def get(self, key):
        with self._lock:
            return self.store_get(key)

    def put(self, key, **values):
        with self._lock:
            return super().put(key, **values)

    def delete(self, key):
        with self._lock:
            return super().delete(key)

    def keys(self):
        with self._lock:
            return self.store_keys()


def load_safe_store(data_dir: str, filename: str) -> JsonStore:
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, filename)
    try:
        return SafeJsonStore(path)
    except Exception:
        import tempfile
        fallback_dir = os.path.join(tempfile.gettempdir(), 'parcpro_fallback_stores')
        os.makedirs(fallback_dir, exist_ok=True)
        return SafeJsonStore(os.path.join(fallback_dir, filename))


# ================ 5. CLIENT HTTP PERSISTANT THREAD-SAFE (ZERO FREEZE) ====================================

class ApiClient:
    _thread_local = threading.local()

    @staticmethod
    def new_session() -> requests.Session:
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=8, pool_maxsize=8)
        s.mount('http://', adapter)
        s.mount('https://', adapter)
        return s

    @classmethod
    def get_thread_session(cls) -> requests.Session:
        sess = getattr(cls._thread_local, 'session', None)
        if sess is None:
            sess = cls.new_session()
            cls._thread_local.session = sess
        return sess

    @staticmethod
    def build_base_url(host: str) -> str:
        clean = str(host or '').strip().rstrip('/')
        if not clean:
            return ''
        if clean.startswith('http://') or clean.startswith('https://'):
            return clean
        if re.search('[a-zA-Z]', clean):
            return f'https://{clean}'
        if ':' in clean:
            return f'http://{clean}'
        return f'http://{clean}:{API_PORT}'

    @staticmethod
    def candidate_urls(local_ip: str, ext_ip: str, path: str) -> list:
        urls = []
        clean_ext = str(ext_ip or '').strip().rstrip('/').replace('https://', '').replace('http://', '')
        clean_loc = str(local_ip or '').strip().rstrip('/').replace('http://', '').replace('https://', '')
        p = path if path.startswith('/') else f'/{path}'

        def _append_unique(u: str):
            if u not in urls:
                urls.append(u)

        if clean_loc:
            if ':' in clean_loc:
                _append_unique(f'http://{clean_loc}{p}')
            else:
                _append_unique(f'http://{clean_loc}:{API_PORT}{p}')
                _append_unique(f'http://{clean_loc}{p}')
        if clean_ext:
            if re.search('[a-zA-Z]', clean_ext):
                _append_unique(f'https://{clean_ext}{p}')
                _append_unique(f'http://{clean_ext}{p}')
            elif ':' in clean_ext:
                _append_unique(f'http://{clean_ext}{p}')
            else:
                _append_unique(f'http://{clean_ext}:{API_PORT}{p}')
                _append_unique(f'http://{clean_ext}{p}')
        return urls

    @staticmethod
    def build_headers(pin: str = '', extra: dict = None) -> dict:
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'ParcProMobile/1.0',
            'Connection': 'keep-alive',
        }
        if not pin:
            app = MDApp.get_running_app()
            if app and getattr(app, 'store', None) and app.store.exists('config'):
                pin = str(app.store.get('config').get('server_pin', '') or '').strip()
        if pin:
            headers['X-Server-PIN'] = str(pin).strip()
        if extra:
            headers.update(extra)
        return headers


# ====================== 6. LANGAGE KV, SMARTTEXTFIELD & RECYCLEVIEWS ANTI-CHEVAUCHEMENT ================

KV_BUILDER = '''
<CardRecycleItem>:
    orientation: "horizontal"
    size_hint_y: None
    height: dp(86)
    padding: [dp(12), dp(8)]
    spacing: dp(10)
    ripple_behavior: True
    md_bg_color: root.bg_color
    line_color: (0.86, 0.89, 0.95, 1)
    line_width: 1
    radius: [14]
    elevation: 0
    on_release: root.on_tap()

    MDFloatLayout:
        size_hint: None, None
        size: dp(42), dp(42)
        pos_hint: {"center_y": .5}
        canvas.before:
            Color:
                rgba: root.icon_bg
            RoundedRectangle:
                pos: self.pos
                size: self.size
                radius: [dp(12)]

        MDIcon:
            icon: "credit-card-outline"
            theme_text_color: "Custom"
            text_color: root.icon_color
            size_hint: None, None
            size: dp(24), dp(24)
            halign: "center"
            valign: "middle"
            pos_hint: {"center_x": .5, "center_y": .5}
            font_size: "22sp"

    MDBoxLayout:
        orientation: "vertical"
        size_hint_x: 1
        size_hint_y: 1
        spacing: dp(2)

        MDLabel:
            text: root.text_code
            bold: True
            font_style: "Subtitle1"
            font_size: "14.5sp"
            font_name: "ArabicFont"
            theme_text_color: "Primary"
            halign: "left"
            valign: "middle"
            size_hint_y: None
            height: dp(22)
            text_size: self.size
            max_lines: 1
            shorten: True
            shorten_from: "right"

        MDLabel:
            text: root.text_holder
            font_style: "Caption"
            font_size: "12.5sp"
            font_name: "ArabicFont"
            theme_text_color: "Secondary"
            halign: "left"
            valign: "middle"
            size_hint_y: 1
            text_size: self.size
            max_lines: 2
            shorten: False

    MDCard:
        size_hint: None, None
        width: max(dp(90), lbl_card_bal.texture_size[0] + dp(18))
        height: dp(34)
        radius: [10]
        elevation: 0
        md_bg_color: root.icon_bg
        pos_hint: {"center_y": .5}
        padding: [dp(9), 0]

        MDLabel:
            id: lbl_card_bal
            text: root.text_balance
            bold: True
            font_size: "12.5sp"
            font_name: "ArabicFont"
            theme_text_color: "Custom"
            text_color: root.icon_color
            halign: "center"
            valign: "middle"
            max_lines: 1
            shorten: False

<CardRecycleView>:
    viewclass: 'CardRecycleItem'
    RecycleBoxLayout:
        default_size: None, dp(86)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(7)
        padding: [dp(2), dp(4)]

<TxRecycleItem>:
    orientation: "vertical"
    size_hint_y: None
    height: dp(118)
    padding: [dp(12), dp(9)]
    spacing: dp(4)
    radius: [14]
    elevation: 0
    line_color: (0.86, 0.89, 0.94, 1)
    line_width: 1
    md_bg_color: root.bg_color

    MDBoxLayout:
        orientation: "horizontal"
        size_hint_y: None
        height: dp(30)
        spacing: dp(8)

        MDFloatLayout:
            size_hint: None, None
            size: dp(30), dp(30)
            pos_hint: {"center_y": .5}
            canvas.before:
                Color:
                    rgba: (1, 1, 1, 0.95)
                RoundedRectangle:
                    pos: self.pos
                    size: self.size
                    radius: [dp(15)]

            MDIcon:
                icon: root.icon_name
                theme_text_color: "Custom"
                text_color: root.icon_color
                size_hint: None, None
                size: dp(19), dp(19)
                halign: "center"
                valign: "middle"
                pos_hint: {"center_x": .5, "center_y": .5}
                font_size: "18sp"

        MDLabel:
            text: root.text_type
            bold: True
            font_style: "Subtitle2"
            font_size: "13.5sp"
            font_name: "ArabicFont"
            theme_text_color: "Primary"
            halign: "left"
            valign: "middle"
            text_size: self.size
            max_lines: 1
            shorten: False
            size_hint_x: 1

        MDLabel:
            text: root.text_amount
            bold: True
            font_size: "14sp"
            font_name: "ArabicFont"
            theme_text_color: "Custom"
            text_color: root.icon_color
            halign: "right"
            valign: "middle"
            max_lines: 1
            shorten: False
            adaptive_width: True

    MDLabel:
        text: root.text_card
        font_style: "Subtitle2"
        font_size: "13.5sp"
        font_name: "ArabicFont"
        bold: True
        theme_text_color: "Primary"
        halign: "left"
        valign: "middle"
        size_hint_y: 1
        text_size: self.size
        max_lines: 2
        shorten: False

    MDBoxLayout:
        orientation: "horizontal"
        size_hint_y: None
        height: dp(32)
        spacing: dp(8)

        MDLabel:
            text: root.text_meta
            font_style: "Caption"
            font_size: "11.5sp"
            font_name: "ArabicFont"
            theme_text_color: "Secondary"
            halign: "left"
            valign: "middle"
            text_size: self.size
            max_lines: 2
            shorten: False
            size_hint_x: 1

        MDLabel:
            text: root.text_balance
            font_style: "Caption"
            font_size: "12sp"
            font_name: "ArabicFont"
            bold: True
            theme_text_color: "Custom"
            text_color: (0.10, 0.34, 0.68, 1)
            halign: "right"
            valign: "middle"
            max_lines: 1
            shorten: False
            adaptive_width: True

<TxRecycleView>:
    viewclass: 'TxRecycleItem'
    RecycleBoxLayout:
        default_size: None, dp(118)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(7)
        padding: [dp(2), dp(4)]
'''


class NoMenuTextField(MDTextField):
    def _show_cut_copy_paste(self, pos, selection, mode=None):
        pass

    def on_double_tap(self):
        pass


class SmartTextField(MDTextField):
    _HARAKAT_RE = re.compile('[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]')

    def __init__(self, **kwargs):
        kwargs.setdefault('font_name', 'ArabicFont')
        kwargs.setdefault('font_name_hint_text', 'ArabicFont')
        kwargs.setdefault('keyboard_suggestions', False)
        self._raw_text = str(kwargs.get('text', '') or '')
        self._logical_cursor = len(self._raw_text)
        self._expected_visual_col = None
        self._updating_display = False
        self._cursor_ev = None
        self.base_direction = 'ltr'
        self.halign = 'left'
        super().__init__(**kwargs)
        self.font_name = 'ArabicFont'
        self.font_name_hint_text = 'ArabicFont'
        self.keyboard_suggestions = False
        if self._raw_text and not self.password:
            self._update_display()
        elif self.password:
            self._expected_visual_col = len(self._raw_text)
        Clock.schedule_once(self._sync_hint_position, 0)

    def _apply_input_filter(self, substring: str, from_undo: bool = False, base_text: str = None, insert_pos: int = None) -> str:
        flt = getattr(self, 'input_filter', None)
        if not flt or not substring:
            return substring
        if callable(flt):
            return flt(substring, from_undo)
        cur_text = self._raw_text if base_text is None else base_text
        pos = len(cur_text) if insert_pos is None else insert_pos
        if flt == 'int':
            out = []
            has_minus = '-' in cur_text
            for idx, ch in enumerate(substring):
                if ch in '0123456789':
                    out.append(ch)
                elif ch == '-' and pos == 0 and not has_minus and idx == 0 and not out:
                    out.append(ch)
                    has_minus = True
            return ''.join(out)
        if flt == 'float':
            out = []
            has_dot = '.' in cur_text
            has_minus = '-' in cur_text
            for idx, ch in enumerate(substring):
                if ch in '0123456789':
                    out.append(ch)
                elif ch == '.' and not has_dot:
                    out.append(ch)
                    has_dot = True
                elif ch == '-' and pos == 0 and not has_minus and idx == 0 and not out:
                    out.append(ch)
                    has_minus = True
            return ''.join(out)
        return substring

    @classmethod
    def _clean_raw_map(cls, raw: str) -> tuple:
        if not cls._HARAKAT_RE.search(raw):
            return raw, None
        clean_chars = []
        clean_to_raw = []
        for idx, ch in enumerate(raw):
            if _INPUT_RESHAPER.reshape(ch):
                clean_chars.append(ch)
                clean_to_raw.append(idx)
        clean_to_raw.append(len(raw))
        return ''.join(clean_chars), clean_to_raw

    @staticmethod
    def _build_bidi_segments(clean_raw: str) -> tuple:
        n = len(clean_raw)
        if n == 0:
            return False, []
        base_rtl = False
        for ch in clean_raw:
            if ('\u0590' <= ch <= '\u08ff') or ('\ufb50' <= ch <= '\ufeff'):
                base_rtl = True
                break
            if ('A' <= ch <= 'Z') or ('a' <= ch <= 'z'):
                base_rtl = False
                break
        classes = []
        for ch in clean_raw:
            if ('A' <= ch <= 'Z') or ('a' <= ch <= 'z'):
                classes.append('L')
            elif '0' <= ch <= '9':
                classes.append('EN')
            elif ('\u0590' <= ch <= '\u08ff') or ('\ufb50' <= ch <= '\ufeff'):
                classes.append('R')
            else:
                classes.append('N')
        for i in range(n):
            if classes[i] == 'N':
                prev_c = classes[i - 1] if i > 0 else None
                next_c = classes[i + 1] if i + 1 < n else None
                if prev_c == 'L' and next_c == 'L':
                    classes[i] = 'L'
                elif clean_raw[i] in '.,/-:' and prev_c == 'EN' and next_c == 'EN':
                    classes[i] = 'EN'
        segments = []
        i = 0
        while i < n:
            if classes[i] in ('L', 'EN'):
                j = i + 1
                while j < n and classes[j] == classes[i]:
                    j += 1
                segments.append(('LTR', i, j))
                i = j
            else:
                j = i + 1
                while j < n and classes[j] in ('R', 'N'):
                    j += 1
                segments.append(('RTL', i, j))
                i = j
        ordered = list(reversed(segments)) if base_rtl else segments
        placed = []
        cur_v = 0
        for kind, s, e in ordered:
            seg_len = e - s
            placed.append((kind, s, e, cur_v, cur_v + seg_len))
            cur_v += seg_len
        return base_rtl, placed

    @classmethod
    def _visual_to_logical(cls, v_idx: int, raw: str, visual_text: str) -> int:
        if not raw:
            return 0
        v_idx = max(0, min(len(visual_text), int(v_idx)))
        if not _AR_RAW_RE.search(raw):
            return max(0, min(len(raw), v_idx))
        v_clean = sum(1 for ch in visual_text[:v_idx] if ch != _AR_ANTI_LIGATURE)
        clean_raw, clean_to_raw = cls._clean_raw_map(raw)
        n = len(clean_raw)
        if n == 0:
            return 0
        v_clean = max(0, min(n, v_clean))
        _, placed = cls._build_bidi_segments(clean_raw)
        l_clean = n
        for kind, s, e, vs, ve in placed:
            if vs <= v_clean <= ve:
                if kind == 'LTR':
                    if v_clean == vs and vs > 0:
                        continue
                    l_clean = s + (v_clean - vs)
                else:
                    l_clean = e - (v_clean - vs)
                break
        l_clean = max(0, min(n, l_clean))
        return clean_to_raw[l_clean] if clean_to_raw is not None else l_clean

    @classmethod
    def _logical_to_visual(cls, l_idx: int, raw: str, visual_text: str) -> int:
        if not raw or not visual_text:
            return 0
        l_idx = max(0, min(len(raw), int(l_idx)))
        if not _AR_RAW_RE.search(raw):
            return max(0, min(len(visual_text), l_idx))
        clean_raw, clean_to_raw = cls._clean_raw_map(raw)
        n = len(clean_raw)
        if n == 0:
            return 0
        if clean_to_raw is not None:
            l_clean = 0
            for ci, r_pos in enumerate(clean_to_raw):
                if r_pos <= l_idx:
                    l_clean = ci
                else:
                    break
            l_clean = min(n, l_clean)
        else:
            l_clean = l_idx
        _, placed = cls._build_bidi_segments(clean_raw)
        v_clean = 0
        if l_clean == 0:
            for kind, s, e, vs, ve in placed:
                if s == 0:
                    v_clean = ve if kind == 'RTL' else vs
                    break
        else:
            target_c = l_clean - 1
            for kind, s, e, vs, ve in placed:
                if s <= target_c < e:
                    v_clean = (vs + (l_clean - s)) if kind == 'LTR' else (vs + (e - l_clean))
                    break
        if _AR_ANTI_LIGATURE not in visual_text:
            return max(0, min(len(visual_text), v_clean))
        count = 0
        for idx, ch in enumerate(visual_text):
            if count >= v_clean:
                return idx
            if ch != _AR_ANTI_LIGATURE:
                count += 1
        return len(visual_text)

    def _sync_logical_cursor_from_widget(self):
        if self._cursor_ev is not None:
            return
        cur_v = self.cursor_index()
        if self._expected_visual_col is not None and cur_v == self._expected_visual_col:
            return
        if self._expected_visual_col is None and not self.focus:
            return
        self._logical_cursor = self._visual_to_logical(cur_v, self._raw_text, self.text or '')

    def _get_logical_selection_range(self):
        if not getattr(self, 'selection_text', ''):
            return None
        s_from, s_to = self.selection_from, self.selection_to
        if s_from == s_to:
            return None
        v_a, v_b = min(s_from, s_to), max(s_from, s_to)
        if v_a == 0 and v_b >= len(self.text):
            return 0, len(self._raw_text)
        l_a = self._visual_to_logical(v_a, self._raw_text, self.text or '')
        l_b = self._visual_to_logical(v_b, self._raw_text, self.text or '')
        return min(l_a, l_b), max(l_a, l_b)

    def set_raw_value(self, value: str):
        raw = str(value or '')
        if not self.password and getattr(self, 'input_filter', None):
            raw = self._apply_input_filter(raw, False, base_text='', insert_pos=0)
        self._raw_text = raw
        self._logical_cursor = len(self._raw_text)
        if self.password:
            self._updating_display = True
            try:
                self.text = self._raw_text
                self._expected_visual_col = len(self.text)
            finally:
                self._updating_display = False
            Clock.schedule_once(self._sync_hint_position, 0)
        else:
            self._update_display()

    def clear(self):
        self.set_raw_value('')

    def insert_text(self, substring, from_undo=False):
        if self.password:
            super().insert_text(substring, from_undo=from_undo)
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor
            return
        if not substring:
            return
        sel = self._get_logical_selection_range()
        if sel is not None:
            lo, hi = sel
            base = self._raw_text[:lo] + self._raw_text[hi:]
            pos = lo
            self.cancel_selection()
        else:
            self._sync_logical_cursor_from_widget()
            pos = max(0, min(len(self._raw_text), self._logical_cursor))
            base = self._raw_text
        filtered = self._apply_input_filter(substring, from_undo, base_text=base, insert_pos=pos)
        if not filtered:
            if sel is not None:
                self._raw_text = base
                self._logical_cursor = pos
                self._update_display()
            return
        self._raw_text = base[:pos] + filtered + base[pos:]
        self._logical_cursor = pos + len(filtered)
        self._update_display()

    def do_backspace(self, from_undo=False, mode='bkspc'):
        if self.password:
            super().do_backspace(from_undo=from_undo, mode=mode)
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor
            return
        if not self._raw_text:
            return
        sel = self._get_logical_selection_range()
        if sel is not None:
            lo, hi = sel
            self.cancel_selection()
            self._raw_text = self._raw_text[:lo] + self._raw_text[hi:]
            self._logical_cursor = lo
            self._update_display()
            return
        self._sync_logical_cursor_from_widget()
        pos = max(0, min(len(self._raw_text), self._logical_cursor))
        if mode == 'del':
            if pos >= len(self._raw_text):
                return
            self._raw_text = self._raw_text[:pos] + self._raw_text[pos + 1:]
            self._logical_cursor = pos
        else:
            if pos <= 0:
                return
            self._raw_text = self._raw_text[:pos - 1] + self._raw_text[pos:]
            self._logical_cursor = pos - 1
        self._update_display()

    def _update_display(self):
        self._updating_display = True
        try:
            self.text = ar_visual(self._raw_text, _INPUT_RESHAPER) if self._raw_text else ''
            self._update_alignment(self._raw_text)
        finally:
            self._updating_display = False
        target_v = self._logical_to_visual(self._logical_cursor, self._raw_text, self.text)
        self._expected_visual_col = target_v
        if self._cursor_ev:
            self._cursor_ev.cancel()
        self._cursor_ev = Clock.schedule_once(lambda dt, tv=target_v: self._apply_visual_cursor(tv), 0)
        Clock.schedule_once(self._sync_hint_position, 0)

    def _apply_visual_cursor(self, target_v: int):
        self._cursor_ev = None
        safe_v = max(0, min(len(self.text), int(target_v)))
        self._expected_visual_col = safe_v
        self.cursor = self.get_cursor_from_index(safe_v)

    def _sync_hint_position(self, dt=0):
        if self.text and not self.focus:
            parent_on_text = getattr(super(), 'on_text', None)
            if callable(parent_on_text):
                parent_on_text(self, self.text)
            set_text_fn = getattr(self, 'set_text', None)
            if callable(set_text_fn):
                set_text_fn(self, self.text)
            set_labels_fn = getattr(self, 'set_objects_labels', None)
            if callable(set_labels_fn):
                set_labels_fn()

    def on_size(self, *args):
        parent_on_size = getattr(super(), 'on_size', None)
        if callable(parent_on_size):
            parent_on_size(*args)
        if self.text:
            Clock.schedule_once(self._sync_hint_position, 0)

    def _update_alignment(self, text: str):
        if not text:
            self.halign = 'left'
            self.base_direction = 'ltr'
            return
        has_arabic = bool(_AR_RAW_RE.search(text))
        self.halign = 'right' if has_arabic else 'left'
        self.base_direction = 'rtl' if has_arabic else 'ltr'

    def on_password(self, instance, value):
        parent_on_pw = getattr(super(), 'on_password', None)
        if callable(parent_on_pw):
            parent_on_pw(instance, value)
        if not value:
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor

    def get_value(self) -> str:
        if self.password:
            return self.text or self._raw_text
        if not self._raw_text and self.text:
            return self.text
        return self._raw_text

    def on_text(self, instance, value):
        parent_on_text = getattr(super(), 'on_text', None)
        if callable(parent_on_text):
            parent_on_text(instance, value)
        if self._updating_display:
            return
        if self.password:
            self._raw_text = value or ''
            self._logical_cursor = len(self._raw_text)
            return
        if value == '' and self._raw_text != '':
            self._raw_text = ''
            self._logical_cursor = 0
            self._expected_visual_col = 0
            self._update_alignment('')


class _SmoothRecycleView(RecycleView):
    _pagination_attrs = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.data = []
        self.loading_lock = False
        self._restoring_scroll = False
        self._scroll_gen = 0
        self.do_scroll_x = False
        self.do_scroll_y = True
        self.scroll_type = ['bars', 'content']
        self.bar_width = dp(6)
        self.scroll_distance = dp(8)
        self.scroll_timeout = 150
        self.scroll_wheel_distance = dp(72)
        Clock.schedule_once(self._configure_scroll_effect, 0)

    def _configure_scroll_effect(self, dt=0):
        if hasattr(self, 'effect_y') and self.effect_y:
            self.effect_y.friction = 0.08
            if hasattr(self.effect_y, 'min_velocity'):
                self.effect_y.min_velocity = dp(8)

    def on_scroll_y(self, instance, value):
        if getattr(self, '_restoring_scroll', False) or not self._pagination_attrs:
            return
        app = MDApp.get_running_app()
        if not app:
            return
        loading_attr, offset_attr, src_attr, loader_name = self._pagination_attrs
        if value <= 0.15 and not self.loading_lock and len(self.data) >= 15:
            if (
                not getattr(app, loading_attr, False)
                and getattr(app, offset_attr, 0) < len(getattr(app, src_attr, []))
            ):
                self.loading_lock = True
                getattr(app, loader_name)(reset=False)

    def on_scroll_move(self, touch):
        res = super().on_scroll_move(touch)
        self._clamp_velocity()
        return res

    def on_touch_up(self, touch):
        res = super().on_touch_up(touch)
        self._clamp_velocity()
        return res

    def _clamp_velocity(self):
        if hasattr(self, 'effect_y') and self.effect_y:
            max_v = dp(3200)
            vel = getattr(self.effect_y, 'velocity', 0)
            if vel > max_v:
                self.effect_y.velocity = max_v
            elif vel < -max_v:
                self.effect_y.velocity = -max_v


class CardRecycleItem(RecycleDataViewBehavior, MDCard):
    text_code = StringProperty('')
    text_holder = StringProperty('')
    text_balance = StringProperty('')
    icon_color = ListProperty([0.04, 0.58, 0.22, 1])
    icon_bg = ColorProperty([0.90, 0.98, 0.92, 1])
    bg_color = ColorProperty([1, 1, 1, 1])
    raw_data = ObjectProperty(None, allownone=True)

    def refresh_view_attrs(self, rv, index, data):
        self.index = index
        self.text_code = ar_visual(data.get('code_str', ''))
        self.text_holder = ar_visual(data.get('holder_str', ''))
        self.text_balance = data.get('balance_str', '')
        self.icon_color = data.get('icon_color', [0.04, 0.58, 0.22, 1])
        self.icon_bg = data.get('icon_bg', [0.90, 0.98, 0.92, 1])
        self.bg_color = data.get('bg_color', [1, 1, 1, 1])
        self.raw_data = data.get('raw_data')
        return super().refresh_view_attrs(rv, index, data)

    def on_tap(self):
        app = MDApp.get_running_app()
        if app and self.raw_data:
            app.open_card_detail_dialog(self.raw_data)


class CardRecycleView(_SmoothRecycleView):
    _pagination_attrs = ('_is_loading_more_cards', '_cards_page_offset', '_cards_rv_source', '_load_more_cards')


class TxRecycleItem(RecycleDataViewBehavior, MDCard):
    text_type = StringProperty('')
    text_amount = StringProperty('')
    text_card = StringProperty('')
    text_meta = StringProperty('')
    text_balance = StringProperty('')
    icon_name = StringProperty('credit-card')
    icon_color = ListProperty([0.09, 0.44, 0.84, 1])
    bg_color = ColorProperty([1, 1, 1, 1])

    def refresh_view_attrs(self, rv, index, data):
        self.index = index
        self.text_type = ar_visual(data.get('type_str', ''))
        self.text_amount = data.get('amount_str', '')
        self.text_card = ar_visual(data.get('card_str', ''))
        self.text_meta = ar_visual(data.get('meta_str', ''))
        self.text_balance = data.get('balance_str', '')
        self.icon_name = data.get('icon_name', 'credit-card')
        self.icon_color = data.get('icon_color', [0.09, 0.44, 0.84, 1])
        self.bg_color = data.get('bg_color', [1, 1, 1, 1])
        return super().refresh_view_attrs(rv, index, data)


class TxRecycleView(_SmoothRecycleView):
    _pagination_attrs = ('_is_loading_more_tx', '_tx_page_offset', '_tx_rv_source', '_load_more_tx')


# ===================== 7. APPLICATION PRINCIPALE (ParcProMobileApp) =====================================

class ParcProMobileApp(MDApp):
    is_seller_mode = BooleanProperty(False)

    _BACKUP_SETTINGS_KEYS = (
        'servers_config',
        'config',
        'credentials',
        'last_login',
        'deduction_config',
        'screen_config',
        'scanner_config',
    )

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.last_ping = 0
        self.local_server_ip = '192.168.1.100'
        self.external_server_ip = ''
        self.active_server_ip = '192.168.1.100'
        self.current_user_name = 'ADMIN'
        self.current_user_role = 'Administrateur'
        self.is_server_reachable = False
        self.is_offline_mode = False
        self.park_name = 'Parc Principal'

        self.deduct_amount = 100
        self.attraction_name = 'Manège Principal'
        self.auto_deduct_on_scan = True
        self.variable_amount_mode = False
        self.scanner_sound_enabled = True

        self.store = None
        self.cache_store = None
        self.scanner_history_store = None
        self.status_bar_label = None
        self.status_bar_icon = None
        self.status_bar_bg = None
        self._notify_event = None
        self._heartbeat_event = None
        self._refresh_event = None

        self._heartbeat_session = None

        self._cards_cache = []
        self._tx_cache = []
        self._stats_cache = {}
        self._last_rendered_stats = None
        self._stats_gen = 0
        self._cards_gen = 0
        self._tx_gen = 0

        self._cards_rv_source = []
        self._cards_page_offset = 0
        self._is_loading_more_cards = False
        self._cards_rv_seq = 0

        self._tx_rv_source = []
        self._tx_page_offset = 0
        self._is_loading_more_tx = False
        self._tx_rv_seq = 0

        self.admin_start_date = datetime.now().strftime('%Y-%m-%d')
        self.admin_end_date = self.admin_start_date
        self._dash_period_key = 'auj'
        self._tx_start_date = self.admin_start_date
        self._tx_end_date = self.admin_end_date
        self._tx_period_key = 'auj'

        self.session_scans = []
        self.session_deducted_total = Decimal('0')
        self._is_processing_scan = False
        self._scanner_active = False
        self.same_card_cooldown = 5.0
        self._card_cooldowns = {}
        self._dup_alert_times = {}

        self.dialog = None
        self.stores_dialog = None
        self.dialog_edit_srv = None
        self.dialog_select_magasin = None
        self.multi_status_dialog = None
        self.deduct_cfg_dialog = None
        self.cards_dialog = None
        self.tx_dialog = None
        self.card_detail_dialog = None
        self.activation_dialog_ref = None
        self.filter_dialog = None
        self._var_deduct_dialog = None
        self._active_info_dialog = None
        self._active_confirm_dialog = None
        self._exit_dialog = None
        self._logout_dialog = None
        self._deferred_started = False
        self._activation_trial_expired = False

    @property
    def api_base(self) -> str:
        return ApiClient.build_base_url(self.active_server_ip)

    def fix_text(self, text) -> str:
        return ar_visual(text)

    def _api_request_async(self, method: str, path: str, payload: dict = None, on_success=None, on_error=None, timeout: tuple = (2.5, 6.0)):
        base = self.api_base
        if not base:
            if on_error:
                Clock.schedule_once(lambda dt: on_error(None, 'Serveur non configuré.', {}), 0)
            return
        url = f'{base}{path if path.startswith("/") else "/" + path}'
        headers = ApiClient.build_headers()

        def _worker():
            sess = ApiClient.get_thread_session()
            try:
                if method.upper() == 'POST':
                    r = sess.post(url, json=payload or {}, headers=headers, timeout=timeout, verify=False)
                else:
                    r = sess.get(url, headers=headers, timeout=timeout, verify=False)
                try:
                    data = r.json() if r.content else {}
                except Exception:
                    data = {'message': r.text[:200] if r.text else ''}
                if 200 <= r.status_code < 300:
                    if on_success:
                        Clock.schedule_once(lambda dt, d=data: on_success(d), 0)
                else:
                    raw_msg = data.get('message') or data.get('error') or ''
                    if r.status_code == 403 and not raw_msg:
                        raw_msg = 'Accès refusé : Code PIN invalide ou manquant.'
                    err_msg = ServerProtocol.translate_server_error_fr(raw_msg or 'Opération refusée par le serveur.')
                    if on_error:
                        Clock.schedule_once(lambda dt, sc=r.status_code, em=err_msg, d=data: on_error(sc, em, d), 0)
            except requests.exceptions.Timeout:
                if on_error:
                    Clock.schedule_once(lambda dt: on_error(None, 'Délai de connexion dépassé.', {}), 0)
            except Exception:
                if on_error:
                    Clock.schedule_once(lambda dt: on_error(None, 'Serveur inaccessible.', {}), 0)

        threading.Thread(target=_worker, daemon=True).start()

    def _fit_dialog(self, dlg, top_pad: float = 14, side_pad: float = 14, bottom_pad: float = 12, spacer_top: float = 4):
        if not dlg:
            return
        try:
            if 'container' in dlg.ids:
                dlg.ids.container.padding = [dp(side_pad), dp(top_pad), dp(side_pad), dp(bottom_pad)]
            if 'spacer_top_box' in dlg.ids:
                dlg.ids.spacer_top_box.padding = [0, dp(spacer_top), 0, 0]
        except Exception:
            pass

    def _preserve_rv_scroll_on_append(self, rv, new_data: list, reset: bool):
        if not rv:
            return

        rv._scroll_gen = getattr(rv, '_scroll_gen', 0) + 1
        gen = rv._scroll_gen
        lm = getattr(rv, 'layout_manager', None)

        prev_h_cb = getattr(rv, '_pending_h_cb', None)
        if prev_h_cb and lm:
            try:
                lm.unbind(height=prev_h_cb)
            except Exception:
                pass
            rv._pending_h_cb = None

        def _get_pad_y(layout_mgr) -> float:
            if not layout_mgr:
                return 0.0
            pad = list(getattr(layout_mgr, 'padding', None) or [0, 0, 0, 0])
            if len(pad) >= 4:
                return float(pad[1]) + float(pad[3])
            if len(pad) >= 2:
                return float(pad[1]) * 2.0
            if len(pad) == 1:
                return float(pad[0]) * 2.0
            return 0.0

        if reset:
            rv._restoring_scroll = True
            rv.data = new_data
            rv.refresh_from_data()
            rv.scroll_y = 1.0

            def _compute_scrollable_h() -> float:
                if lm is None or rv.height <= 0:
                    return 0.0
                c_h = max(float(getattr(lm, 'height', 0) or 0), float(getattr(lm, 'minimum_height', 0) or 0))
                if c_h <= 0 and new_data:
                    item_h = float(lm.default_size[1] or dp(88))
                    sp = float(lm.spacing or 0)
                    c_h = _get_pad_y(lm) + len(new_data) * item_h + max(0, len(new_data) - 1) * sp
                return max(0.0, c_h - float(rv.height))

            def _apply_top(*_):
                if getattr(rv, '_scroll_gen', 0) != gen:
                    return
                scrollable_h = _compute_scrollable_h()
                eff = getattr(rv, 'effect_y', None)
                if eff is not None:
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    eff.min = -scrollable_h
                    eff.max = 0.0
                    eff.value = -scrollable_h
                rv.scroll_y = 1.0
                if hasattr(rv, 'refresh_from_viewport'):
                    rv.refresh_from_viewport()

            def _release_top(*_):
                if getattr(rv, '_scroll_gen', 0) != gen:
                    return
                _apply_top()
                rv._restoring_scroll = False
                rv.loading_lock = False

            Clock.schedule_once(_apply_top, 0)
            Clock.schedule_once(_release_top, 0.06)
            return

        if not new_data:
            rv.loading_lock = False
            return

        old_count = len(rv.data)
        old_sy = max(0.0, min(1.0, float(rv.scroll_y)))
        vp_h = max(1.0, float(rv.height))
        if lm:
            item_h = float(lm.default_size[1] or dp(88))
            sp = float(lm.spacing or 0)
            pad_y = _get_pad_y(lm)
        else:
            item_h, sp, pad_y = float(dp(88)), float(dp(7)), 0.0

        def _calc_h(n: int) -> float:
            if n <= 0:
                return pad_y
            return pad_y + n * item_h + max(0, n - 1) * sp

        old_h = float(lm.height) if (lm and getattr(lm, 'height', 0) > 0) else _calc_h(old_count)
        dist_from_top = (1.0 - old_sy) * max(0.0, old_h - vp_h)

        rv._restoring_scroll = True

        def _apply_exact_scroll(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            cur_vp_h = max(1.0, float(rv.height))
            cur_lm = getattr(rv, 'layout_manager', None)
            lm_h = float(getattr(cur_lm, 'height', 0) or 0) if cur_lm else 0.0
            actual_h = lm_h if lm_h > old_h else est_new_h
            eff = getattr(rv, 'effect_y', None)
            if actual_h <= cur_vp_h:
                target_sy = 1.0
                if eff is not None:
                    eff.min = 0.0
                    eff.max = 0.0
                    eff.value = 0.0
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
            else:
                scrollable_h = max(1.0, actual_h - cur_vp_h)
                clamped_dist = max(0.0, min(scrollable_h, dist_from_top))
                target_sy = max(0.0, min(1.0, 1.0 - (clamped_dist / scrollable_h)))
                target_eff = -target_sy * scrollable_h
                if eff is not None:
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    if old_sy <= 0.01:
                        eff.velocity = 0.0
                    eff.min = -scrollable_h
                    eff.max = 0.0
                    eff.value = target_eff
            if lm_h >= actual_h - 1.0 or actual_h <= cur_vp_h:
                rv.scroll_y = target_sy

        def _on_lm_height(inst, val):
            if getattr(rv, '_scroll_gen', 0) != gen:
                try:
                    inst.unbind(height=_on_lm_height)
                except Exception:
                    pass
                return
            if float(val or 0) > old_h:
                _apply_exact_scroll()

        if lm is not None:
            rv._pending_h_cb = _on_lm_height
            lm.bind(height=_on_lm_height)

        rv.data.extend(new_data)
        est_new_h = _calc_h(len(rv.data))
        rv.refresh_from_data()

        def _release_scroll_lock(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            if lm is not None and getattr(rv, '_pending_h_cb', None) is _on_lm_height:
                try:
                    lm.unbind(height=_on_lm_height)
                except Exception:
                    pass
                rv._pending_h_cb = None
            _apply_exact_scroll()
            rv._restoring_scroll = False
            rv.loading_lock = False

        Clock.schedule_once(_apply_exact_scroll, 0)
        Clock.schedule_once(_release_scroll_lock, 0.04)

    def _ui_card_btn(
        self,
        text: str,
        bg_color,
        text_color=(1, 1, 1, 1),
        icon: str = None,
        height: float = 48,
        radius: float = 12,
        size_hint_x: float = 1,
        font_size: str = '14sp',
        border_color=None,
        elevation: int = 0,
        on_release=None,
    ) -> MDCard:
        btn = MDCard(
            orientation='horizontal',
            size_hint_x=size_hint_x,
            size_hint_y=None,
            height=dp(height),
            radius=[radius],
            elevation=elevation,
            md_bg_color=bg_color,
            ripple_behavior=True,
            spacing=dp(6),
            padding=[dp(8), 0],
        )
        if border_color is not None:
            btn.line_color = border_color
            btn.line_width = 1
        if on_release is not None:
            btn.bind(on_release=on_release)
        try:
            base_sp = float(str(font_size).lower().replace('sp', '').replace('dp', '').strip())
        except Exception:
            base_sp = 14.0

        btn.add_widget(MDBoxLayout())
        ico = None
        if icon:
            ico = MDIcon(
                icon=icon,
                theme_text_color='Custom',
                text_color=text_color,
                font_size='18sp',
                size_hint=(None, None),
                size=(dp(20), dp(20)),
                halign='center',
                valign='middle',
                pos_hint={'center_y': 0.5},
            )
            btn._ico = ico
            btn.add_widget(ico)

        lbl = MDLabel(
            text=ar_visual(text),
            font_name='ArabicFont',
            bold=True,
            font_size=font_size,
            theme_text_color='Custom',
            text_color=text_color,
            size_hint=(None, None),
            max_lines=1,
            shorten_from='right',
            halign='center',
            valign='middle',
            pos_hint={'center_y': 0.5},
        )
        btn._lbl = lbl
        btn.add_widget(lbl)
        btn.add_widget(MDBoxLayout())

        def _sync_btn_fit(*_):
            if btn.width <= 0:
                return
            pad_x = (btn.padding[0] + btn.padding[2]) if len(btn.padding) >= 4 else (btn.padding[0] * 2)
            ico_w = (ico.width + btn.spacing) if ico is not None else 0
            max_lbl_w = max(dp(10), btn.width - pad_x - ico_w)
            cur_sp, min_sp = base_sp, max(9.5, base_sp - 4.5)
            lbl.shorten = False
            lbl.text_size = (None, None)
            lbl.font_size = f'{cur_sp}sp'
            lbl.texture_update()
            nat_w, nat_h = lbl.texture_size
            while nat_w > max_lbl_w and cur_sp > min_sp:
                cur_sp = max(min_sp, cur_sp - 0.5)
                lbl.font_size = f'{cur_sp}sp'
                lbl.texture_update()
                nat_w, nat_h = lbl.texture_size
            lbl.height = max(dp(20), nat_h)
            if nat_w > max_lbl_w:
                lbl.width = max_lbl_w
                lbl.text_size = (max_lbl_w, None)
                lbl.shorten = True
            else:
                lbl.width = nat_w
                lbl.text_size = (None, None)
                lbl.shorten = False

        btn.bind(width=_sync_btn_fit)
        lbl.bind(text=_sync_btn_fit)
        Clock.schedule_once(_sync_btn_fit, 0)
        return btn

    def _ui_icon_pill(
        self,
        icon_name: str,
        bg_color,
        icon_color,
        on_release=None,
        size_dp: float = 40,
        radius: float = 10,
        icon_size: str = '20sp',
        border_color=None,
        clickable: bool = False,
    ):
        sz = max(dp(18), dp(size_dp) * 0.55)
        is_interactive = bool(on_release is not None or clickable)

        if not is_interactive:
            badge = MDFloatLayout(size_hint=(None, None), size=(dp(size_dp), dp(size_dp)), pos_hint={'center_y': 0.5})
            with badge.canvas.before:
                bg_instr = Color(*bg_color)
                bg_rect = RoundedRectangle(pos=badge.pos, size=badge.size, radius=[dp(radius)])
                border_instr = None
                border_line = None
                if border_color is not None:
                    border_instr = Color(*border_color)
                    border_line = Line(rounded_rectangle=(badge.x, badge.y, badge.width, badge.height, dp(radius)), width=1)

            def _sync_badge(inst, val):
                bg_rect.pos = inst.pos
                bg_rect.size = inst.size
                if border_line is not None:
                    border_line.rounded_rectangle = (inst.x, inst.y, inst.width, inst.height, dp(radius))

            badge.bind(pos=_sync_badge, size=_sync_badge)
            ico = MDIcon(
                icon=icon_name,
                theme_text_color='Custom',
                text_color=icon_color,
                font_size=icon_size,
                size_hint=(None, None),
                size=(sz, sz),
                halign='center',
                valign='middle',
                pos_hint={'center_x': 0.5, 'center_y': 0.5},
            )
            badge._ico = ico
            badge._bg_color_instr = bg_instr
            badge._border_color_instr = border_instr
            badge.add_widget(ico)
            return badge

        btn = MDCard(
            size_hint=(None, None),
            size=(dp(size_dp), dp(size_dp)),
            radius=[radius],
            elevation=0,
            md_bg_color=bg_color,
            ripple_behavior=True,
            pos_hint={'center_y': 0.5},
        )
        if border_color is not None:
            btn.line_color = border_color
            btn.line_width = 1
        if on_release is not None:
            btn.bind(on_release=on_release)
        fl = MDFloatLayout()
        ico = MDIcon(
            icon=icon_name,
            theme_text_color='Custom',
            text_color=icon_color,
            font_size=icon_size,
            size_hint=(None, None),
            size=(sz, sz),
            halign='center',
            valign='middle',
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
        )
        fl.add_widget(ico)
        btn._ico = ico
        btn.add_widget(fl)
        return btn

    def _ui_section_card(self, bg_color, border_color, icon_name: str, title_text: str, icon_color=None) -> MDCard:
        card = MDCard(
            orientation='vertical',
            radius=[14],
            padding=[dp(12), dp(10)],
            spacing=dp(8),
            elevation=0,
            adaptive_height=True,
            md_bg_color=bg_color,
            line_color=border_color,
            line_width=1,
        )
        ic_c = icon_color or self.theme_cls.primary_color
        hdr = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, adaptive_height=True)
        hdr.add_widget(MDIcon(icon=icon_name, theme_text_color='Custom', text_color=ic_c, font_size='19sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
        hdr.add_widget(self._ui_wrap_label(title_text, font_style='Subtitle2', bold=True, theme_color='Custom', text_color=ic_c, min_h=24))
        card.add_widget(hdr)
        card.add_widget(MDSeparator(height=dp(1), color=(0, 0, 0, 0.08)))
        return card

    def _ui_wrap_label(
        self,
        text: str,
        font_style: str = 'Body2',
        halign: str = 'left',
        bold: bool = False,
        theme_color: str = 'Secondary',
        text_color=None,
        min_h: float = 20,
        font_size: str = None,
        size_hint_x: float = 1,
        font_name: str = 'ArabicFont',
        markup: bool = False,
    ) -> MDLabel:
        kw = {
            'text': ar_visual(text),
            'font_style': font_style,
            'halign': halign,
            'valign': 'middle',
            'bold': bold,
            'theme_text_color': theme_color,
            'size_hint_x': size_hint_x,
            'size_hint_y': None,
            'height': dp(min_h),
            'font_name': font_name,
            'markup': markup,
        }
        if text_color is not None:
            kw['text_color'] = text_color
        if font_size is not None:
            kw['font_size'] = font_size
        lbl = MDLabel(**kw)
        lbl.bind(
            width=lambda inst, val: setattr(inst, 'text_size', (max(1, val), None)),
            texture_size=lambda inst, val: setattr(inst, 'height', max(dp(min_h), val[1])),
        )
        return lbl

    def _ui_period_tabs(self, on_filter, on_calendar):
        class _PeriodPill(MDCard):
            text = StringProperty('')
            text_color = ColorProperty([0.35, 0.38, 0.45, 1])

            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.size_hint_x = 1
                self.size_hint_y = 1
                self.radius = [9]
                self.elevation = 0
                self.ripple_behavior = True
                self._lbl = MDLabel(text=self.text, bold=True, font_size='10.5sp', halign='center', valign='middle', max_lines=1, theme_text_color='Custom', text_color=self.text_color)
                self.add_widget(self._lbl)
                self.bind(text=lambda inst, val: setattr(self._lbl, 'text', val), text_color=lambda inst, val: setattr(self._lbl, 'text_color', val))

        tabs_container = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(42), radius=[12], elevation=0, md_bg_color=(1, 1, 1, 0.96), line_color=(0.82, 0.80, 0.93, 1), line_width=1, padding=dp(4), spacing=dp(3))
        btns = {
            'auj': _PeriodPill(text='AUJ', on_release=lambda x: on_filter('auj')),
            'hier': _PeriodPill(text='HIE', on_release=lambda x: on_filter('hier')),
            'semaine': _PeriodPill(text='SEM', on_release=lambda x: on_filter('semaine')),
            'mois': _PeriodPill(text='MOI', on_release=lambda x: on_filter('mois')),
            'annee': _PeriodPill(text='ANN', on_release=lambda x: on_filter('annee')),
            'tout': _PeriodPill(text='TOU', on_release=lambda x: on_filter('tout')),
            'custom': _PeriodPill(text='CAL', on_release=on_calendar),
        }
        for key in ('auj', 'hier', 'semaine', 'mois', 'annee', 'tout', 'custom'):
            tabs_container.add_widget(btns[key])
        return tabs_container, btns

    def _activate_period_tab(self, btns: dict, active_key: str, cal_label: str = 'CAL'):
        inact_bg, act_bg = (0.94, 0.95, 0.97, 1), (0.09, 0.44, 0.84, 1)
        inact_txt, act_txt = (0.35, 0.38, 0.45, 1), (1, 1, 1, 1)
        for k, b in btns.items():
            is_act = k == active_key
            b.md_bg_color = act_bg if is_act else inact_bg
            b.text_color = act_txt if is_act else inact_txt
        if 'custom' in btns:
            btns['custom'].text = cal_label

    @staticmethod
    def _resolve_period_dates(filter_type: str = 'auj', start_d=None, end_d=None) -> tuple:
        today = datetime.now().date()
        s_d, e_d = today, today
        cal_lbl, active_k = 'CAL', filter_type or 'auj'
        if filter_type == 'custom' and start_d:
            s_d, e_d = start_d, (end_d or start_d)
            cal_lbl = s_d.strftime('%d/%m') if s_d == e_d else 'CAL'
            period_desc = s_d.strftime('%d/%m/%Y') if s_d == e_d else f"Du {s_d.strftime('%d/%m/%Y')} au {e_d.strftime('%d/%m/%Y')}"
        elif filter_type == 'hier':
            s_d = e_d = today - timedelta(days=1)
            period_desc = 'Hier'
        elif filter_type == 'semaine':
            s_d = today - timedelta(days=today.weekday())
            period_desc = 'Cette semaine'
        elif filter_type == 'mois':
            s_d = today.replace(day=1)
            period_desc = 'Ce mois'
        elif filter_type == 'annee':
            s_d = today.replace(month=1, day=1)
            period_desc = f'Année {today.year}'
        elif filter_type == 'tout':
            s_d = datetime.strptime('2000-01-01', '%Y-%m-%d').date()
            period_desc = 'Tout le temps'
        else:
            active_k = 'auj'
            period_desc = "Aujourd'hui"
        return active_k, str(s_d), str(e_d), cal_lbl, period_desc

    def _ui_filter_menu(self, title: str, options: list, current_code: str, on_select):
        content = MDBoxLayout(
            orientation='vertical',
            spacing=dp(10),
            size_hint_y=None,
            height=min(dp(380), Window.height * 0.68),
            padding=[dp(2), dp(4), dp(2), dp(2)],
        )
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        lst = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(8), padding=[dp(2), dp(4), dp(2), dp(4)])
        dlg_ref = {'dlg': None}

        for opt in options:
            label = opt['label']
            code = opt['code']
            ico_name = opt.get('icon', 'tag-outline')
            ico_col = opt.get('color', (0.45, 0.48, 0.55, 1))
            is_sel = code == current_code

            card = MDCard(
                orientation='horizontal',
                size_hint=(1, None),
                height=dp(48),
                radius=[12],
                elevation=0,
                md_bg_color=(0.90, 0.95, 1, 1) if is_sel else (0.97, 0.98, 0.99, 1),
                line_color=(0.1, 0.45, 0.85, 0.6) if is_sel else (0.89, 0.91, 0.94, 1),
                line_width=1.2 if is_sel else 1,
                padding=[dp(12), 0, dp(8), 0],
                spacing=dp(10),
                ripple_behavior=True,
                on_release=lambda x, c=code: [dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None, on_select(c)],
            )
            card.add_widget(
                MDIcon(
                    icon=ico_name,
                    theme_text_color='Custom',
                    text_color=(0.1, 0.45, 0.85, 1) if is_sel else ico_col,
                    font_size='20sp',
                    size_hint=(None, None),
                    size=(dp(22), dp(22)),
                    pos_hint={'center_y': 0.5},
                )
            )
            card.add_widget(
                MDLabel(
                    text=label,
                    font_name='ArabicFont',
                    theme_text_color='Custom',
                    text_color=(0.08, 0.35, 0.72, 1) if is_sel else (0.15, 0.17, 0.22, 1),
                    font_style='Subtitle2',
                    bold=True,
                    halign='left',
                    valign='middle',
                    shorten=True,
                )
            )
            if is_sel:
                card.add_widget(
                    MDIcon(
                        icon='check-circle',
                        theme_text_color='Custom',
                        text_color=(0.1, 0.45, 0.85, 1),
                        font_size='20sp',
                        size_hint=(None, None),
                        size=(dp(22), dp(22)),
                        pos_hint={'center_y': 0.5},
                    )
                )
            lst.add_widget(card)

        scroll.add_widget(lst)
        content.add_widget(scroll)
        content.add_widget(
            self._ui_card_btn(
                'FERMER',
                (0.92, 0.93, 0.95, 1),
                text_color=(0.35, 0.35, 0.4, 1),
                height=44,
                on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None,
            )
        )

        dlg = MDDialog(
            title=title,
            type='custom',
            content_cls=content,
            size_hint=(0.90, None),
            radius=[18, 18, 18, 18],
            buttons=[],
        )
        dlg_ref['dlg'] = dlg
        self.filter_dialog = dlg
        self._fit_dialog(dlg)
        dlg.open()
        Clock.schedule_once(lambda dt: setattr(scroll, 'scroll_y', 1.0), 0.05)
        return dlg

    def _ui_info_dialog(self, title: str, message: str, button_text: str = 'COMPRIS', icon: str = 'alert-circle-outline', accent_color=(0.82, 0.12, 0.12, 1), soft_bg=(1, 0.94, 0.94, 1)):
        if getattr(self, '_active_info_dialog', None):
            try:
                self._active_info_dialog.dismiss()
            except Exception:
                pass
        content = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(12), padding=[0, 0, 0, dp(2)])
        badge = self._ui_icon_pill(icon, soft_bg, accent_color, size_dp=56, radius=28, icon_size='28sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)
        content.add_widget(self._ui_wrap_label(title, font_style='H6', halign='center', bold=True, theme_color='Custom', text_color=accent_color, min_h=26))
        msg_card = MDCard(orientation='vertical', size_hint=(1, None), adaptive_height=True, radius=[12], elevation=0, md_bg_color=soft_bg, line_color=(accent_color[0], accent_color[1], accent_color[2], 0.3), line_width=1, padding=[dp(14), dp(12)])
        msg_card.add_widget(self._ui_wrap_label(message, font_style='Body2', halign='center', bold=True, theme_color='Primary', min_h=22))
        content.add_widget(msg_card)
        dlg_ref = {'dlg': None}
        content.add_widget(self._ui_card_btn(button_text, accent_color, icon='check-circle-outline', font_size='14.5sp', elevation=1, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))
        dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.90, None), radius=[20, 20, 20, 20], buttons=[])
        dlg_ref['dlg'] = dlg
        self._active_info_dialog = dlg
        self._fit_dialog(dlg, top_pad=12, side_pad=14, bottom_pad=12, spacer_top=0)
        dlg.open()
        return dlg

    def _ui_confirm_dialog(self, title: str, message: str, confirm_text: str = 'CONFIRMER', cancel_text: str = 'ANNULER', icon: str = 'alert-circle-outline', accent_color=(0.82, 0.12, 0.12, 1), soft_bg=(1, 0.94, 0.94, 1), on_confirm=None, on_cancel=None, track_attr: str = '_active_confirm_dialog'):
        if getattr(self, track_attr, None):
            try:
                getattr(self, track_attr).dismiss()
            except Exception:
                pass
        content = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(12), padding=[0, 0, 0, dp(2)])
        badge = self._ui_icon_pill(icon, soft_bg, accent_color, size_dp=56, radius=28, icon_size='28sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)
        content.add_widget(self._ui_wrap_label(title, font_style='H6', halign='center', bold=True, theme_color='Custom', text_color=accent_color, min_h=26))
        msg_card = MDCard(orientation='vertical', size_hint=(1, None), adaptive_height=True, radius=[12], elevation=0, md_bg_color=soft_bg, line_color=(accent_color[0], accent_color[1], accent_color[2], 0.3), line_width=1, padding=[dp(14), dp(10)])
        msg_card.add_widget(self._ui_wrap_label(message, font_style='Body2', halign='center', bold=True, theme_color='Primary', min_h=22))
        content.add_widget(msg_card)
        dlg_ref = {'dlg': None, 'confirmed': False}
        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(48))
        btns.add_widget(self._ui_card_btn(cancel_text, (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.42, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))
        btns.add_widget(self._ui_card_btn(confirm_text, accent_color, icon='check-circle-outline', size_hint_x=0.58, elevation=1, on_release=lambda *a: [dlg_ref.__setitem__('confirmed', True), dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None, on_confirm() if on_confirm else None]))
        content.add_widget(btns)
        dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.90, None), radius=[20, 20, 20, 20], buttons=[])
        dlg_ref['dlg'] = dlg
        if on_cancel:
            dlg.bind(on_dismiss=lambda *a: on_cancel() if not dlg_ref['confirmed'] else None)
        setattr(self, track_attr, dlg)
        self._fit_dialog(dlg, top_pad=12, side_pad=14, bottom_pad=12, spacer_top=0)
        dlg.open()
        return dlg

    def _amount_input_filter(self, tf: MDTextField, substring: str, from_undo: bool, allow_decimal: bool = True) -> str:
        allowed = '0123456789.' if allow_decimal else '0123456789'
        cleaned = ''.join(ch for ch in str(substring or '') if ch in allowed)
        if not cleaned:
            return ''
        cur_txt = tf.text or ''
        if getattr(tf, 'selection_text', ''):
            lo = min(tf.selection_from, tf.selection_to)
            hi = max(tf.selection_from, tf.selection_to)
            base = cur_txt[:lo] + cur_txt[hi:]
            pos = lo
        else:
            base = cur_txt
            pos = tf.cursor_index()
        candidate = base[:pos] + cleaned + base[pos:]
        pattern = r'(?:|0(?:\.\d{0,2})?|[1-9]\d{0,4}(?:\.\d{0,2})?)' if allow_decimal else r'(?:|[1-9]\d{0,4})'
        if re.fullmatch(pattern, candidate) is None:
            return ''
        return cleaned

    def build(self):
        Builder.load_string(KV_BUILDER)
        self.title = APP_NAME
        self.theme_cls.primary_palette = 'Blue'
        self.theme_cls.accent_palette = 'Amber'
        self.theme_cls.theme_style = 'Light'
        for style_key, spec in (
            ('H4', ['ArabicFont', 34, False, 0.25]),
            ('H5', ['ArabicFont', 24, False, 0]),
            ('H6', ['ArabicFont', 20, False, 0.15]),
            ('Subtitle1', ['ArabicFont', 16, False, 0.15]),
            ('Subtitle2', ['ArabicFont', 14, False, 0.1]),
            ('Body1', ['ArabicFont', 16, False, 0.5]),
            ('Body2', ['ArabicFont', 14, False, 0.25]),
            ('Button', ['ArabicFont', 14, True, 1.25]),
            ('Caption', ['ArabicFont', 12, False, 0.4]),
        ):
            self.theme_cls.font_styles[style_key] = spec

        self.data_dir = self.user_data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.store = load_safe_store(self.data_dir, 'app_settings.json')
        self.cache_store = load_safe_store(self.data_dir, 'cache_data.json')
        self.scanner_history_store = load_safe_store(self.data_dir, 'scanner_history.json')

        if self.store.exists('config'):
            conf = self.store.get('config')
            self.local_server_ip = conf.get('ip', '192.168.1.100')
            self.external_server_ip = conf.get('ext_ip', '')
            self.is_seller_mode = bool(conf.get('seller_mode', False))
            self.active_server_ip = self.local_server_ip

        if self.store.exists('deduction_config'):
            dconf = self.store.get('deduction_config')
            raw_amt = dconf.get('amount', dconf.get('points', 100))
            self.deduct_amount = max(1, int(float(raw_amt or 100)))
            self.attraction_name = str(dconf.get('attraction_name', 'Manège Principal') or 'Manège Principal')
            self.auto_deduct_on_scan = bool(dconf.get('auto_deduct', True))
            self.variable_amount_mode = bool(dconf.get('variable_mode', False))
            self.scanner_sound_enabled = bool(dconf.get('sound', True))
        else:
            self.store.put(
                'deduction_config',
                amount=100,
                attraction_name='Manège Principal',
                auto_deduct=True,
                variable_mode=False,
                sound=True,
            )

        if self.cache_store.exists('cards_cache'):
            self._cards_cache = list(self.cache_store.get('cards_cache').get('items', []))
        if self.cache_store.exists('tx_cache'):
            self._tx_cache = list(self.cache_store.get('tx_cache').get('items', []))
        if self.cache_store.exists('stats_cache'):
            self._stats_cache = dict(self.cache_store.get('stats_cache').get('data', {}))

        self.root_box = MDBoxLayout(orientation='vertical')
        self.sm = MDScreenManager()
        self.sm.add_widget(self._build_login_screen())
        self.sm.add_widget(self._build_dashboard_screen())
        self.sm.add_widget(self._build_scanner_screen())
        self.root_box.add_widget(self.sm)

        self.status_bar_bg = MDCard(
            orientation='horizontal',
            size_hint_y=None,
            height=dp(40),
            radius=[0],
            md_bg_color=(0.14, 0.16, 0.20, 1),
            line_color=(0.24, 0.27, 0.33, 1),
            line_width=1,
            elevation=0,
            padding=[dp(12), dp(6), dp(12), dp(6)],
            spacing=0,
        )
        self._status_spacer_l = MDBoxLayout(size_hint_x=1)
        self._status_inner_box = MDBoxLayout(
            orientation='horizontal',
            size_hint=(None, None),
            height=dp(24),
            spacing=dp(8),
            pos_hint={'center_y': 0.5},
        )
        self.status_bar_icon = MDIcon(
            icon='wifi-sync',
            theme_text_color='Custom',
            text_color=(0.75, 0.85, 0.98, 1),
            font_size='17sp',
            size_hint=(None, None),
            size=(dp(18), dp(18)),
            pos_hint={'center_y': 0.5},
        )
        self.status_bar_label = MDLabel(
            text='Initialisation...',
            font_name='ArabicFont',
            halign='center',
            valign='middle',
            theme_text_color='Custom',
            text_color=(1, 1, 1, 1),
            font_size='12sp',
            bold=True,
            size_hint=(None, None),
            height=dp(24),
            shorten=False,
            max_lines=0,
            pos_hint={'center_y': 0.5},
        )
        self._status_spacer_r = MDBoxLayout(size_hint_x=1)
        self._status_inner_box.add_widget(self.status_bar_icon)
        self._status_inner_box.add_widget(self.status_bar_label)
        self.status_bar_bg.add_widget(self._status_spacer_l)
        self.status_bar_bg.add_widget(self._status_inner_box)
        self.status_bar_bg.add_widget(self._status_spacer_r)
        self.status_bar_bg.bind(width=self._sync_status_bar_fit)
        self.status_bar_label.bind(text=self._sync_status_bar_fit)
        Clock.schedule_once(self._sync_status_bar_fit, 0)
        self.root_box.add_widget(self.status_bar_bg)

        self.init_servers_config()
        self.apply_active_server()
        self._heartbeat_event = Clock.schedule_interval(self.check_server_heartbeat, 5)
        return self.root_box

    def on_start(self):
        Window.bind(on_keyboard=self.on_keyboard)
        waiting_storage_perm = False
        if platform == 'android':
            waiting_storage_perm = self.request_android_permissions()
            try:
                self.tone_gen = ToneGenerator(3, 100)
            except Exception:
                self.tone_gen = None
        keep_on = self.store.get('screen_config').get('keep_on', True) if self.store.exists('screen_config') else True
        Clock.schedule_once(lambda dt: self.set_screen_keep_alive(keep_on), 0.8)
        Clock.schedule_once(self._deferred_start, 3.0 if waiting_storage_perm else 0.4)

    def on_pause(self):
        if getattr(self, '_scanner_active', False) and self.sm.current == 'scanner':
            self._stop_scanner_camera()
            self._resume_scanner_needed = True
        return True

    def on_resume(self):
        if platform == 'android':
            keep_on = True
            if self.store and self.store.exists('screen_config'):
                keep_on = self.store.get('screen_config').get('keep_on', True)
            self.set_screen_keep_alive(keep_on)
            Clock.schedule_once(lambda dt: self._recheck_license_after_permissions(), 0.2)
        if getattr(self, '_resume_scanner_needed', False):
            self._resume_scanner_needed = False
            if self.is_seller_mode and self.sm.current == 'scanner':
                Clock.schedule_once(lambda dt: self._start_scanner_camera(), 0.25)
        return True

    def on_stop(self):
        self._stop_scanner_camera()
        self._stop_auto_refresh()
        if self._heartbeat_event:
            self._heartbeat_event.cancel()
            self._heartbeat_event = None
        if self._heartbeat_session is not None:
            try:
                self._heartbeat_session.close()
            except Exception:
                pass
            self._heartbeat_session = None

    def _deferred_start(self, dt):
        if getattr(self, '_deferred_started', False):
            return
        self._deferred_started = True
        status, days_left = self.check_license_validity()
        if status in ('EXPIRED', 'TAMPERED'):
            self.show_activation_dialog(trial_expired=True)
        elif status == 'TRIAL':
            self.show_activation_dialog(trial_expired=False, days_left=days_left)
        elif status == 'ACTIVATED':
            self.continue_trial(None)

    def continue_trial(self, dialog_ref):
        if dialog_ref:
            try:
                dialog_ref.dismiss()
            except Exception:
                pass
        self.activation_dialog_ref = None
        self._activation_trial_expired = False
        Clock.schedule_once(self._auto_login_check, 0.2)

    def request_android_permissions(self):
        if platform != 'android' or autoclass is None:
            return False
        try:
            from android.permissions import Permission, check_permission, request_permissions
            version_cls = autoclass('android.os.Build$VERSION')
            perms = [Permission.INTERNET, Permission.CAMERA]
            waiting_storage = False
            if version_cls.SDK_INT <= 32:
                perms.extend([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
                if not (
                    check_permission(Permission.READ_EXTERNAL_STORAGE)
                    and check_permission(Permission.WRITE_EXTERNAL_STORAGE)
                ):
                    waiting_storage = True
            request_permissions(perms, self._on_android_permissions_result)
            return waiting_storage
        except Exception:
            return False

    def _on_android_permissions_result(self, permissions, grants):
        Clock.schedule_once(lambda dt: self._on_permissions_main_thread(), 0.05)

    def _on_permissions_main_thread(self):
        if not getattr(self, '_deferred_started', False):
            self._deferred_start(0)
        else:
            self._recheck_license_after_permissions()

    def _recheck_license_after_permissions(self):
        act_dlg = getattr(self, 'activation_dialog_ref', None)
        if not act_dlg or not act_dlg.parent:
            return
        status, _ = self.check_license_validity()
        if status == 'ACTIVATED':
            self.notify('Licence activée restaurée.', 'success')
            self.continue_trial(act_dlg)

    def set_screen_keep_alive(self, active: bool):
        self.store.put('screen_config', keep_on=active)
        if platform == 'android' and PythonActivity is not None:
            from android.runnable import run_on_ui_thread

            @run_on_ui_thread
            def _update_flag(keep_on):
                try:
                    window = PythonActivity.mActivity.getWindow()
                    if keep_on:
                        window.addFlags(128)
                    else:
                        window.clearFlags(128)
                except Exception:
                    pass

            _update_flag(active)

    def play_sound(self, sound_type: str):
        if platform == 'android' and getattr(self, 'tone_gen', None):
            try:
                if sound_type == 'success':
                    self.tone_gen.startTone(24, 150)
                elif sound_type == 'error':
                    self.tone_gen.startTone(97, 300)
                elif sound_type == 'duplicate':
                    self.tone_gen.startTone(29, 150)
            except Exception:
                pass

    def get_device_id(self) -> str:
        if platform == 'android':
            try:
                act = PythonActivity.mActivity if PythonActivity is not None else None
                if act is None:
                    from jnius import autoclass as _jni_autoclass
                    act = _jni_autoclass('org.kivy.android.PythonActivity').mActivity
                    secure = _jni_autoclass('android.provider.Settings$Secure')
                else:
                    secure = autoclass('android.provider.Settings$Secure')
                resolver = act.getContentResolver()
                android_id = secure.getString(resolver, secure.ANDROID_ID)
                return str(android_id) if android_id else 'ANDROID_UNKNOWN'
            except Exception:
                return 'ANDROID_ERR_ID'
        if platform == 'win':
            return 'PC_DEBUG_ID_12345'
        return 'UNKNOWN_DEVICE_ID'

    def _get_hidden_sys_file(self) -> str:
        if platform == 'android' and autoclass is not None:
            try:
                env = autoclass('android.os.Environment')
                pub_dir = env.getExternalStoragePublicDirectory(env.DIRECTORY_DOCUMENTS).getAbsolutePath()
                return os.path.join(pub_dir, '.parcpro_mobile_sys.dat')
            except Exception:
                return os.path.join(self.user_data_dir, '.parcpro_mobile_sys.dat')
        return os.path.join(os.path.expanduser('~'), '.parcpro_mobile_sys.dat')

    def _get_persistent_paths(self) -> list:
        paths = []
        internal_path = os.path.join(self.user_data_dir, '.parcpro_mobile_sys.dat')
        paths.append(internal_path)
        ext_path = self._get_hidden_sys_file()
        if ext_path and os.path.abspath(ext_path) != os.path.abspath(internal_path):
            paths.append(ext_path)
        if platform == 'android':
            try:
                from jnius import autoclass as _jni_autoclass
                env = _jni_autoclass('android.os.Environment')
                dl_dir = env.getExternalStoragePublicDirectory(env.DIRECTORY_DOWNLOADS).getAbsolutePath()
                dl_path = os.path.join(dl_dir, '.parcpro_mobile_sys.dat')
                if not any(os.path.abspath(p) == os.path.abspath(dl_path) for p in paths):
                    paths.append(dl_path)
            except Exception:
                pass
        return paths

    def load_persistent_data(self) -> dict:
        merged = {'trial_start': None, 'attempts': 0, 'activ_key': ''}
        sources = []

        for path in self._get_persistent_paths():
            parsed = _read_json_dict(path)
            if parsed is not None:
                sources.append(parsed)

        prefs = _get_android_vault_prefs()
        if prefs is not None:
            try:
                raw_sp = prefs.getString('sys_data_json', '')
                if raw_sp:
                    parsed_sp = json.loads(str(raw_sp))
                    if isinstance(parsed_sp, dict):
                        sources.append(parsed_sp)
            except Exception:
                pass

        earliest_dt = None
        for src in sources:
            ts_raw = src.get('trial_start')
            if ts_raw:
                try:
                    dt_obj = datetime.strptime(str(ts_raw).strip()[:19], '%Y-%m-%d %H:%M:%S')
                    if earliest_dt is None or dt_obj < earliest_dt:
                        earliest_dt = dt_obj
                        merged['trial_start'] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    if not merged['trial_start']:
                        merged['trial_start'] = ts_raw
            try:
                att = int(src.get('attempts', 0) or 0)
                if att > merged['attempts']:
                    merged['attempts'] = att
            except Exception:
                pass
            if src.get('activ_key') and not merged['activ_key']:
                merged['activ_key'] = str(src['activ_key']).strip().lower()

        return merged

    def save_persistent_data(self, data: dict):
        merged_trial = data.get('trial_start')
        merged_attempts = int(data.get('attempts', 0) or 0)
        merged_key = str(data.get('activ_key', '') or '').strip().lower()

        existing_sources = []
        for path in self._get_persistent_paths():
            parsed = _read_json_dict(path)
            if parsed is not None:
                existing_sources.append(parsed)
        prefs = _get_android_vault_prefs()
        if prefs is not None:
            try:
                raw_sp = prefs.getString('sys_data_json', '')
                if raw_sp:
                    parsed_sp = json.loads(str(raw_sp))
                    if isinstance(parsed_sp, dict):
                        existing_sources.append(parsed_sp)
            except Exception:
                pass

        earliest_dt = None
        if merged_trial:
            try:
                earliest_dt = datetime.strptime(str(merged_trial).strip()[:19], '%Y-%m-%d %H:%M:%S')
                merged_trial = earliest_dt.strftime('%Y-%m-%d %H:%M:%S')
            except Exception:
                pass

        for src in existing_sources:
            ts_raw = src.get('trial_start')
            if ts_raw:
                try:
                    dt_obj = datetime.strptime(str(ts_raw).strip()[:19], '%Y-%m-%d %H:%M:%S')
                    if earliest_dt is None or dt_obj < earliest_dt:
                        earliest_dt = dt_obj
                        merged_trial = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    if not merged_trial:
                        merged_trial = ts_raw
            try:
                att = int(src.get('attempts', 0) or 0)
                if att > merged_attempts:
                    merged_attempts = att
            except Exception:
                pass
            if not merged_key and src.get('activ_key'):
                merged_key = str(src['activ_key']).strip().lower()

        payload = {
            'trial_start': merged_trial,
            'attempts': merged_attempts,
            'activ_key': merged_key,
        }
        for path in self._get_persistent_paths():
            try:
                if _read_json_dict(path) == payload:
                    continue
                _atomic_write_json(path, payload)
            except Exception:
                pass

        if prefs is not None:
            try:
                serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
                cur_sp = str(prefs.getString('sys_data_json', '') or '')
                if cur_sp != serialized:
                    editor = prefs.edit()
                    editor.putString('sys_data_json', serialized)
                    editor.commit()
            except Exception:
                pass

    def _compute_activation_key(self, device_id: str) -> str:
        return hashlib.sha256(f'magpro_mobile_v6_{device_id}_secure_key'.encode()).hexdigest().lower()

    def check_license_validity(self) -> tuple:
        try:
            device_id = self.get_device_id()
            expected_key = self._compute_activation_key(device_id)

            stored_key = ''
            if self.store and self.store.exists('license'):
                lic_obj = self.store.get('license')
                if isinstance(lic_obj, dict):
                    stored_key = str(lic_obj.get('activ_key', '') or '').strip().lower()

            p_data = self.load_persistent_data()
            backup_key = str(p_data.get('activ_key', '') or '').strip().lower()

            sp_key = ''
            prefs = _get_android_vault_prefs()
            if prefs is not None:
                try:
                    sp_key = str(prefs.getString('license_activ_key', '') or '').strip().lower()
                except Exception:
                    sp_key = ''

            if expected_key in (stored_key, backup_key, sp_key):
                if stored_key != expected_key and self.store:
                    self.store.put('license', activ_key=expected_key)
                missing_ext = any(
                    str((_read_json_dict(p) or {}).get('activ_key', '') or '').strip().lower() != expected_key
                    for p in self._get_persistent_paths()
                )
                if backup_key != expected_key or missing_ext:
                    p_data['activ_key'] = expected_key
                    self.save_persistent_data(p_data)
                if prefs is not None and sp_key != expected_key:
                    try:
                        editor = prefs.edit()
                        editor.putString('license_activ_key', expected_key)
                        editor.commit()
                    except Exception:
                        pass
                return 'ACTIVATED', 0

            now = datetime.now()
            install_date_str = p_data.get('trial_start')
            if not install_date_str:
                install_date_str = now.strftime('%Y-%m-%d %H:%M:%S')
                p_data['trial_start'] = install_date_str
                self.save_persistent_data(p_data)
            try:
                install_date = datetime.strptime(install_date_str, '%Y-%m-%d %H:%M:%S')
            except Exception:
                install_date = now

            days_used = (now - install_date).days
            if days_used < 0:
                return 'TAMPERED', 0
            if days_used <= 7:
                return 'TRIAL', 7 - days_used
            return 'EXPIRED', 0
        except Exception:
            return 'EXPIRED', 0

    def validate_activation(self, key_input: str, dialog_ref):
        device_id = self.get_device_id()
        expected_key = self._compute_activation_key(device_id)
        if str(key_input or '').strip().lower() == expected_key:
            self.store.put('license', activ_key=expected_key)
            p_data = self.load_persistent_data()
            p_data['activ_key'] = expected_key
            self.save_persistent_data(p_data)
            prefs = _get_android_vault_prefs()
            if prefs is not None:
                try:
                    editor = prefs.edit()
                    editor.putString('license_activ_key', expected_key)
                    editor.commit()
                except Exception:
                    pass
            self.notify('Activation réussie ! Bienvenue.', 'success')
            if dialog_ref:
                try:
                    dialog_ref.dismiss()
                except Exception:
                    pass
            self.activation_dialog_ref = None
            self._activation_trial_expired = False
            self.continue_trial(None)
        else:
            self.notify('Clé invalide. Veuillez vérifier.', 'error')

    def copy_to_clipboard(self, text: str):
        Clipboard.copy(str(text))
        self.notify('Copié dans le presse-papiers', 'success')

    def show_activation_dialog(self, trial_expired: bool = True, days_left: int = 0):
        if getattr(self, 'activation_dialog_ref', None):
            try:
                self.activation_dialog_ref.dismiss()
            except Exception:
                pass
        self._activation_trial_expired = bool(trial_expired)
        device_id = self.get_device_id()

        wrapper = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            height=min(dp(560), Window.height * 0.84),
            padding=0,
        )
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(
            orientation='vertical',
            spacing=dp(11),
            size_hint_y=None,
            adaptive_height=True,
            padding=[0, dp(2), 0, dp(4)],
        )

        icon_name = 'shield-lock' if trial_expired else 'shield-check'
        icon_col = (0.82, 0.12, 0.12, 1) if trial_expired else (0.09, 0.44, 0.84, 1)
        badge_bg = (1, 0.92, 0.92, 1) if trial_expired else (0.90, 0.95, 1, 1)

        badge = self._ui_icon_pill(icon_name, badge_bg, icon_col, size_dp=66, radius=33, icon_size='34sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)

        if trial_expired:
            t_txt = "Période d'essai terminée"
            s_txt = "L'application est verrouillée.\nVeuillez saisir votre clé d'activation pour continuer."
            t_col = (0.80, 0.12, 0.12, 1)
        else:
            t_txt = f'Essai : {days_left} jour(s) restant(s)'
            s_txt = "Profitez de votre essai gratuit ou activez l'application dès maintenant."
            t_col = (0.09, 0.44, 0.84, 1)

        hdr_box = MDBoxLayout(orientation='vertical', spacing=dp(4), adaptive_height=True)
        hdr_box.add_widget(MDLabel(text=t_txt, halign='center', font_style='H6', bold=True, theme_text_color='Custom', text_color=t_col, adaptive_height=True))
        hdr_box.add_widget(MDLabel(text=s_txt, halign='center', font_style='Caption', theme_text_color='Secondary', adaptive_height=True))
        content.add_widget(hdr_box)

        id_card = MDCard(
            orientation='vertical',
            radius=[12],
            padding=[dp(12), dp(10)],
            md_bg_color=(0.95, 0.97, 1, 1),
            line_color=(0.82, 0.88, 0.96, 1),
            line_width=1,
            elevation=0,
            size_hint_y=None,
            adaptive_height=True,
            spacing=dp(4),
        )
        id_card.add_widget(MDLabel(text="ID de l'appareil :", halign='left', font_style='Caption', bold=True, theme_text_color='Secondary', adaptive_height=True))
        id_row = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(40))
        id_row.add_widget(MDTextField(text=device_id, readonly=True, font_size='15sp', mode='line', active_line=False, line_color_normal=(0, 0, 0, 0), size_hint_x=1, pos_hint={'center_y': 0.5}))
        id_row.add_widget(
            self._ui_icon_pill(
                'content-copy',
                (0.86, 0.92, 1, 1),
                (0.09, 0.44, 0.84, 1),
                on_release=lambda x: self.copy_to_clipboard(device_id),
                size_dp=38,
                icon_size='19sp',
            )
        )
        id_card.add_widget(id_row)
        content.add_widget(id_card)

        key_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(58),
            radius=[12],
            elevation=0,
            md_bg_color=(0.97, 0.98, 0.99, 1),
            line_color=(0.86, 0.88, 0.93, 1),
            line_width=1,
            padding=[dp(12), 0, dp(8), 0],
            spacing=dp(8),
        )
        self.field_key = NoMenuTextField(
            hint_text='Saisir la clé de licence',
            mode='line',
            line_color_normal=(0, 0, 0, 0),
            line_color_focus=(0, 0, 0, 0),
            size_hint_x=1,
            pos_hint={'center_y': 0.5},
        )
        key_card.add_widget(self.field_key)
        key_card.add_widget(
            self._ui_icon_pill(
                'content-paste',
                (0.91, 0.95, 1, 1),
                (0.09, 0.44, 0.84, 1),
                on_release=lambda x: setattr(self.field_key, 'text', Clipboard.paste()),
                size_dp=38,
                icon_size='19sp',
            )
        )
        content.add_widget(key_card)

        content.add_widget(
            self._ui_card_btn(
                "ACTIVER L'APPLICATION",
                (0.0, 0.62, 0.25, 1),
                icon='check-decagram',
                height=50,
                font_size='15sp',
                elevation=1,
                on_release=lambda x: self.validate_activation(self.field_key.text, self.activation_dialog_ref),
            )
        )

        class _OnlineActCard(MDCard):
            text = StringProperty("Demander l'activation en ligne")
            icon = StringProperty('earth')

            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.orientation = 'horizontal'
                self.size_hint = (1, None)
                self.height = dp(48)
                self.radius = [12]
                self.elevation = 0
                self.md_bg_color = (0.09, 0.44, 0.84, 1)
                self.ripple_behavior = True
                self.spacing = dp(8)
                self.padding = [dp(10), 0]

                self._ico = MDIcon(icon=self.icon, theme_text_color='Custom', text_color=(1, 1, 1, 1), font_size='20sp', size_hint_x=None, width=dp(22), pos_hint={'center_y': 0.5})
                self._lbl = MDLabel(text=self.text, bold=True, font_size='14sp', theme_text_color='Custom', text_color=(1, 1, 1, 1), adaptive_width=True, shorten=True, pos_hint={'center_y': 0.5})
                self.add_widget(MDBoxLayout())
                self.add_widget(self._ico)
                self.add_widget(self._lbl)
                self.add_widget(MDBoxLayout())
                self.bind(
                    text=lambda inst, val: setattr(self._lbl, 'text', val),
                    icon=lambda inst, val: setattr(self._ico, 'icon', val),
                    disabled=lambda inst, val: setattr(self, 'opacity', 0.65 if val else 1.0),
                )

        self.online_act_btn = _OnlineActCard(on_release=self.request_online_activation_mobile)
        content.add_widget(self.online_act_btn)

        if not trial_expired:
            content.add_widget(
                self._ui_card_btn(
                    "Continuer l'essai gratuit",
                    (0.92, 0.94, 0.97, 1),
                    text_color=(0.09, 0.44, 0.84, 1),
                    height=44,
                    font_size='13.5sp',
                    on_release=lambda x: self.continue_trial(self.activation_dialog_ref),
                )
            )

        scroll.add_widget(content)
        wrapper.add_widget(scroll)

        self.activation_dialog_ref = MDDialog(
            title='',
            type='custom',
            content_cls=wrapper,
            size_hint=(0.94, None),
            auto_dismiss=False,
            radius=[20, 20, 20, 20],
            buttons=[],
        )
        self._fit_dialog(self.activation_dialog_ref, top_pad=14, side_pad=14, bottom_pad=14, spacer_top=0)
        self.activation_dialog_ref.open()

    def request_online_activation_mobile(self, instance=None):
        if self.online_act_btn.disabled:
            return
        _, _, is_valid = _get_telegram_credentials()
        if not is_valid:
            self.notify("L'activation en ligne n'est pas configurée dans cette version.", 'error')
            return

        p_data = self.load_persistent_data()
        attempts = int(p_data.get('attempts', 0) or 0)
        if attempts >= 5:
            self.notify('Limite atteinte (5). Fonctionnalité bloquée.', 'error')
            self.online_act_btn.text = 'Bloqué définitivement'
            self.online_act_btn.icon = 'cancel'
            self.online_act_btn.disabled = True
            return

        self.online_act_btn.text = 'Vérification...'
        self.online_act_btn.icon = 'sync'
        self.online_act_btn.disabled = True
        threading.Thread(target=self._online_activation_worker_mobile, daemon=True).start()

    def _online_activation_worker_mobile(self):
        bot_token, master_admin_id, is_valid = _get_telegram_credentials()
        device_id = self.get_device_id()

        def _reset_btn(msg, msg_type='error'):
            self.notify(msg, msg_type)
            if hasattr(self, 'online_act_btn') and self.online_act_btn:
                self.online_act_btn.text = "Demander l'activation en ligne"
                self.online_act_btn.icon = 'earth'
                self.online_act_btn.disabled = False

        if not is_valid:
            Clock.schedule_once(lambda dt: _reset_btn("L'activation en ligne n'est pas configurée dans cette version."), 0)
            return

        try:
            requests.get('https://api.telegram.org', timeout=5)
        except Exception:
            Clock.schedule_once(lambda dt: _reset_btn('Pas de connexion Internet.'), 0)
            return

        def _set_sending(dt):
            if hasattr(self, 'online_act_btn') and self.online_act_btn:
                self.online_act_btn.text = 'Envoi de la demande...'
        Clock.schedule_once(_set_sending, 0)

        msg = (
            f"📱 *Demande d'activation - {APP_NAME}*\n\n"
            f"🏷 *Version :* `v{APP_VERSION}`\n"
            f"💻 *ID Appareil :* `{device_id}`"
        )
        reply_markup = {
            'inline_keyboard': [
                [{'text': '✅ Activer', 'callback_data': f'ACT_OK|PARC|{device_id}'}],
                [{'text': '❌ Refuser', 'callback_data': f'ACT_NO|PARC|{device_id}'}],
            ]
        }
        try:
            send_resp = requests.post(
                f'https://api.telegram.org/bot{bot_token}/sendMessage',
                json={'chat_id': master_admin_id, 'text': msg, 'parse_mode': 'Markdown', 'reply_markup': reply_markup},
                timeout=10,
            )
            send_json = send_resp.json() if send_resp.content else {}
            if send_resp.status_code != 200 or not send_json.get('ok'):
                err_desc = send_json.get('description') or f'HTTP {send_resp.status_code}'
                raise RuntimeError(err_desc)
        except Exception as exc:
            err_txt = str(exc)

            def _on_send_err(dt, e=err_txt):
                if '401' in e or 'Unauthorized' in e:
                    _reset_btn('❌ Token Telegram invalide.')
                elif 'chat not found' in e.lower() or '403' in e:
                    _reset_btn("❌ Démarrez d'abord le bot (/start) sur Telegram.")
                else:
                    _reset_btn(f"Échec d'envoi de la demande : {e}")
            Clock.schedule_once(_on_send_err, 0)
            return

        def _count_attempt(dt):
            p_cur = self.load_persistent_data()
            p_cur['attempts'] = int(p_cur.get('attempts', 0) or 0) + 1
            self.save_persistent_data(p_cur)
        Clock.schedule_once(_count_attempt, 0)

        def _set_waiting(dt):
            if hasattr(self, 'online_act_btn') and self.online_act_btn:
                self.online_act_btn.text = 'En attente de validation...'
        Clock.schedule_once(_set_waiting, 0)

        offset = None
        try:
            resp = requests.get(
                f'https://api.telegram.org/bot{bot_token}/getUpdates',
                params={'limit': 1, 'offset': -1},
                timeout=10,
            )
            if resp.status_code == 409:
                requests.get(f'https://api.telegram.org/bot{bot_token}/deleteWebhook', timeout=10)
            elif resp.status_code == 200:
                resp_json = resp.json()
                if resp_json.get('result'):
                    offset = resp_json['result'][-1]['update_id'] + 1
        except Exception:
            pass

        timeout_end = time.time() + 900
        expected_key = self._compute_activation_key(device_id)

        while time.time() < timeout_end:
            if not getattr(self, 'activation_dialog_ref', None):
                return
            try:
                params = {'timeout': 10, 'allowed_updates': ['message', 'callback_query']}
                if offset is not None:
                    params['offset'] = offset
                resp = requests.get(f'https://api.telegram.org/bot{bot_token}/getUpdates', params=params, timeout=15)
                if resp.status_code == 200:
                    updates = resp.json().get('result', [])
                    for result in updates:
                        offset = result['update_id'] + 1
                        if 'callback_query' in result:
                            cb = result['callback_query']
                            parts = cb.get('data', '').split('|')
                            cb_id = cb.get('id')
                            msg_id = cb.get('message', {}).get('message_id')
                            if len(parts) == 3 and parts[1] in ('PARC', 'VEND') and parts[2] == device_id:
                                if parts[0] == 'ACT_OK':
                                    try:
                                        requests.post(
                                            f'https://api.telegram.org/bot{bot_token}/answerCallbackQuery',
                                            json={'callback_query_id': cb_id, 'text': 'Application activée ✅'},
                                            timeout=10,
                                        )
                                        requests.post(
                                            f'https://api.telegram.org/bot{bot_token}/editMessageText',
                                            json={
                                                'chat_id': master_admin_id,
                                                'message_id': msg_id,
                                                'text': msg + '\n\n✅ *Statut : Activée avec succès*',
                                                'parse_mode': 'Markdown',
                                            },
                                            timeout=10,
                                        )
                                    except Exception:
                                        pass
                                    Clock.schedule_once(lambda dt: self._apply_online_activation_ui(expected_key), 0)
                                    return
                                if parts[0] == 'ACT_NO':
                                    try:
                                        requests.post(
                                            f'https://api.telegram.org/bot{bot_token}/answerCallbackQuery',
                                            json={'callback_query_id': cb_id, 'text': 'Demande refusée ❌'},
                                            timeout=10,
                                        )
                                        requests.post(
                                            f'https://api.telegram.org/bot{bot_token}/editMessageText',
                                            json={
                                                'chat_id': master_admin_id,
                                                'message_id': msg_id,
                                                'text': msg + '\n\n❌ *Statut : Demande refusée*',
                                                'parse_mode': 'Markdown',
                                            },
                                            timeout=10,
                                        )
                                    except Exception:
                                        pass
                                    Clock.schedule_once(lambda dt: _reset_btn("Demande refusée par l'administrateur."), 0)
                                    return
                        message = result.get('message', {})
                        txt = str(message.get('text', '')).strip().lower()
                        chat_id = str(message.get('chat', {}).get('id', '')).strip()
                        if chat_id == master_admin_id and txt == expected_key:
                            try:
                                requests.post(
                                    f'https://api.telegram.org/bot{bot_token}/sendMessage',
                                    json={
                                        'chat_id': master_admin_id,
                                        'text': (
                                            f"✅ *Application activée avec succès !*\n\n"
                                            f"📱 *Application :* {APP_NAME} (`v{APP_VERSION}`)\n"
                                            f"💻 *ID Appareil :* `{device_id}`"
                                        ),
                                        'parse_mode': 'Markdown',
                                    },
                                    timeout=10,
                                )
                            except Exception:
                                pass
                            Clock.schedule_once(lambda dt: self._apply_online_activation_ui(expected_key), 0)
                            return
                    if updates:
                        continue
            except Exception:
                pass
            time.sleep(1)

        Clock.schedule_once(lambda dt: _reset_btn("Délai d'attente expiré.", 'warning'), 0)

    def _apply_online_activation_ui(self, key: str):
        if hasattr(self, 'field_key'):
            self.field_key.text = key
        if hasattr(self, 'online_act_btn'):
            self.online_act_btn.text = 'Activé avec succès !'
            self.online_act_btn.icon = 'check-circle'
        self.validate_activation(key, getattr(self, 'activation_dialog_ref', None))

    def init_servers_config(self):
        if not self.store.exists('servers_config'):
            old_ip, old_ext, old_pin = '192.168.1.100', '', ''
            if self.store.exists('config'):
                cfg = self.store.get('config')
                old_ip = cfg.get('ip', '192.168.1.100')
                old_ext = cfg.get('ext_ip', '')
                old_pin = cfg.get('server_pin', '')
            self.store.put('servers_config', list=[{'name': 'Parc Principal', 'local_ip': old_ip, 'ext_ip': old_ext, 'pin': old_pin}], active_index=0)

    def apply_active_server(self):
        if not self.store.exists('servers_config'):
            self.init_servers_config()
        data = self.store.get('servers_config')
        servers = data.get('list', [])
        idx = data.get('active_index', 0)
        if not servers:
            return
        if idx >= len(servers):
            idx = 0
        active_srv = servers[idx]
        prev_base = self.api_base
        self.local_server_ip = active_srv.get('local_ip', '192.168.1.100')
        self.external_server_ip = active_srv.get('ext_ip', '')
        self.active_server_ip = self.local_server_ip
        self.store.put(
            'config',
            ip=self.local_server_ip,
            ext_ip=self.external_server_ip,
            seller_mode=self.is_seller_mode,
            server_pin=active_srv.get('pin', ''),
        )
        self._working_ping_url = None
        self._ping_generation = getattr(self, '_ping_generation', 0) + 1
        if prev_base != self.api_base:
            self._cards_cache = []
            self._tx_cache = []
            self._stats_cache = {}
            self._last_rendered_stats = None
            self._last_cards_prefetch_ts = 0.0

        self.park_name = active_srv.get('name', 'Parc Principal')
        store_vis = self.fix_text(self.park_name)
        if hasattr(self, 'lbl_current_magasin') and self.lbl_current_magasin:
            self.lbl_current_magasin.text = store_vis
        if hasattr(self, 'lbl_dash_park_name') and self.lbl_dash_park_name:
            self.lbl_dash_park_name.text = store_vis
        if hasattr(self, 'icon_chevron_magasin') and self.icon_chevron_magasin:
            self.icon_chevron_magasin.opacity = 0 if len(servers) <= 1 else 1
        if hasattr(self, 'btn_current_magasin') and self.btn_current_magasin:
            if self.is_seller_mode and len(servers) <= 1:
                self.btn_current_magasin.opacity = 0
                self.btn_current_magasin.height = 0
                self.btn_current_magasin.disabled = True
            else:
                self.btn_current_magasin.opacity = 1
                self.btn_current_magasin.height = dp(48)
                self.btn_current_magasin.disabled = False
        if self.status_bar_label and self.status_bar_bg:
            self.status_bar_label.text = 'Vérification du réseau...'
            self.status_bar_bg.md_bg_color = (0.72, 0.42, 0.0, 1)
            self.status_bar_bg.line_color = (0.58, 0.34, 0.0, 1)
            if self.status_bar_icon:
                self.status_bar_icon.icon = 'wifi-sync'
        if hasattr(self, 'login_status_icon'):
            self.login_status_icon.text_color = (0.95, 0.65, 0.1, 1)
        self.check_server_heartbeat(0)

    def check_server_heartbeat(self, dt):
        if getattr(self, '_heartbeat_in_flight', False):
            if (time.monotonic() - getattr(self, '_heartbeat_started_at', 0)) < 10.0:
                return
        threading.Thread(target=self._fast_heartbeat_worker, daemon=True).start()

    def _fast_heartbeat_worker(self):
        import concurrent.futures

        self._heartbeat_in_flight = True
        self._heartbeat_started_at = time.monotonic()
        gen = getattr(self, '_ping_generation', 0)
        try:
            ext_ip = str(self.external_server_ip).strip()
            loc_ip = str(self.local_server_ip).strip()
            clean_ext = ext_ip.replace('https://', '').replace('http://', '').strip('/')
            clean_loc = loc_ip.replace('http://', '').replace('https://', '').strip('/')
            headers = ApiClient.build_headers()

            session = self._heartbeat_session
            if session is None or getattr(self, '_heartbeat_session_gen', -1) != gen:
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass
                session = ApiClient.new_session()
                self._heartbeat_session = session
                self._heartbeat_session_gen = gen
                self._working_ping_url = None
                self._local_probe_counter = 0

            def _is_valid_ping(resp) -> bool:
                if resp.status_code != 200:
                    return False
                try:
                    j = resp.json()
                    return isinstance(j, dict) and (j.get('status') == 'ok' or 'app' in j)
                except Exception:
                    return False

            def _is_local_url(u: str) -> bool:
                return bool(clean_loc and clean_loc in u and not (clean_ext and clean_ext in u))

            is_online, pin_rejected, ping_ms, confirmed_ip = False, False, 0, loc_ip
            cached_url = getattr(self, '_working_ping_url', None)
            if cached_url:
                try:
                    t0 = time.perf_counter()
                    res = session.get(cached_url, headers=headers, timeout=2.0, verify=False)
                    if _is_valid_ping(res):
                        is_online = True
                        ping_ms = max(1, int((time.perf_counter() - t0) * 1000))
                        final_u = str(getattr(res, 'url', '') or cached_url)
                        self._working_ping_url = final_u
                        confirmed_ip = ext_ip if (clean_ext and clean_ext in final_u) else loc_ip
                    elif res.status_code == 403:
                        pin_rejected = True
                        self._working_ping_url = None
                    else:
                        self._working_ping_url = None
                except requests.exceptions.RequestException:
                    try:
                        session.close()
                    except Exception:
                        pass
                    session = ApiClient.new_session()
                    self._heartbeat_session = session
                    self._heartbeat_session_gen = gen
                    try:
                        t0 = time.perf_counter()
                        res = session.get(cached_url, headers=headers, timeout=1.5, verify=False)
                        if _is_valid_ping(res):
                            is_online = True
                            ping_ms = max(1, int((time.perf_counter() - t0) * 1000))
                            final_u = str(getattr(res, 'url', '') or cached_url)
                            self._working_ping_url = final_u
                            confirmed_ip = ext_ip if (clean_ext and clean_ext in final_u) else loc_ip
                        elif res.status_code == 403:
                            pin_rejected = True
                            self._working_ping_url = None
                        else:
                            self._working_ping_url = None
                    except Exception:
                        self._working_ping_url = None

            if is_online and confirmed_ip == ext_ip and clean_loc:
                cnt = getattr(self, '_local_probe_counter', 0) + 1
                self._local_probe_counter = cnt
                if cnt % 6 == 0:
                    for loc_url in ApiClient.candidate_urls(loc_ip, '', '/api/ping'):
                        try:
                            t0 = time.perf_counter()
                            r_loc = requests.get(loc_url, headers=headers, timeout=0.6, verify=False)
                            if _is_valid_ping(r_loc):
                                ping_ms = max(1, int((time.perf_counter() - t0) * 1000))
                                self._working_ping_url = str(getattr(r_loc, 'url', '') or loc_url)
                                confirmed_ip = loc_ip
                                break
                        except Exception:
                            continue

            if not is_online and gen == getattr(self, '_ping_generation', 0):
                urls_to_test = ApiClient.candidate_urls(loc_ip, ext_ip, '/api/ping')
                if urls_to_test:
                    def _probe(u):
                        try:
                            t0 = time.perf_counter()
                            r = requests.get(u, headers=headers, timeout=2.0, verify=False)
                            ok_ping = _is_valid_ping(r)
                            return u, r.status_code, ok_ping, str(getattr(r, 'url', '') or u), max(1, int((time.perf_counter() - t0) * 1000))
                        except Exception:
                            return u, None, False, u, 9999

                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(urls_to_test), 4)) as ex:
                        results = list(ex.map(_probe, urls_to_test))
                    if any(it[1] == 403 for it in results):
                        pin_rejected = True
                    ok_hits = [it for it in results if it[2]]
                    if ok_hits:
                        ok_hits.sort(key=lambda it: (0 if _is_local_url(it[3]) else 1, it[4]))
                        _, _, _, best_url, best_ms = ok_hits[0]
                        is_online = True
                        ping_ms = best_ms
                        self._working_ping_url = best_url
                        confirmed_ip = ext_ip if (clean_ext and clean_ext in best_url) else loc_ip

            if gen == getattr(self, '_ping_generation', 0):
                if not is_online and pin_rejected:
                    Clock.schedule_once(lambda dt: self.notify('Code PIN du serveur incorrect !', 'error'), 0)
                self._finalize_ping_ui(is_online, ping_ms, confirmed_ip)
        finally:
            self._heartbeat_in_flight = False

    @mainthread
    def _finalize_ping_ui(self, success: bool, ping_ms: int, confirmed_ip: str):
        self.is_server_reachable = success
        if success:
            self.last_ping = ping_ms
            self.active_server_ip = confirmed_ip
            if self.is_offline_mode:
                self.is_offline_mode = False
                net_lbl = 'Local' if self.active_server_ip == self.local_server_ip else 'Distant'
                self.notify(f'Connexion rétablie ({net_lbl})', 'success')
            if hasattr(self, 'login_status_icon'):
                self.login_status_icon.text_color = (0.1, 0.85, 0.35, 1)
            self._fetch_store_info()
            if not self.is_seller_mode and self.sm.current == 'dashboard':
                self._prefetch_cards_silent()
        else:
            if not self.is_offline_mode:
                self.is_offline_mode = True
            if hasattr(self, 'login_status_icon'):
                self.login_status_icon.text_color = (0.95, 0.25, 0.25, 1)
        if not self._notify_event:
            self._reset_notification_state(0)

    def _fetch_store_info(self):
        if not self.is_server_reachable:
            return

        def _on_ok(res):
            if isinstance(res, dict) and res.get('park_name'):
                self.park_name = res['park_name']
                vis = self.fix_text(self.park_name)
                if hasattr(self, 'lbl_dash_park_name'):
                    self.lbl_dash_park_name.text = vis

        self._api_request_async('GET', '/api/store_info', on_success=_on_ok)

    def notify(self, text: str, msg_type: str = 'info'):
        if threading.current_thread() is threading.main_thread():
            self._apply_notify_ui(str(text), msg_type)
        else:
            Clock.schedule_once(lambda dt, t=str(text), m=msg_type: self._apply_notify_ui(t, m), 0)

    def _sync_status_bar_fit(self, *args):
        bar = getattr(self, 'status_bar_bg', None)
        lbl = getattr(self, 'status_bar_label', None)
        ico = getattr(self, 'status_bar_icon', None)
        inner = getattr(self, '_status_inner_box', None)
        sp_l = getattr(self, '_status_spacer_l', None)
        sp_r = getattr(self, '_status_spacer_r', None)
        if not bar or not lbl or not ico or not inner or not sp_l or not sp_r or bar.width <= 0:
            return
        pad = list(getattr(bar, 'padding', None) or [dp(12), dp(6), dp(12), dp(6)])
        pad_x = (float(pad[0]) + float(pad[2])) if len(pad) >= 4 else (float(pad[0]) * 2.0)
        pad_y = (float(pad[1]) + float(pad[3])) if len(pad) >= 4 else (float(pad[1]) * 2.0)
        gap = float(getattr(inner, 'spacing', dp(8)) or 0)
        ico_w = float(ico.width or dp(18))
        max_lbl_w = max(dp(20), float(bar.width) - pad_x - ico_w - gap)

        cur_sp, min_sp = 12.0, 10.5
        lbl.shorten = False
        lbl.max_lines = 0
        lbl.text_size = (None, None)
        lbl.font_size = f'{cur_sp}sp'
        lbl.texture_update()
        nat_w, nat_h = lbl.texture_size
        while nat_w > max_lbl_w and cur_sp > min_sp:
            cur_sp = max(min_sp, cur_sp - 0.5)
            lbl.font_size = f'{cur_sp}sp'
            lbl.texture_update()
            nat_w, nat_h = lbl.texture_size

        if nat_w <= max_lbl_w:
            sp_l.size_hint_x = 1
            sp_r.size_hint_x = 1
            lbl.halign = 'center'
            lbl.text_size = (None, None)
            lbl.width = max(dp(1), float(nat_w))
            lbl.height = max(dp(22), float(nat_h))
            inner.width = ico_w + gap + lbl.width
            inner.height = max(float(ico.height or dp(18)), lbl.height)
            bar.height = max(dp(40), inner.height + pad_y + dp(2))
        else:
            sp_l.size_hint_x = 0
            sp_l.width = 0
            sp_r.size_hint_x = 0
            sp_r.width = 0
            lbl.halign = 'left'
            lbl.text_size = (max_lbl_w, None)
            lbl.texture_update()
            _, wrap_h = lbl.texture_size
            lbl.width = max_lbl_w
            lbl.height = max(dp(22), float(wrap_h))
            inner.width = ico_w + gap + max_lbl_w
            inner.height = max(float(ico.height or dp(18)), lbl.height)
            bar.height = max(dp(40), inner.height + pad_y + dp(4))

    def _apply_notify_ui(self, text: str, msg_type: str):
        if not self.status_bar_label or not self.status_bar_bg:
            return
        styles = {
            'success': ((0.05, 0.56, 0.26, 1), (0.04, 0.44, 0.20, 1), 'check-circle-outline'),
            'error': ((0.80, 0.12, 0.14, 1), (0.64, 0.08, 0.10, 1), 'alert-circle-outline'),
            'warning': ((0.88, 0.46, 0.02, 1), (0.72, 0.36, 0.0, 1), 'alert-outline'),
            'info': ((0.14, 0.36, 0.65, 1), (0.10, 0.28, 0.54, 1), 'information-outline'),
        }
        bg_c, line_c, ico_name = styles.get(msg_type, styles['info'])
        clean_text = re.sub(r'\s+', ' ', str(text or '')).strip()
        Animation.cancel_all(self.status_bar_bg)
        self.status_bar_label.markup = False
        self.status_bar_label.text = ar_visual(clean_text)
        if self.status_bar_icon:
            self.status_bar_icon.icon = ico_name
            self.status_bar_icon.text_color = (1, 1, 1, 1)
        self._sync_status_bar_fit()
        Animation(md_bg_color=bg_c, line_color=line_c, duration=0.18).start(self.status_bar_bg)
        if self._notify_event:
            self._notify_event.cancel()
        duration = 4.0 if len(clean_text) > 45 else 3.0
        self._notify_event = Clock.schedule_once(self._reset_notification_state, duration)

    def _reset_notification_state(self, dt):
        self._notify_event = None
        if not self.status_bar_label or not self.status_bar_bg:
            return
        self.status_bar_label.markup = True
        if self.is_server_reachable:
            is_ext = self.active_server_ip != self.local_server_ip
            green_lim = 180 if is_ext else 100
            orange_lim = 350 if is_ext else 250
            if self.last_ping < green_lim:
                bg_c, line_c = (0.05, 0.56, 0.26, 1), (0.04, 0.44, 0.20, 1)
            elif self.last_ping < orange_lim:
                bg_c, line_c = (0.85, 0.45, 0.0, 1), (0.70, 0.35, 0.0, 1)
            else:
                bg_c, line_c = (0.78, 0.12, 0.12, 1), (0.62, 0.08, 0.08, 1)
            net = 'Local' if not is_ext else 'Distant'
            self.status_bar_bg.md_bg_color = bg_c
            self.status_bar_bg.line_color = line_c
            self.status_bar_icon.icon = 'wifi'
            self.status_bar_icon.text_color = (1, 1, 1, 1)
            self.status_bar_label.text = f'Connecté ({net}) • [color=FFFFFF][b]{self.last_ping} ms[/b][/color]'
        else:
            self.status_bar_bg.md_bg_color = (0.14, 0.16, 0.20, 1)
            self.status_bar_bg.line_color = (0.24, 0.27, 0.33, 1)
            self.status_bar_icon.icon = 'wifi-off'
            self.status_bar_icon.text_color = (0.78, 0.82, 0.88, 1)
            self.status_bar_label.text = 'Hors ligne'
        self._sync_status_bar_fit()

    def _build_login_screen(self):
        screen = MDScreen(name='login')
        screen.md_bg_color = (0.93, 0.95, 0.99, 1)
        layout = MDFloatLayout()

        primary_blue = (0.05, 0.32, 0.76, 1)
        soft_border = (0.76, 0.85, 0.97, 1)

        top_banner = MDCard(size_hint=(1, 0.40), pos_hint={'top': 1}, radius=[0, 0, 34, 34], elevation=0, md_bg_color=primary_blue)
        layout.add_widget(top_banner)

        top_right = MDBoxLayout(orientation='horizontal', adaptive_size=True, spacing=dp(8), pos_hint={'top': 0.98, 'right': 0.97})
        status_pill = MDCard(size_hint=(None, None), size=(dp(36), dp(36)), radius=[18], elevation=0, md_bg_color=(1, 1, 1, 0.16), line_color=(1, 1, 1, 0.25), line_width=1, pos_hint={'center_y': 0.5})
        s_fl = MDFloatLayout()
        self.login_status_icon = MDIcon(icon='circle', font_size='18sp', size_hint=(None, None), size=(dp(20), dp(20)), halign='center', valign='middle', pos_hint={'center_x': 0.5, 'center_y': 0.5}, theme_text_color='Custom', text_color=(0.95, 0.65, 0.1, 1))
        s_fl.add_widget(self.login_status_icon)
        status_pill.add_widget(s_fl)
        top_right.add_widget(status_pill)
        top_right.add_widget(self._ui_icon_pill('cog-outline', (1, 1, 1, 0.18), (1, 1, 1, 1), on_release=lambda x: self.open_ip_settings(from_login=True), size_dp=38, radius=19, icon_size='21sp', border_color=(1, 1, 1, 0.28)))
        layout.add_widget(top_right)

        card_login = MDCard(
            orientation='vertical',
            size_hint=(0.88, None),
            adaptive_height=True,
            pos_hint={'center_x': 0.5, 'center_y': 0.50},
            padding=[dp(22), dp(20)],
            spacing=dp(11),
            radius=[24],
            elevation=4,
            md_bg_color=(1, 1, 1, 1),
            line_color=soft_border,
            line_width=1.2,
        )

        icon_badge = self._ui_icon_pill('qrcode-scan', (0.90, 0.95, 1, 1), primary_blue, size_dp=68, radius=34, icon_size='36sp', border_color=(0.72, 0.84, 0.98, 1))
        icon_badge.pos_hint = {'center_x': 0.5}
        card_login.add_widget(icon_badge)

        title_box = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(2))
        title_box.add_widget(MDLabel(text=APP_NAME, halign='center', font_style='H5', bold=True, adaptive_height=True, theme_text_color='Custom', text_color=(0.06, 0.14, 0.28, 1)))
        title_box.add_widget(MDLabel(text='Contrôle des Cartes & Statistiques', halign='center', font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.36, 0.46, 0.62, 1), adaptive_height=True))
        card_login.add_widget(title_box)

        self.btn_current_magasin = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(48),
            radius=[12],
            md_bg_color=(0.94, 0.97, 1, 1),
            line_color=(0.74, 0.85, 0.97, 1),
            line_width=1.1,
            padding=[dp(14), 0, dp(12), 0],
            spacing=dp(10),
            ripple_behavior=True,
            elevation=0,
            on_release=self.open_magasin_selector,
        )
        self.btn_current_magasin.add_widget(MDIcon(icon='store-marker-outline', theme_text_color='Custom', text_color=primary_blue, font_size='21sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
        self.lbl_current_magasin = MDLabel(text='Parc Principal', theme_text_color='Custom', text_color=(0.05, 0.28, 0.66, 1), bold=True, halign='center', valign='middle', font_name='ArabicFont', font_size='15sp', max_lines=1)
        self.btn_current_magasin.add_widget(self.lbl_current_magasin)
        self.icon_chevron_magasin = MDIcon(icon='chevron-down', theme_text_color='Custom', text_color=primary_blue, font_size='22sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5})
        self.btn_current_magasin.add_widget(self.icon_chevron_magasin)
        card_login.add_widget(self.btn_current_magasin)

        saved_user = self.store.get('last_login').get('username', 'ADMIN') if (self.store and self.store.exists('last_login')) else 'ADMIN'
        user_card = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(62), radius=[12], elevation=0, md_bg_color=(0.98, 0.99, 1, 1), line_color=soft_border, line_width=1.1, padding=[dp(14), dp(8), dp(12), dp(4)], spacing=dp(8))
        user_card.add_widget(MDIcon(icon='account-outline', theme_text_color='Custom', text_color=primary_blue, font_size='22sp', size_hint_x=None, width=dp(24), pos_hint={'center_y': 0.5}))
        self.username_field = SmartTextField(hint_text="Nom d'utilisateur", text=saved_user, mode='line', active_line=True, line_color_normal=(0.62, 0.70, 0.82, 0.75), line_color_focus=primary_blue, pos_hint={'center_y': 0.5})
        user_card.add_widget(self.username_field)
        card_login.add_widget(user_card)

        pass_card = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(62), radius=[12], elevation=0, md_bg_color=(0.98, 0.99, 1, 1), line_color=soft_border, line_width=1.1, padding=[dp(14), dp(8), dp(4), dp(4)], spacing=dp(8))
        pass_card.add_widget(MDIcon(icon='lock-outline', theme_text_color='Custom', text_color=primary_blue, font_size='22sp', size_hint_x=None, width=dp(24), pos_hint={'center_y': 0.5}))
        self.password_field = SmartTextField(hint_text='Mot de passe', password=True, mode='line', active_line=True, line_color_normal=(0.62, 0.70, 0.82, 0.75), line_color_focus=primary_blue, pos_hint={'center_y': 0.5})
        self.password_field.bind(on_text_validate=self.do_login)
        pass_card.add_widget(self.password_field)
        pass_card.add_widget(
            MDIconButton(
                icon='eye-off-outline',
                theme_text_color='Secondary',
                icon_size='20sp',
                pos_hint={'center_y': 0.5},
                on_release=lambda b: [
                    setattr(self.password_field, 'password', not self.password_field.password),
                    setattr(b, 'icon', 'eye-off-outline' if self.password_field.password else 'eye-outline'),
                ],
            )
        )
        card_login.add_widget(pass_card)

        card_login.add_widget(self._ui_card_btn('SE CONNECTER', primary_blue, icon='login', height=50, font_size='15sp', elevation=2, on_release=self.do_login))
        layout.add_widget(card_login)

        layout.add_widget(MDLabel(text=f'{APP_NAME} v{APP_VERSION} © {COPYRIGHT_YEAR}', halign='center', pos_hint={'center_x': 0.5, 'y': 0.02}, size_hint_y=None, height=dp(20), font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.32, 0.44, 0.62, 1)))
        screen.add_widget(layout)
        return screen

    def _auto_login_check(self, dt):
        if self.store.exists('credentials'):
            creds = self.store.get('credentials')
            u = creds.get('username', '')
            p = creds.get('password', '')
            self.username_field.set_raw_value(u)
            self.password_field.set_raw_value(p)
            if u:
                self.do_login(None)

    def do_login(self, x):
        if getattr(self, '_is_logging_in', False):
            return
        Window.release_all_keyboards()
        username = self.username_field.get_value().strip()
        password = self.password_field.get_value().strip()
        if not username:
            self._ui_info_dialog('Saisie requise', "Veuillez saisir votre nom d'utilisateur.", icon='account-alert-outline')
            return
        self._is_logging_in = True
        self.notify('Connexion en cours...', 'info')
        threading.Thread(target=self._threaded_login_worker, args=(username, password), daemon=True).start()

    def _threaded_login_worker(self, username: str, password: str):
        import concurrent.futures

        payload = {'username': username, 'password': password}
        urls = ApiClient.candidate_urls(self.local_server_ip, self.external_server_ip, '/api/login')
        pin = ''
        if self.store and self.store.exists('servers_config'):
            cfg = self.store.get('servers_config')
            idx = cfg.get('active_index', 0)
            srvs = cfg.get('list', [])
            if srvs and idx < len(srvs):
                pin = srvs[idx].get('pin', '')
        headers = ApiClient.build_headers(pin=pin, extra={'Connection': 'close'})
        clean_ext = str(self.external_server_ip or '').replace('https://', '').replace('http://', '').strip('/')
        res_json, http_status, win_ip = None, None, self.local_server_ip

        def _try_url(u):
            try:
                r = requests.post(u, json=payload, headers=headers, timeout=(2.0, 4.5), verify=False)
                data = r.json() if r.content else {}
                return u, r.status_code, data
            except Exception:
                return u, None, None

        for _retry in range(2):
            if urls:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(urls), 4)) as ex:
                    results = list(ex.map(_try_url, urls))
                for u, sc, data in results:
                    if sc == 200 and isinstance(data, dict):
                        res_json, http_status = data, sc
                        win_ip = self.external_server_ip if (clean_ext and clean_ext in u) else self.local_server_ip
                        break
                if res_json is None:
                    for u, sc, data in results:
                        if sc in (401, 403, 404) and data is not None:
                            res_json, http_status = data if isinstance(data, dict) else {}, sc
                            if sc == 403 and not res_json.get('message'):
                                res_json['message'] = 'Accès refusé : Code PIN serveur invalide.'
                            break
            if res_json is not None:
                break
            time.sleep(0.25)

        Clock.schedule_once(lambda dt: self._handle_login_result(res_json, http_status, win_ip, username, password), 0)

    def _handle_login_result(self, res, http_status, win_ip: str, username: str, password: str):
        self._is_logging_in = False
        if res is None:
            if self.store.exists('credentials'):
                creds = self.store.get('credentials')
                if username == creds.get('username') and password == creds.get('password'):
                    role = creds.get('role', 'Caissier')
                    self._complete_login(username, password, role)
                    self.notify('Connexion hors ligne (cache local)', 'warning')
                    return
            self._ui_info_dialog('Connexion impossible', f'Impossible de contacter le poste principal {SERVER_APP_NAME}.\nVérifiez votre connexion Wi-Fi ou les paramètres réseau.', icon='wifi-off')
            return

        if http_status == 200 and res.get('status') == 'success':
            self.active_server_ip = win_ip
            self.is_server_reachable = True
            u_obj = res.get('user', {})
            role = u_obj.get('role', 'Administrateur')
            real_user = u_obj.get('username', username)
            self._complete_login(real_user, password, role)
        else:
            msg = ServerProtocol.translate_server_error_fr(res.get('message', 'Identifiants incorrects.'))
            self._ui_info_dialog('Connexion refusée', msg, icon='account-alert-outline')

    def _reset_scanner_session(self):
        self._is_processing_scan = False
        self.session_scans = []
        self.session_deducted_total = Decimal('0')
        if hasattr(self, 'lbl_scan_count') and self.lbl_scan_count:
            self.lbl_scan_count.text = 'Passages : 0'
        if hasattr(self, 'lbl_scan_total') and self.lbl_scan_total:
            self.lbl_scan_total.text = f'Total déduit : 0 {CURRENCY_SYM}'
        if hasattr(self, 'scan_list_widget') and self.scan_list_widget:
            self.scan_list_widget.clear_widgets()

    @staticmethod
    def _today_midnight_bounds() -> tuple:
        now_dt = datetime.now()
        midnight_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight_dt.timestamp(), now_dt.strftime('%Y-%m-%d')

    def _scanner_history_scope(self) -> str:
        loc = str(self.local_server_ip or '').strip().lower()
        ext = str(self.external_server_ip or '').strip().lower()
        usr = str(self.current_user_name or '').strip().lower()
        return f'{loc}|{ext}|{usr}'

    def _is_entry_for_today(self, it: dict, midnight_ts: float, today_str: str, now_ts: float) -> bool:
        if not isinstance(it, dict):
            return False
        ts = float(it.get('ts', 0) or 0)
        if ts <= 0 or ts > (now_ts + 300.0):
            return False
        it_date = str(it.get('date', '') or '').strip()
        if it_date:
            return it_date == today_str
        return ts >= midnight_ts

    def _is_entry_in_scope(self, it: dict, cur_scope: str) -> bool:
        it_scope = str(it.get('scope', '') or '').strip().lower()
        if it_scope:
            return it_scope == cur_scope
        return (
            str(it.get('park', '')).strip().lower() == str(self.park_name or '').strip().lower()
            and str(it.get('user', '')).strip().lower() == str(self.current_user_name or '').strip().lower()
        )

    def _read_all_scanner_history_raw(self) -> list:
        all_items = []
        if self.scanner_history_store and self.scanner_history_store.exists('history'):
            raw = self.scanner_history_store.get('history').get('items', [])
            if isinstance(raw, list):
                all_items.extend(raw)

        if not all_items and self.cache_store and self.cache_store.exists('scanner_history'):
            legacy = self.cache_store.get('scanner_history').get('items', [])
            if isinstance(legacy, list):
                all_items.extend(legacy)

        if not all_items:
            prefs = _get_android_vault_prefs()
            if prefs is not None:
                try:
                    raw_sp = prefs.getString('scanner_history_json', '')
                    if raw_sp:
                        parsed = json.loads(str(raw_sp))
                        if isinstance(parsed, list):
                            all_items.extend(parsed)
                except Exception:
                    pass
        return all_items

    def _save_scanner_history(self):
        now = time.time()
        midnight_ts, today_str = self._today_midnight_bounds()
        cur_scope = self._scanner_history_scope()

        self.session_scans = [
            it for it in self.session_scans
            if self._is_entry_for_today(it, midnight_ts, today_str, now)
        ]

        other_items = []
        for it in self._read_all_scanner_history_raw():
            if not self._is_entry_for_today(it, midnight_ts, today_str, now):
                continue
            if self._is_entry_in_scope(it, cur_scope):
                continue
            other_items.append(it)

        combined = list(self.session_scans) + other_items
        combined.sort(key=lambda it: float(it.get('ts', 0) or 0), reverse=True)
        combined = combined[:2000]

        if self.scanner_history_store:
            self.scanner_history_store.put('history', items=combined)

        prefs = _get_android_vault_prefs()
        if prefs is not None:
            try:
                serialized = json.dumps(combined[:500], ensure_ascii=False)
                editor = prefs.edit()
                editor.putString('scanner_history_json', serialized)
                editor.commit()
            except Exception:
                pass

    def _load_scanner_history(self):
        self._reset_scanner_session()
        now = time.time()
        midnight_ts, today_str = self._today_midnight_bounds()
        cooldown_sec = getattr(self, 'same_card_cooldown', 5.0)
        cur_scope = self._scanner_history_scope()

        raw_items = self._read_all_scanner_history_raw()
        valid_all = []
        my_items = []
        seen_sigs = set()

        for it in raw_items:
            if not self._is_entry_for_today(it, midnight_ts, today_str, now):
                continue
            sig = (str(it.get('ts', '')), str(it.get('code', '')), str(it.get('scope', '')))
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            if 'date' not in it:
                it['date'] = today_str
            valid_all.append(it)
            if self._is_entry_in_scope(it, cur_scope):
                my_items.append(it)

        if self.scanner_history_store and (
            len(valid_all) != len(raw_items)
            or not self.scanner_history_store.exists('history')
        ):
            self.scanner_history_store.put('history', items=valid_all[:2000])

        my_items.sort(key=lambda it: float(it.get('ts', 0) or 0), reverse=True)
        self.session_scans = my_items

        total_dec = Decimal('0')
        cooldowns = getattr(self, '_card_cooldowns', {})
        for it in self.session_scans:
            if it.get('ok'):
                total_dec += FinancialEngine.to_decimal(it.get('deducted_val', 0))
                ts = float(it.get('ts', 0) or 0)
                code = str(it.get('code', '') or '').strip()
                if code and (now - ts) < cooldown_sec:
                    until = ts + cooldown_sec
                    if until > cooldowns.get(code, 0.0):
                        cooldowns[code] = until
        self._card_cooldowns = cooldowns
        self.session_deducted_total = total_dec

        if hasattr(self, 'lbl_scan_count') and self.lbl_scan_count:
            self.lbl_scan_count.text = f'Passages : {len(self.session_scans)}'
        if hasattr(self, 'lbl_scan_total') and self.lbl_scan_total:
            self.lbl_scan_total.text = f'Total déduit : {FinancialEngine.format_da(self.session_deducted_total)}'

        if hasattr(self, 'scan_list_widget') and self.scan_list_widget:
            for it in reversed(self.session_scans[:300]):
                self._prepend_session_scan_card(it, update_totals=False)

    def _complete_login(self, username: str, password: str, role: str):
        self.current_user_name = username
        self.current_user_role = role
        self.is_seller_mode = ServerProtocol.is_seller_role(role)
        self.store.put('credentials', username=username, password=password, role=role)
        self.store.put('last_login', username=username)
        cur_pin = self.store.get('config').get('server_pin', '') if self.store.exists('config') else ''
        self.store.put('config', ip=self.local_server_ip, ext_ip=self.external_server_ip, seller_mode=self.is_seller_mode, server_pin=cur_pin)

        if self.is_seller_mode:
            self._load_scanner_history()
            self.notify(f'Session Caissier : {username}', 'success')
            self.open_scanner_screen(auto_start=True)
        else:
            self._stop_scanner_camera()
            self.notify(f'Bienvenue {username} ({role})', 'success')
            self.sm.current = 'dashboard'
            self.filter_admin_stats('auj')
            self._prefetch_cards_silent()
            self._start_auto_refresh()

    def logout(self):
        def _do():
            if getattr(self, 'is_seller_mode', False) and self.session_scans:
                self._save_scanner_history()
            self._stop_scanner_camera()
            self._stop_auto_refresh()
            self._reset_scanner_session()
            if self.store.exists('credentials'):
                self.store.delete('credentials')
            self.password_field.set_raw_value('')
            self.sm.current = 'login'

        self._ui_confirm_dialog('Déconnexion', 'Voulez-vous vraiment vous déconnecter ?', confirm_text='DÉCONNECTER', icon='logout', on_confirm=_do, track_attr='_logout_dialog')

    def open_magasin_selector(self, instance=None):
        data = self.store.get('servers_config')
        servers = data.get('list', [])
        active_index = data.get('active_index', 0)
        if len(servers) <= 1:
            return

        content = MDBoxLayout(orientation='vertical', size_hint_y=None, height=min(dp(560), Window.height * 0.84), spacing=dp(8), padding=[0, dp(2), 0, 0])
        self.store_status_icons, self.store_status_labels, self.store_online_flags = {}, {}, {}

        def trigger_refresh(x=None):
            if getattr(self, 'is_refreshing_stores', False):
                return
            self.is_refreshing_stores = True
            if hasattr(self, 'btn_refresh_magasin'):
                self.btn_refresh_magasin.disabled = True
            for idx, lbl in self.store_status_labels.items():
                lbl.text = 'Vérif...'
                lbl.theme_text_color = 'Hint'
                if idx in self.store_status_icons:
                    self.store_status_icons[idx].icon = 'wifi-sync'
                    self.store_status_icons[idx].text_color = (0.5, 0.5, 0.5, 1)
            threading.Thread(target=self._check_stores_connection_bg, args=(servers,), daemon=True).start()

        header_tools = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(40), radius=[11], elevation=0, md_bg_color=(0.94, 0.97, 1, 1), line_color=(0.80, 0.88, 0.97, 1), line_width=1, padding=[dp(12), 0, dp(5), 0], spacing=dp(8))
        header_tools.add_widget(MDLabel(text="Actualiser l'état des serveurs", font_style='Caption', bold=True, theme_text_color='Secondary', pos_hint={'center_y': 0.5}))
        self.btn_refresh_magasin = self._ui_icon_pill('refresh', (0.86, 0.92, 1, 1), (0.09, 0.44, 0.84, 1), on_release=trigger_refresh, size_dp=32, radius=9, icon_size='18sp')
        header_tools.add_widget(self.btn_refresh_magasin)
        content.add_widget(header_tools)

        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        list_layout = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(7), padding=[dp(2), dp(2), dp(2), dp(4)])
        for original_idx, srv in sorted(enumerate(servers), key=lambda item: str(item[1].get('name', '')).lower()):
            is_active = original_idx == active_index
            card = MDCard(
                orientation='horizontal', padding=[dp(12), 0], spacing=dp(10), size_hint_y=None, height=dp(54), radius=[12], elevation=0,
                md_bg_color=(0.90, 0.95, 1, 1) if is_active else (0.985, 0.99, 1, 1),
                line_color=(0.09, 0.44, 0.84, 0.6) if is_active else (0.87, 0.89, 0.94, 1),
                line_width=1.3 if is_active else 1, ripple_behavior=True,
                on_release=lambda x, idx=original_idx: self._on_store_selected(idx),
            )
            pill = self._ui_icon_pill('wifi-sync', (0.92, 0.94, 0.97, 1), (0.5, 0.5, 0.5, 1), size_dp=34, radius=10, icon_size='19sp')
            self.store_status_icons[original_idx] = pill._ico
            self.store_online_flags[original_idx] = False
            card.add_widget(pill)
            card.add_widget(MDLabel(text=self.fix_text(srv.get('name', 'Inconnu')), font_name='ArabicFont', bold=True, font_style='Subtitle2', font_size='14.5sp', theme_text_color='Primary', size_hint_x=1, max_lines=1, shorten=True, pos_hint={'center_y': 0.5}))
            lbl_status = MDLabel(text='Vérif...', font_style='Caption', font_size='12sp', bold=True, theme_text_color='Hint', halign='right', size_hint_x=None, width=dp(74), pos_hint={'center_y': 0.5})
            self.store_status_labels[original_idx] = lbl_status
            card.add_widget(lbl_status)
            if is_active:
                card.add_widget(MDIcon(icon='check-circle', theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), font_size='20sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
            list_layout.add_widget(card)

        scroll.add_widget(list_layout)
        content.add_widget(scroll)
        content.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), height=44, on_release=lambda x: self.dialog_select_magasin.dismiss()))

        self.dialog_select_magasin = MDDialog(title='Choisir un parc / serveur', type='custom', content_cls=content, radius=[18, 18, 18, 18], buttons=[], size_hint=(0.95, None))
        self._fit_dialog(self.dialog_select_magasin, top_pad=14, side_pad=12, bottom_pad=12, spacer_top=4)
        self.dialog_select_magasin.open()
        trigger_refresh()

    def _check_stores_connection_bg(self, servers):
        self.total_stores_to_check = len(servers)
        self.verified_stores_count = 0
        for index, srv in enumerate(servers):
            threading.Thread(target=self._fast_ping_thread, args=(index, srv), daemon=True).start()
        Clock.schedule_once(lambda dt: setattr(self, 'is_refreshing_stores', False), 3.5)

    def _fast_ping_thread(self, index: int, srv: dict):
        urls = ApiClient.candidate_urls(srv.get('local_ip', ''), srv.get('ext_ip', ''), '/api/ping')
        hdrs = ApiClient.build_headers(pin=srv.get('pin', ''), extra={'Connection': 'close'})
        is_online = False
        for url in urls:
            try:
                res = requests.get(url, headers=hdrs, timeout=1.5, verify=False)
                if res.status_code == 200:
                    is_online = True
                    break
            except Exception:
                continue
        Clock.schedule_once(lambda dt: self._update_store_status_ui(index, is_online), 0)

    @mainthread
    def _update_store_status_ui(self, index: int, is_online: bool):
        self.verified_stores_count = getattr(self, 'verified_stores_count', 0) + 1
        if self.verified_stores_count >= getattr(self, 'total_stores_to_check', 0):
            self.is_refreshing_stores = False
            if hasattr(self, 'btn_refresh_magasin'):
                self.btn_refresh_magasin.disabled = False
        if not getattr(self, 'dialog_select_magasin', None) or not self.dialog_select_magasin.parent:
            return
        self.store_online_flags[index] = is_online
        icon_w = self.store_status_icons.get(index)
        lbl_w = self.store_status_labels.get(index)
        if icon_w and lbl_w:
            icon_w.theme_text_color = 'Custom'
            if is_online:
                icon_w.icon, icon_w.text_color = 'wifi', (0.04, 0.62, 0.25, 1)
                lbl_w.text, lbl_w.theme_text_color, lbl_w.text_color = 'En ligne', 'Custom', (0.04, 0.62, 0.25, 1)
            else:
                icon_w.icon, icon_w.text_color = 'wifi-off', (0.82, 0.14, 0.14, 1)
                lbl_w.text, lbl_w.theme_text_color = 'Hors ligne', 'Error'

    def _on_store_selected(self, index: int):
        data = self.store.get('servers_config')
        if getattr(self, 'dialog_select_magasin', None):
            self.dialog_select_magasin.dismiss()
        if index == data.get('active_index', 0):
            return
        is_online = self.store_online_flags.get(index, False)
        self.store.put('servers_config', list=data.get('list', []), active_index=index)
        self.apply_active_server()
        self.notify('Parc sélectionné avec succès' if is_online else 'Attention : parc hors ligne.', 'success' if is_online else 'warning')

    def open_ip_settings(self, instance=None, from_login: bool = False):
        if self.is_seller_mode and not from_login:
            return
        if getattr(self, 'dialog', None):
            try:
                self.dialog.dismiss()
            except Exception:
                pass
            self.dialog = None

        wrapper = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, height=min(dp(580), Window.height * 0.82), padding=[0, dp(2), 0, 0])
        scroll_view = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(orientation='vertical', spacing=dp(12), size_hint_y=None, adaptive_height=True, padding=[0, dp(2), dp(2), dp(6)])

        def _make_section_card():
            return MDCard(orientation='vertical', padding=dp(12), spacing=dp(8), size_hint_y=None, adaptive_height=True, radius=[14], elevation=0, md_bg_color=(0.97, 0.98, 0.99, 1), line_color=(0.88, 0.90, 0.94, 1), line_width=1)

        def _add_card_header(parent_card, icon_name: str, title_text: str):
            hdr = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, adaptive_height=True)
            hdr.add_widget(MDIcon(icon=icon_name, theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), font_size='19sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            hdr.add_widget(self._ui_wrap_label(title_text, font_style='Caption', bold=True, theme_color='Custom', text_color=(0.09, 0.44, 0.84, 1), min_h=20))
            parent_card.add_widget(hdr)

        def _add_action_row(parent_card, title_txt: str, sub_txt: str, icon_name: str, icon_col, bg_col, cb):
            row_card = MDCard(orientation='horizontal', padding=[dp(10), dp(8)], spacing=dp(10), size_hint_y=None, height=dp(58), radius=[11], elevation=0, md_bg_color=bg_col, line_color=(0.89, 0.91, 0.94, 1), line_width=1, ripple_behavior=True, on_release=cb)
            row_card.add_widget(self._ui_icon_pill(icon_name, (icon_col[0], icon_col[1], icon_col[2], 0.12), icon_col, size_dp=36, icon_size='20sp'))
            t_box = MDBoxLayout(orientation='vertical', size_hint_x=1, size_hint_y=None, adaptive_height=True, pos_hint={'center_y': 0.5}, spacing=dp(2))
            t_box.add_widget(self._ui_wrap_label(title_txt, font_style='Subtitle2', bold=True, theme_color='Primary', min_h=20))
            t_box.add_widget(self._ui_wrap_label(sub_txt, font_style='Caption', theme_color='Secondary', min_h=16))
            t_box.bind(height=lambda inst, val: setattr(row_card, 'height', max(dp(58), val + dp(16))))
            row_card.add_widget(t_box)
            row_card.add_widget(MDIcon(icon='chevron-right', theme_text_color='Hint', font_size='21sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
            parent_card.add_widget(row_card)

        def _add_checkbox_row(parent_card, label_txt: str, active_val: bool, cb, disabled_val: bool = False):
            row = MDBoxLayout(orientation='horizontal', size_hint_y=None, adaptive_height=True, padding=[dp(6), dp(2), 0, dp(2)], spacing=dp(8))
            lbl = self._ui_wrap_label(label_txt, font_style='Body2', theme_color='Primary', min_h=24)
            lbl.pos_hint = {'center_y': 0.5}
            chk = MDCheckbox(active=active_val, size_hint=(None, None), size=(dp(40), dp(40)), pos_hint={'center_y': 0.5}, disabled=disabled_val)
            chk.bind(active=cb)
            row.opacity = 0.48 if disabled_val else 1.0
            row.add_widget(lbl)
            row.add_widget(chk)
            parent_card.add_widget(row)

        status, days_left = self.check_license_validity()
        device_id = self.get_device_id()
        if status == 'ACTIVATED':
            activ_key = self._compute_activation_key(device_id)
            lic_card = MDCard(
                orientation='vertical',
                padding=dp(14),
                spacing=dp(6),
                size_hint_y=None,
                adaptive_height=True,
                md_bg_color=(0.93, 0.98, 0.94, 1),
                line_color=(0.72, 0.89, 0.76, 1),
                line_width=1.1,
                radius=[14],
                elevation=0,
                ripple_behavior=True,
                on_release=lambda inst: self.copy_to_clipboard(activ_key),
            )
            top_row = MDBoxLayout(orientation='horizontal', adaptive_height=True, spacing=dp(10))
            top_row.add_widget(MDIcon(icon='shield-check', theme_text_color='Custom', text_color=(0.04, 0.62, 0.24, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
            top_row.add_widget(self._ui_wrap_label('Licence Activée', font_style='Subtitle1', bold=True, theme_color='Custom', text_color=(0.04, 0.56, 0.22, 1), min_h=22))
            top_row.add_widget(MDIcon(icon='content-copy', theme_text_color='Custom', text_color=(0.04, 0.56, 0.22, 1), font_size='18sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            lic_card.add_widget(top_row)
            lic_card.add_widget(self._ui_wrap_label("Clé d'activation (appuyez pour copier) :", font_style='Caption', theme_color='Secondary', min_h=16))
            lic_card.add_widget(self._ui_wrap_label(activ_key, font_style='Caption', bold=True, theme_color='Primary', min_h=18, font_name='Roboto'))
            content.add_widget(lic_card)
        else:
            lic_card = MDCard(
                orientation='vertical',
                padding=dp(14),
                spacing=dp(6),
                size_hint_y=None,
                adaptive_height=True,
                md_bg_color=(1, 0.96, 0.90, 1),
                line_color=(0.94, 0.80, 0.62, 1),
                line_width=1.1,
                radius=[14],
                elevation=0,
                ripple_behavior=True,
                on_release=lambda inst: self.copy_to_clipboard(device_id),
            )
            top_row = MDBoxLayout(orientation='horizontal', adaptive_height=True, spacing=dp(10))
            top_row.add_widget(MDIcon(icon='shield-alert', theme_text_color='Custom', text_color=(0.88, 0.45, 0, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
            top_row.add_widget(self._ui_wrap_label(f'Essai gratuit : {days_left} jour(s) restant(s)', font_style='Subtitle1', bold=True, theme_color='Custom', text_color=(0.85, 0.42, 0, 1), min_h=22))
            top_row.add_widget(MDIcon(icon='content-copy', theme_text_color='Custom', text_color=(0.85, 0.42, 0, 1), font_size='18sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            lic_card.add_widget(top_row)
            lic_card.add_widget(self._ui_wrap_label("ID de l'appareil (appuyez pour copier) :", font_style='Caption', theme_color='Secondary', min_h=16))
            lic_card.add_widget(self._ui_wrap_label(device_id, font_style='Caption', bold=True, theme_color='Primary', min_h=18, font_name='Roboto'))
            lic_card.add_widget(
                self._ui_card_btn(
                    'ACTIVER MAINTENANT',
                    (0.09, 0.44, 0.84, 1),
                    icon='key-variant',
                    height=40,
                    radius=10,
                    font_size='12.5sp',
                    on_release=lambda x: [self.dialog.dismiss(), self.show_activation_dialog(trial_expired=False, days_left=days_left)],
                )
            )
            content.add_widget(lic_card)

        if not self.is_seller_mode:
            data = self.store.get('servers_config')
            servers = data.get('list', [])
            active_idx = data.get('active_index', 0)
            active_name = servers[active_idx].get('name', 'Parc Principal') if servers and active_idx < len(servers) else 'Aucun'
            store_card = _make_section_card()
            _add_card_header(store_card, 'store-cog', 'MES PARCS & SERVEURS')
            _add_action_row(store_card, 'Mes Parcs & Serveurs', f'Actif : {active_name}', 'store', (0.09, 0.44, 0.84, 1), (0.94, 0.97, 1, 1), lambda x: [self.dialog.dismiss(), self.open_stores_list_dialog(from_login=from_login)])
            if len(servers) > 1:
                _add_action_row(store_card, 'État Réseau Multi-Parcs', 'Vérifier la connexion de tous les parcs', 'server-network', (0.35, 0.20, 0.72, 1), (0.96, 0.94, 1, 1), lambda x: [self.dialog.dismiss(), self.open_multi_stores_status_dialog(from_login=from_login)])
            content.add_widget(store_card)

        if not from_login and not self.is_seller_mode:
            ded_card = _make_section_card()
            _add_card_header(ded_card, 'qrcode-scan', 'DÉDUCTION SUR MANÈGES')
            tariff_sub = (
                f'Mode Services (Variable) • {self.attraction_name}'
                if self.variable_amount_mode
                else f'-{FinancialEngine.format_da(self.deduct_amount)} • {self.attraction_name}'
            )
            _add_action_row(
                ded_card,
                'Tarif - Scan QR',
                tariff_sub,
                'ferris-wheel',
                (0.04, 0.58, 0.22, 1),
                (0.93, 0.99, 0.95, 1),
                lambda x: [self.dialog.dismiss(), self.open_deduction_settings_dialog(reopen_ip_settings=True)],
            )
            _add_checkbox_row(
                ded_card,
                'Déduction automatique dès le scan QR',
                self.auto_deduct_on_scan and not self.variable_amount_mode,
                lambda inst, val: self._toggle_deduct_flag('auto_deduct', val),
                disabled_val=self.variable_amount_mode,
            )
            content.add_widget(ded_card)

        disp_card = _make_section_card()
        _add_card_header(disp_card, 'cellphone-cog', 'AFFICHAGE & AUDIO')
        screen_keep_on = self.store.get('screen_config').get('keep_on', True) if self.store.exists('screen_config') else True
        _add_checkbox_row(disp_card, "Garder l'écran allumé en continu", screen_keep_on, lambda inst, val: self.set_screen_keep_alive(val))
        disp_card.add_widget(MDSeparator(height=dp(1), color=(0.9, 0.91, 0.94, 1)))
        _add_checkbox_row(disp_card, 'Activer le bip sonore au scan', self.scanner_sound_enabled, lambda inst, val: self._toggle_deduct_flag('sound', val))
        content.add_widget(disp_card)

        if not self.is_seller_mode:
            backup_card = _make_section_card()
            _add_card_header(backup_card, 'backup-restore', 'SAUVEGARDE & RESTAURATION')
            _add_action_row(backup_card, 'Sauvegarder les paramètres', 'Exporter la configuration (hors licence)', 'content-save-outline', (0.04, 0.58, 0.25, 1), (0.93, 0.99, 0.95, 1), lambda x: self.export_app_settings(from_login=from_login))
            _add_action_row(backup_card, 'Restaurer les paramètres', 'Importer depuis un fichier', 'restore', (0.09, 0.44, 0.84, 1), (0.94, 0.97, 1, 1), lambda x: self.import_app_settings(from_login=from_login))
            content.add_widget(backup_card)

        about_card = _make_section_card()
        _add_card_header(about_card, 'information-outline', 'À PROPOS')
        about_info = MDCard(
            orientation='vertical',
            padding=[dp(12), dp(10)],
            size_hint_y=None,
            adaptive_height=True,
            radius=[11],
            elevation=0,
            md_bg_color=(0.94, 0.97, 1, 1),
            line_color=(0.82, 0.89, 0.97, 1),
            line_width=1,
        )
        about_top = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint_y=None, height=dp(58))
        about_top.add_widget(self._ui_icon_pill('ferris-wheel', (0.05, 0.32, 0.76, 0.12), (0.05, 0.32, 0.76, 1), size_dp=38, icon_size='21sp'))
        about_txt_box = MDBoxLayout(orientation='vertical', size_hint_x=1, size_hint_y=None, adaptive_height=True, spacing=dp(2), pos_hint={'center_y': 0.5})
        about_txt_box.add_widget(self._ui_wrap_label(f'{APP_NAME} — Version {APP_VERSION}', font_style='Subtitle2', bold=True, theme_color='Primary', min_h=20))
        about_txt_box.add_widget(self._ui_wrap_label(f'Développé par : {DEVELOPER_NAME}', font_style='Caption', bold=True, theme_color='Custom', text_color=(0.05, 0.32, 0.76, 1), min_h=18))
        about_txt_box.add_widget(self._ui_wrap_label(f'© {COPYRIGHT_YEAR} {SERVER_APP_NAME} — Tous droits réservés.', font_style='Caption', theme_color='Secondary', min_h=16))
        about_txt_box.bind(height=lambda inst, val: setattr(about_top, 'height', max(dp(44), val)))
        about_top.add_widget(about_txt_box)
        about_info.add_widget(about_top)
        about_card.add_widget(about_info)
        content.add_widget(about_card)

        scroll_view.add_widget(content)
        wrapper.add_widget(scroll_view)
        wrapper.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), height=46, on_release=lambda x: self.dialog.dismiss()))

        self.dialog = MDDialog(title='Paramètres', type='custom', content_cls=wrapper, radius=[18, 18, 18, 18], buttons=[], size_hint=(0.96, None))
        self._fit_dialog(self.dialog)
        self.dialog.open()

    def _toggle_deduct_flag(self, field: str, val: bool):
        if field == 'auto_deduct':
            if self.is_seller_mode or self.variable_amount_mode:
                return
            self.auto_deduct_on_scan = bool(val)
        elif field == 'sound':
            self.scanner_sound_enabled = bool(val)
            self._sync_scanner_sound_ui()
        self.store.put(
            'deduction_config',
            amount=self.deduct_amount,
            attraction_name=self.attraction_name,
            auto_deduct=self.auto_deduct_on_scan,
            variable_mode=self.variable_amount_mode,
            sound=self.scanner_sound_enabled,
        )
        self._refresh_deduct_banner()

    def _sync_scanner_sound_ui(self):
        if hasattr(self, 'btn_scan_sound') and self.btn_scan_sound:
            self.btn_scan_sound._ico.icon = 'volume-high' if self.scanner_sound_enabled else 'volume-off'
            self.btn_scan_sound._ico.text_color = (1, 1, 1, 1) if self.scanner_sound_enabled else (0.75, 0.82, 0.94, 0.75)
            self.btn_scan_sound.md_bg_color = (1, 1, 1, 0.22) if self.scanner_sound_enabled else (1, 1, 1, 0.10)

    def open_stores_list_dialog(self, instance=None, from_login: bool = False):
        if self.is_seller_mode:
            return
        if getattr(self, 'stores_dialog', None):
            self.stores_dialog.dismiss()
        data = self.store.get('servers_config')
        servers = data.get('list', [])
        active_idx = data.get('active_index', 0)

        content = MDBoxLayout(orientation='vertical', spacing=dp(8), size_hint_y=None, height=min(dp(600), Window.height * 0.85), padding=[0, dp(2), 0, 0])
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        stores_layout = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(7), padding=[dp(2), dp(2), dp(2), dp(4)])
        self.mgr_status_icons, self.mgr_status_labels = {}, {}

        def _select_store(idx: int):
            if getattr(self, 'stores_dialog', None):
                self.stores_dialog.dismiss()
            cfg = self.store.get('servers_config')
            self.store.put('servers_config', list=cfg.get('list', []), active_index=idx)
            self.apply_active_server()
            self.notify('Parc actif mis à jour', 'success')

        for original_idx, srv in sorted(enumerate(servers), key=lambda item: str(item[1].get('name', '')).lower()):
            is_active = original_idx == active_idx
            card = MDCard(
                orientation='horizontal', size_hint_y=None, height=dp(54), padding=[dp(10), 0, dp(8), 0], spacing=dp(9), radius=[12],
                md_bg_color=(0.90, 0.97, 0.92, 1) if is_active else (0.985, 0.99, 1, 1),
                line_color=(0.04, 0.62, 0.25, 0.5) if is_active else (0.87, 0.89, 0.94, 1),
                line_width=1.2 if is_active else 1, elevation=0, ripple_behavior=True,
                on_release=lambda x, idx=original_idx: _select_store(idx),
            )
            pill = self._ui_icon_pill('wifi-sync', (0.92, 0.94, 0.97, 1), (0.5, 0.5, 0.5, 1), size_dp=34, radius=10, icon_size='19sp')
            self.mgr_status_icons[original_idx] = pill._ico
            card.add_widget(pill)
            card.add_widget(MDLabel(text=self.fix_text(srv.get('name', f'Parc {original_idx + 1}')), font_name='ArabicFont', bold=True, font_style='Subtitle2', font_size='14.5sp', theme_text_color='Primary', size_hint_x=1, max_lines=1, shorten=True, pos_hint={'center_y': 0.5}))
            lbl_stat = MDLabel(text='Vérif...', font_style='Caption', font_size='12sp', bold=True, theme_text_color='Hint', halign='right', size_hint_x=None, width=dp(68), pos_hint={'center_y': 0.5})
            self.mgr_status_labels[original_idx] = lbl_stat
            card.add_widget(lbl_stat)
            if is_active:
                card.add_widget(MDIcon(icon='check-circle', theme_text_color='Custom', text_color=(0.04, 0.62, 0.25, 1), font_size='20sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
            card.add_widget(self._ui_icon_pill('pencil-outline', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), on_release=lambda x, idx=original_idx: [self.stores_dialog.dismiss(), self.open_edit_server_dialog(idx, from_login=from_login)], size_dp=34, radius=10, icon_size='18sp'))
            stores_layout.add_widget(card)

        scroll.add_widget(stores_layout)
        content.add_widget(scroll)
        content.add_widget(self._ui_card_btn('Ajouter un parc / serveur', (0.09, 0.44, 0.84, 1), icon='plus-circle-outline', height=44, elevation=1, on_release=lambda x: [self.stores_dialog.dismiss(), self.open_edit_server_dialog(None, from_login=from_login)]))
        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(42))
        btns.add_widget(self._ui_card_btn('RETOUR', (0.92, 0.93, 0.95, 1), text_color=(0.09, 0.44, 0.84, 1), size_hint_x=0.5, height=42, on_release=lambda x: [self.stores_dialog.dismiss(), self.open_ip_settings(from_login=from_login)]))
        btns.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.5, height=42, on_release=lambda x: self.stores_dialog.dismiss()))
        content.add_widget(btns)

        self.stores_dialog = MDDialog(title='Mes Parcs & Serveurs', type='custom', content_cls=content, radius=[18, 18, 18, 18], buttons=[], size_hint=(0.95, None))
        self._fit_dialog(self.stores_dialog, top_pad=14, side_pad=12, bottom_pad=12, spacer_top=4)
        self.stores_dialog.open()

        def _ping_one(idx: int, srv: dict):
            urls = ApiClient.candidate_urls(srv.get('local_ip', ''), srv.get('ext_ip', ''), '/api/ping')
            hdrs = ApiClient.build_headers(pin=srv.get('pin', ''), extra={'Connection': 'close'})
            online = False
            for u in urls:
                try:
                    if requests.get(u, headers=hdrs, timeout=1.5, verify=False).status_code == 200:
                        online = True
                        break
                except Exception:
                    continue

            def _apply(dt):
                if not getattr(self, 'stores_dialog', None) or not self.stores_dialog.parent:
                    return
                ic, lb = self.mgr_status_icons.get(idx), self.mgr_status_labels.get(idx)
                if ic and lb:
                    ic.theme_text_color = 'Custom'
                    if online:
                        ic.icon, ic.text_color = 'wifi', (0.04, 0.62, 0.25, 1)
                        lb.text, lb.theme_text_color, lb.text_color = 'En ligne', 'Custom', (0.04, 0.62, 0.25, 1)
                    else:
                        ic.icon, ic.text_color = 'wifi-off', (0.82, 0.14, 0.14, 1)
                        lb.text, lb.theme_text_color = 'Hors ligne', 'Error'

            Clock.schedule_once(_apply, 0)

        for idx, srv in enumerate(servers):
            threading.Thread(target=_ping_one, args=(idx, srv), daemon=True).start()

    def open_edit_server_dialog(self, index, from_login: bool = False):
        if getattr(self, 'dialog_edit_srv', None):
            self.dialog_edit_srv.dismiss()
        is_new = index is None
        srv_name, srv_local, srv_ext, srv_pin = '', '192.168.1.100', '', ''
        if not is_new:
            servers = self.store.get('servers_config').get('list', [])
            srv = servers[index]
            srv_name = srv.get('name', '')
            srv_local = srv.get('local_ip', '192.168.1.100')
            srv_ext = srv.get('ext_ip', '')
            srv_pin = srv.get('pin', '')

        wrapper = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, height=min(dp(540), Window.height * 0.78), padding=[0, dp(2), 0, 0])
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, adaptive_height=True, padding=[0, dp(2), dp(2), dp(6)])

        card_id = self._ui_section_card((1, 1, 1, 1), (0.88, 0.90, 0.94, 1), 'store-outline', 'Identité du Parc')
        self.field_srv_name = SmartTextField(text=srv_name, hint_text='Nom du parc *', icon_right='store')
        card_id.add_widget(self.field_srv_name)
        content.add_widget(card_id)

        card_net = self._ui_section_card((0.96, 0.98, 1, 1), (0.82, 0.89, 0.97, 1), 'server-network', 'Connexion Réseau')
        self.field_srv_local = MDTextField(text=srv_local, hint_text='IP Locale', icon_right='router-wireless')
        self.field_srv_ext = MDTextField(text=srv_ext, hint_text='Lien Internet à distance', icon_right='web')
        card_net.add_widget(self.field_srv_local)
        card_net.add_widget(self.field_srv_ext)
        content.add_widget(card_net)

        initial_has_ext = bool(srv_ext.strip())
        self.pin_container = MDBoxLayout(orientation='vertical', size_hint_y=None, height=dp(116) if initial_has_ext else 0, opacity=1 if initial_has_ext else 0, disabled=not initial_has_ext)
        pin_card = self._ui_section_card((1, 0.97, 0.91, 1), (0.94, 0.82, 0.64, 1), 'shield-lock-outline', 'Sécurité Accès Externe', icon_color=(0.78, 0.45, 0.05, 1))
        self.field_srv_pin = MDTextField(text=srv_pin, hint_text='Code PIN du Serveur', password=True, icon_right='lock', size_hint_x=1, disabled=not initial_has_ext)
        pin_card.add_widget(self.field_srv_pin)
        if initial_has_ext:
            self.pin_container.add_widget(pin_card)
        content.add_widget(self.pin_container)

        scroll.add_widget(content)
        wrapper.add_widget(scroll)

        def _check_ext_ip(inst, text):
            has_ext = bool(text.strip())
            if has_ext:
                if pin_card.parent is None:
                    self.pin_container.add_widget(pin_card)
                self.pin_container.disabled = False
                self.field_srv_pin.disabled = False
                if self.pin_container.height == 0:
                    Animation.cancel_all(self.pin_container)
                    Animation(height=dp(116), opacity=1, d=0.2).start(self.pin_container)
            else:
                self.field_srv_pin.disabled = True
                self.pin_container.disabled = True
                self.field_srv_pin.text = ''
                if self.pin_container.height > 0:
                    Animation.cancel_all(self.pin_container)
                    anim = Animation(height=0, opacity=0, d=0.18)
                    anim.bind(on_complete=lambda *a: self.pin_container.remove_widget(pin_card) if (not self.field_srv_ext.text.strip() and pin_card.parent is self.pin_container) else None)
                    anim.start(self.pin_container)

        self.field_srv_ext.bind(text=_check_ext_ip)

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(48))
        btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.38 if not is_new else 0.40, on_release=lambda x: [self.dialog_edit_srv.dismiss(), self.open_stores_list_dialog(from_login=from_login)]))
        if not is_new:
            btns.add_widget(self._ui_icon_pill('trash-can-outline', (1, 0.92, 0.92, 1), (0.82, 0.12, 0.12, 1), on_release=lambda x: self.delete_server_config(index, from_login=from_login), border_color=(0.94, 0.74, 0.74, 1), size_dp=48, radius=12))
        btns.add_widget(self._ui_card_btn('ENREGISTRER', (0.0, 0.62, 0.25, 1), icon='check-circle-outline', size_hint_x=0.62 if not is_new else 0.60, elevation=1, on_release=lambda x: self.save_server_config(index, from_login=from_login)))
        wrapper.add_widget(btns)

        self.dialog_edit_srv = MDDialog(title='Nouveau Parc' if is_new else f'Modifier : {self.fix_text(srv_name)}', type='custom', content_cls=wrapper, size_hint=(0.94, None), radius=[18, 18, 18, 18], buttons=[])
        self._fit_dialog(self.dialog_edit_srv)
        self.dialog_edit_srv.open()

    def save_server_config(self, index, from_login: bool = False):
        name = self.field_srv_name.get_value().strip()
        local_ip = self.field_srv_local.text.strip()
        ext_ip = self.field_srv_ext.text.strip()
        pin = self.field_srv_pin.text.strip()
        if not name:
            self.notify('Le nom du parc est obligatoire', 'error')
            return
        if not local_ip and not ext_ip:
            self.notify('Veuillez saisir au moins une IP ou un lien', 'error')
            return
        new_srv = {'name': name, 'local_ip': local_ip, 'ext_ip': ext_ip, 'pin': pin}
        data = self.store.get('servers_config')
        servers = list(data.get('list', []))
        if index is None:
            servers.append(new_srv)
            idx_to_select = len(servers) - 1
        else:
            servers[index] = new_srv
            idx_to_select = data.get('active_index', 0)
        self.store.put('servers_config', list=servers, active_index=idx_to_select)
        self.apply_active_server()
        self.notify('Configuration sauvegardée', 'success')
        self.dialog_edit_srv.dismiss()
        self.open_stores_list_dialog(from_login=from_login)

    def delete_server_config(self, index: int, from_login: bool = False):
        data = self.store.get('servers_config')
        servers = list(data.get('list', []))
        active_idx = data.get('active_index', 0)
        if len(servers) <= 1:
            self.notify('Impossible de supprimer le seul parc', 'error')
            return
        del servers[index]
        if active_idx == index:
            active_idx = 0
        elif active_idx > index:
            active_idx -= 1
        self.store.put('servers_config', list=servers, active_index=active_idx)
        self.apply_active_server()
        self.notify('Parc supprimé', 'success')
        self.dialog_edit_srv.dismiss()
        self.open_stores_list_dialog(from_login=from_login)

    def open_multi_stores_status_dialog(self, instance=None, from_login: bool = False):
        import concurrent.futures
        if self.is_seller_mode:
            return
        if getattr(self, 'multi_status_dialog', None):
            try:
                self.multi_status_dialog.dismiss()
            except Exception:
                pass
        cfg = self.store.get('servers_config') if self.store.exists('servers_config') else {}
        servers_raw = cfg.get('list', [])
        active_idx = cfg.get('active_index', 0)
        valid_entries = sorted([(i, s) for i, s in enumerate(servers_raw) if isinstance(s, dict)], key=lambda item: (0 if item[0] == active_idx else 1, str(item[1].get('name', '')).lower()))
        self._multi_status_gen = getattr(self, '_multi_status_gen', 0) + 1
        status_refs = {}

        content = MDBoxLayout(orientation='vertical', spacing=dp(8), size_hint_y=None, height=min(dp(620), Window.height * 0.85), padding=[0, dp(2), 0, 0])
        top_hdr = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(36), spacing=dp(8))
        top_hdr.add_widget(MDLabel(text='État des Parcs', font_style='H6', bold=True, theme_text_color='Primary', valign='center'))
        btn_ref = self._ui_icon_pill('refresh', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), size_dp=34, radius=10, icon_size='19sp')
        top_hdr.add_widget(btn_ref)
        content.add_widget(top_hdr)

        kpi_row = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(44))
        card_on = MDCard(orientation='horizontal', size_hint_x=0.5, radius=[11], elevation=0, md_bg_color=(0.90, 0.98, 0.92, 1), line_color=(0.62, 0.86, 0.68, 1), line_width=1, padding=[dp(12), 0], spacing=dp(6))
        card_on.add_widget(MDLabel(text='CONNECTÉS :', halign='left', font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.04, 0.48, 0.18, 1), valign='middle'))
        lbl_on_cnt = MDLabel(text='0', halign='right', valign='middle', font_style='H6', bold=True, theme_text_color='Custom', text_color=(0.04, 0.58, 0.22, 1), size_hint_x=None, width=dp(34))
        card_on.add_widget(lbl_on_cnt)

        card_off = MDCard(orientation='horizontal', size_hint_x=0.5, radius=[11], elevation=0, md_bg_color=(1, 0.93, 0.93, 1), line_color=(0.94, 0.74, 0.74, 1), line_width=1, padding=[dp(12), 0], spacing=dp(6))
        card_off.add_widget(MDLabel(text='HORS LIGNE :', halign='left', font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.74, 0.12, 0.12, 1), valign='middle'))
        lbl_off_cnt = MDLabel(text='0', halign='right', valign='middle', font_style='H6', bold=True, theme_text_color='Custom', text_color=(0.82, 0.12, 0.12, 1), size_hint_x=None, width=dp(34))
        card_off.add_widget(lbl_off_cnt)
        kpi_row.add_widget(card_on)
        kpi_row.add_widget(card_off)
        content.add_widget(kpi_row)

        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        list_layout = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(6), padding=[dp(2), dp(2), dp(2), dp(4)])
        for orig_idx, srv in valid_entries:
            is_active = orig_idx == active_idx
            card = MDCard(orientation='horizontal', size_hint_y=None, height=dp(52), padding=[dp(10), 0], spacing=dp(9), radius=[12], elevation=0, md_bg_color=(0.92, 0.96, 1, 1) if is_active else (0.985, 0.99, 1, 1), line_color=(0.09, 0.44, 0.84, 0.55) if is_active else (0.87, 0.89, 0.94, 1), line_width=1.3 if is_active else 1)
            pill = self._ui_icon_pill('wifi-sync', (0.93, 0.94, 0.97, 1), (0.45, 0.48, 0.55, 1), size_dp=34, radius=10, icon_size='19sp')
            card.add_widget(pill)
            card.add_widget(MDLabel(text=self.fix_text(srv.get('name', f'Parc {orig_idx + 1}')), font_name='ArabicFont', bold=True, font_style='Subtitle2', theme_text_color='Primary', size_hint_x=1, max_lines=1, shorten=True, pos_hint={'center_y': 0.5}))
            lbl_st = MDLabel(text='Vérif...', font_style='Caption', font_size='11.5sp', bold=True, theme_text_color='Hint', halign='right', size_hint_x=None, width=dp(96), pos_hint={'center_y': 0.5})
            card.add_widget(lbl_st)
            status_refs[orig_idx] = {'pill': pill, 'lbl': lbl_st, 'state': None}
            list_layout.add_widget(card)
        scroll.add_widget(list_layout)
        content.add_widget(scroll)
        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(42))
        btns.add_widget(self._ui_card_btn('RETOUR', (0.92, 0.93, 0.95, 1), text_color=(0.09, 0.44, 0.84, 1), size_hint_x=0.5, height=42, on_release=lambda x: [self.multi_status_dialog.dismiss(), self.open_ip_settings(from_login=from_login)]))
        btns.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.5, height=42, on_release=lambda x: self.multi_status_dialog.dismiss()))
        content.add_widget(btns)

        self.multi_status_dialog = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.95, None), radius=[18, 18, 18, 18], buttons=[])
        self._fit_dialog(self.multi_status_dialog, top_pad=14, side_pad=12, bottom_pad=12, spacer_top=0)
        self.multi_status_dialog.open()

        def _update_counters():
            lbl_on_cnt.text = str(sum(1 for v in status_refs.values() if v['state'] is True))
            lbl_off_cnt.text = str(sum(1 for v in status_refs.values() if v['state'] is False))

        def _probe_all(x=None):
            self._multi_status_gen = getattr(self, '_multi_status_gen', 0) + 1
            cur_gen = self._multi_status_gen
            btn_ref.disabled = True
            lbl_on_cnt.text = '...'
            lbl_off_cnt.text = '...'
            for ref in status_refs.values():
                ref['state'] = None
                ref['pill']._ico.icon = 'wifi-sync'
                ref['pill']._ico.text_color = (0.45, 0.48, 0.55, 1)
                if getattr(ref['pill'], '_bg_color_instr', None):
                    ref['pill']._bg_color_instr.rgba = (0.93, 0.94, 0.97, 1)
                ref['lbl'].text = 'Vérif...'
                ref['lbl'].theme_text_color = 'Hint'

            def _probe_one(entry):
                o_idx, s_data = entry
                if cur_gen != self._multi_status_gen:
                    return
                hdrs = ApiClient.build_headers(pin=s_data.get('pin', ''), extra={'Connection': 'close'})
                urls = [(u, 'Local', 0) for u in ApiClient.candidate_urls(s_data.get('local_ip', ''), '', '/api/ping')] + [(u, 'Distant', 1) for u in ApiClient.candidate_urls('', s_data.get('ext_ip', ''), '/api/ping')]

                def _try_u(item):
                    u, ml, prio = item
                    try:
                        t0 = time.perf_counter()
                        if requests.get(u, headers=hdrs, timeout=1.5, verify=False).status_code == 200:
                            return prio, max(1, int((time.perf_counter() - t0) * 1000)), ml
                    except Exception:
                        pass
                    return None

                online, ms_val, mode_l = False, 0, ''
                if urls:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(urls), 4)) as sub_ex:
                        hits = [r for r in sub_ex.map(_try_u, urls) if r is not None]
                    if hits:
                        hits.sort(key=lambda h: (h[0], h[1]))
                        _, ms_val, mode_l = hits[0]
                        online = True

                def _ui(dt):
                    if cur_gen != self._multi_status_gen or not getattr(self, 'multi_status_dialog', None) or not self.multi_status_dialog.parent:
                        return
                    ref = status_refs.get(o_idx)
                    if not ref:
                        return
                    ref['state'] = online
                    if online:
                        ref['pill']._ico.icon, ref['pill']._ico.text_color = 'wifi', (0.04, 0.62, 0.25, 1)
                        if getattr(ref['pill'], '_bg_color_instr', None):
                            ref['pill']._bg_color_instr.rgba = (0.89, 0.98, 0.91, 1)
                        ref['lbl'].text, ref['lbl'].theme_text_color, ref['lbl'].text_color = f'{mode_l} • {ms_val} ms', 'Custom', (0.04, 0.58, 0.22, 1)
                    else:
                        ref['pill']._ico.icon, ref['pill']._ico.text_color = 'wifi-off', (0.82, 0.14, 0.14, 1)
                        if getattr(ref['pill'], '_bg_color_instr', None):
                            ref['pill']._bg_color_instr.rgba = (1, 0.92, 0.92, 1)
                        ref['lbl'].text, ref['lbl'].theme_text_color, ref['lbl'].text_color = 'Hors ligne', 'Custom', (0.82, 0.14, 0.14, 1)
                    _update_counters()

                Clock.schedule_once(_ui, 0)

            def _w():
                try:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max(1, len(valid_entries)), 4)) as ex:
                        list(ex.map(_probe_one, valid_entries))
                finally:
                    def _done(dt):
                        if cur_gen == self._multi_status_gen:
                            btn_ref.disabled = False
                            _update_counters()
                    Clock.schedule_once(_done, 0)

            threading.Thread(target=_w, daemon=True).start()

        btn_ref.bind(on_release=_probe_all)
        _probe_all()

    def _get_download_fallback_dir(self) -> str:
        if platform == 'android' and autoclass is not None:
            try:
                env = autoclass('android.os.Environment')
                dl = env.getExternalStoragePublicDirectory(env.DIRECTORY_DOWNLOADS).getAbsolutePath()
                os.makedirs(dl, exist_ok=True)
                probe = os.path.join(dl, '.parcpro_probe')
                with open(probe, 'w', encoding='utf-8') as f:
                    f.write('1')
                os.remove(probe)
                return dl
            except Exception:
                try:
                    if PythonActivity is not None:
                        env = autoclass('android.os.Environment')
                        ext_dl = PythonActivity.mActivity.getExternalFilesDir(env.DIRECTORY_DOWNLOADS)
                        if ext_dl is not None:
                            p = ext_dl.getAbsolutePath()
                            os.makedirs(p, exist_ok=True)
                            return p
                except Exception:
                    pass
                return self.user_data_dir
        dl = os.path.join(os.path.expanduser('~'), 'Downloads')
        os.makedirs(dl, exist_ok=True)
        return dl

    def _save_bytes_to_downloads(self, filename: str, raw_bytes: bytes, mime_type: str) -> tuple:
        if platform == 'android' and autoclass is not None and PythonActivity is not None:
            try:
                version_cls = autoclass('android.os.Build$VERSION')
                if version_cls.SDK_INT >= 29:
                    MediaStoreDownloads = autoclass('android.provider.MediaStore$Downloads')
                    MediaColumns = autoclass('android.provider.MediaStore$MediaColumns')
                    ContentValues = autoclass('android.content.ContentValues')
                    Environment = autoclass('android.os.Environment')
                    values = ContentValues()
                    values.put(MediaColumns.DISPLAY_NAME, str(filename))
                    values.put(MediaColumns.MIME_TYPE, str(mime_type))
                    values.put(MediaColumns.RELATIVE_PATH, str(Environment.DIRECTORY_DOWNLOADS))
                    resolver = PythonActivity.mActivity.getContentResolver()
                    uri = resolver.insert(MediaStoreDownloads.EXTERNAL_CONTENT_URI, values)
                    if uri is not None:
                        out_stream = resolver.openOutputStream(uri)
                        if out_stream is not None:
                            try:
                                for i in range(0, len(raw_bytes), 16384):
                                    out_stream.write(raw_bytes[i:i + 16384])
                                out_stream.flush()
                            finally:
                                out_stream.close()
                            return f'Download/{filename}', uri
            except Exception:
                pass
        out_dir = self._get_download_fallback_dir()
        out_path = os.path.join(out_dir, filename)
        with open(out_path, 'wb') as f:
            f.write(raw_bytes)
        return out_path, None

    def _share_or_open_exported_file(self, saved_path: str, saved_uri, mime_type: str, action: str = 'share'):
        if platform != 'android':
            try:
                if os.path.exists(saved_path):
                    if sys.platform.startswith('win'):
                        os.startfile(saved_path)
                    else:
                        import webbrowser
                        webbrowser.open(saved_path)
            except Exception as exc:
                self.notify(f'Erreur ouverture : {exc}', 'error')
            return
        try:
            from jnius import autoclass as _jni_ac, cast
            intent_cls = _jni_ac('android.content.Intent')
            str_cls = _jni_ac('java.lang.String')
            target_uri = saved_uri
            if target_uri is None:
                strict = _jni_ac('android.os.StrictMode')
                strict.setVmPolicy(_jni_ac('android.os.StrictMode$VmPolicy$Builder')().build())
                target_uri = _jni_ac('android.net.Uri').fromFile(_jni_ac('java.io.File')(saved_path))

            if action == 'view':
                intent = intent_cls(intent_cls.ACTION_VIEW)
                intent.setDataAndType(target_uri, mime_type)
                intent.addFlags(intent_cls.FLAG_GRANT_READ_URI_PERMISSION | intent_cls.FLAG_ACTIVITY_NEW_TASK)
                cast('android.app.Activity', PythonActivity.mActivity).startActivity(intent)
            else:
                intent = intent_cls(intent_cls.ACTION_SEND)
                intent.setType(mime_type)
                intent.putExtra(intent_cls.EXTRA_STREAM, cast('android.os.Parcelable', target_uri))
                intent.addFlags(intent_cls.FLAG_GRANT_READ_URI_PERMISSION)
                try:
                    clip_cls = _jni_ac('android.content.ClipData')
                    intent.setClipData(clip_cls.newRawUri(str_cls(''), target_uri))
                except Exception:
                    pass
                chooser = intent_cls.createChooser(intent, str_cls(f'Partager : {os.path.basename(saved_path)}'))
                chooser.addFlags(intent_cls.FLAG_GRANT_READ_URI_PERMISSION)
                cast('android.app.Activity', PythonActivity.mActivity).startActivity(chooser)
        except Exception as exc:
            self.notify(f'Erreur partage/ouverture : {exc}', 'error')

    def export_app_settings(self, from_login: bool = False):
        if self.is_seller_mode:
            return
        try:
            settings_data = {}
            for k in self._BACKUP_SETTINGS_KEYS:
                if k == 'license':
                    continue
                if self.store and self.store.exists(k):
                    val = self.store.get(k)
                    if isinstance(val, dict):
                        settings_data[k] = {sk: sv for sk, sv in val.items() if sk != 'activ_key'}

            payload = {
                'app': APP_NAME,
                'version': APP_VERSION,
                'exported_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'includes_license': False,
                'settings': settings_data,
            }
            raw_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode('utf-8')
            fname = f"ParcPro_Mobile_Config_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            saved_path, saved_uri = self._save_bytes_to_downloads(fname, raw_bytes, 'application/json')
            self.notify('Sauvegarde réussie', 'success')

            content = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(14), padding=[0, dp(4), 0, dp(2)])
            badge = self._ui_icon_pill('content-save-check-outline', (0.90, 0.98, 0.92, 1), (0.04, 0.62, 0.25, 1), size_dp=56, radius=28, icon_size='28sp')
            badge.pos_hint = {'center_x': 0.5}
            content.add_widget(badge)
            content.add_widget(MDLabel(text='Sauvegarde réussie', halign='center', font_style='H6', bold=True, theme_text_color='Custom', text_color=(0.04, 0.58, 0.22, 1), size_hint_y=None, height=dp(28)))
            content.add_widget(self._ui_wrap_label(f'Enregistrée dans :\n{saved_path}', font_style='Caption', halign='center', theme_color='Secondary', min_h=20))

            dlg_ref = {'dlg': None}
            btns = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(48))
            btns.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.42, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))
            btns.add_widget(self._ui_card_btn('PARTAGER', (0.0, 0.55, 0.62, 1), icon='share-variant', size_hint_x=0.58, elevation=1, on_release=lambda *a: self._share_or_open_exported_file(saved_path, saved_uri, 'application/json', action='share')))
            content.add_widget(btns)

            dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.88, None), radius=[20, 20, 20, 20], buttons=[])
            dlg_ref['dlg'] = dlg
            self._active_info_dialog = dlg
            self._fit_dialog(dlg, top_pad=14, side_pad=14, bottom_pad=12, spacer_top=0)
            dlg.open()
        except Exception as exc:
            self.notify(f'Erreur de sauvegarde : {exc}', 'error')

    def _list_backup_config_files(self) -> list:
        ignored_names = {
            'app_settings.json',
            'app_settings_vault.json',
            'cache_data.json',
            'scanner_history.json',
        }
        files_by_name = {}

        if platform == 'android' and autoclass is not None:
            try:
                version_cls = autoclass('android.os.Build$VERSION')
                if version_cls.SDK_INT >= 29 and PythonActivity is not None:
                    MediaStoreDownloads = autoclass('android.provider.MediaStore$Downloads')
                    MediaColumns = autoclass('android.provider.MediaStore$MediaColumns')
                    ContentUris = autoclass('android.content.ContentUris')
                    resolver = PythonActivity.mActivity.getContentResolver()
                    proj = ['_id', MediaColumns.DISPLAY_NAME, MediaColumns.SIZE, MediaColumns.DATE_MODIFIED]
                    cursor = resolver.query(
                        MediaStoreDownloads.EXTERNAL_CONTENT_URI,
                        proj,
                        None,
                        None,
                        f'{MediaColumns.DATE_MODIFIED} DESC',
                    )
                    if cursor is not None:
                        try:
                            idx_id = cursor.getColumnIndex('_id')
                            idx_name = cursor.getColumnIndex(MediaColumns.DISPLAY_NAME)
                            idx_size = cursor.getColumnIndex(MediaColumns.SIZE)
                            idx_date = cursor.getColumnIndex(MediaColumns.DATE_MODIFIED)
                            while cursor.moveToNext():
                                name = str(cursor.getString(idx_name) or '').strip()
                                low = name.lower()
                                if not low.endswith('.json') or low in ignored_names or name.startswith(('.', '~$', 'temp_', 'fallback_')):
                                    continue
                                row_id = cursor.getLong(idx_id)
                                uri_obj = ContentUris.withAppendedId(MediaStoreDownloads.EXTERNAL_CONTENT_URI, row_id)
                                sz = int(cursor.getLong(idx_size) or 0) if idx_size >= 0 else 0
                                mtime = float(cursor.getLong(idx_date) or 0) if idx_date >= 0 else 0.0
                                files_by_name[name] = {'name': name, 'path': f'Download/{name}', 'uri': uri_obj, 'mtime': mtime, 'size': sz}
                        finally:
                            cursor.close()
            except Exception:
                pass

        try:
            dl_dir = self._get_download_fallback_dir()
            if dl_dir and os.path.exists(dl_dir):
                for fn in os.listdir(dl_dir):
                    low = fn.lower()
                    if not low.endswith('.json') or low in ignored_names or fn.startswith(('.', '~$', 'temp_', 'fallback_')):
                        continue
                    fp = os.path.join(dl_dir, fn)
                    if not os.path.isfile(fp):
                        continue
                    if fn not in files_by_name:
                        files_by_name[fn] = {'name': fn, 'path': fp, 'uri': None, 'mtime': os.path.getmtime(fp), 'size': os.path.getsize(fp)}
        except Exception:
            pass

        items = list(files_by_name.values())
        items.sort(
            key=lambda it: (
                0 if it['name'].lower().startswith('parcpro_mobile_config_') else (1 if 'parcpro' in it['name'].lower() else 2),
                -it['mtime'],
            )
        )
        return items

    def import_app_settings(self, from_login: bool = False):
        if self.is_seller_mode:
            return
        if getattr(self, '_is_restoring_settings', False):
            return
        if getattr(self, 'filter_dialog', None):
            try:
                self.filter_dialog.dismiss()
            except Exception:
                pass
            self.filter_dialog = None

        backup_files = self._list_backup_config_files()

        def _fmt_size(sz: int) -> str:
            if sz < 1024:
                return f'{sz} o'
            if sz < 1024 * 1024:
                return f'{sz / 1024:.1f} Ko'
            return f'{sz / (1024 * 1024):.2f} Mo'

        content = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, height=min(dp(560), Window.height * 0.80), padding=[0, dp(2), 0, 0])
        dir_card = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(42), radius=[10], elevation=0, md_bg_color=(0.94, 0.97, 1, 1), line_color=(0.80, 0.88, 0.97, 1), line_width=1, padding=[dp(10), 0], spacing=dp(8))
        dir_card.add_widget(MDIcon(icon='folder-clock-outline', theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), font_size='20sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
        dir_card.add_widget(MDLabel(text=f'Dossier : Téléchargements ({len(backup_files)})', font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.08, 0.35, 0.72, 1), shorten=True, valign='middle', pos_hint={'center_y': 0.5}))
        content.add_widget(dir_card)

        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        lst = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(8), padding=[0, dp(2), dp(2), dp(4)])

        if not backup_files:
            empty_card = MDCard(orientation='vertical', size_hint=(1, None), height=dp(150), radius=[14], elevation=0, md_bg_color=(0.97, 0.98, 0.99, 1), line_color=(0.88, 0.90, 0.94, 1), line_width=1, padding=dp(16), spacing=dp(8))
            empty_card.add_widget(MDBoxLayout())
            empty_card.add_widget(MDIcon(icon='archive-off-outline', theme_text_color='Hint', font_size='38sp', halign='center', pos_hint={'center_x': 0.5}))
            empty_card.add_widget(MDLabel(text='Aucune sauvegarde trouvée dans Téléchargements.', halign='center', font_style='Subtitle2', bold=True, theme_text_color='Secondary', adaptive_height=True))
            empty_card.add_widget(MDBoxLayout())
            lst.add_widget(empty_card)
        else:
            for it in backup_files:
                disp_name = os.path.splitext(it['name'])[0]
                dt_str = datetime.fromtimestamp(it['mtime']).strftime('%d/%m/%Y %H:%M') if it['mtime'] > 0 else ''
                sub_txt = f"{dt_str}  •  {_fmt_size(it['size'])}" if dt_str else _fmt_size(it['size'])

                card = MDCard(
                    orientation='horizontal', size_hint=(1, None), height=dp(66), radius=[12], elevation=0,
                    md_bg_color=(1, 1, 1, 1), line_color=(0.88, 0.90, 0.94, 1), line_width=1,
                    padding=[dp(10), dp(8)], spacing=dp(10), ripple_behavior=True,
                    on_release=lambda x, f=it: self._select_backup_item_for_restore(f, from_login=from_login),
                )
                card.add_widget(self._ui_icon_pill('file-cog-outline', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), size_dp=42, radius=11, icon_size='22sp'))
                info = MDBoxLayout(orientation='vertical', size_hint_x=1, adaptive_height=True, spacing=dp(2), pos_hint={'center_y': 0.5})
                info.add_widget(MDLabel(text=disp_name, font_style='Subtitle2', bold=True, theme_text_color='Primary', shorten=True, shorten_from='center', adaptive_height=True))
                info.add_widget(MDLabel(text=sub_txt, font_style='Caption', theme_text_color='Secondary', adaptive_height=True))
                card.add_widget(info)
                card.add_widget(MDIcon(icon='restore', theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), font_size='21sp', size_hint=(None, None), size=(dp(24), dp(24)), pos_hint={'center_y': 0.5}))
                lst.add_widget(card)

        scroll.add_widget(lst)
        content.add_widget(scroll)

        def _open_other_picker(*_):
            if getattr(self, 'filter_dialog', None):
                try:
                    self.filter_dialog.dismiss()
                except Exception:
                    pass
                self.filter_dialog = None
            self._pick_backup_file_from_device(lambda b: self._parse_and_confirm_backup_bytes(b, from_login=from_login))

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(48))
        btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.36, font_size='12.5sp', on_release=lambda x: self.filter_dialog.dismiss() if getattr(self, 'filter_dialog', None) else None))
        btns.add_widget(self._ui_card_btn('AUTRE FICHIER', (0.09, 0.44, 0.84, 1), icon='folder-open-outline', size_hint_x=0.64, font_size='12.5sp', elevation=1, on_release=_open_other_picker))
        content.add_widget(btns)

        self.filter_dialog = MDDialog(title='Restaurer les paramètres', type='custom', content_cls=content, size_hint=(0.95, None), radius=[18, 18, 18, 18], buttons=[])
        self._fit_dialog(self.filter_dialog, top_pad=16, side_pad=14, bottom_pad=12, spacer_top=8)
        self.filter_dialog.open()
        Clock.schedule_once(lambda dt: setattr(scroll, 'scroll_y', 1.0), 0.05)

    def _read_android_uri_bytes(self, uri, act=None, max_bytes: int = 2 * 1024 * 1024):
        if platform != 'android' or uri is None:
            return None
        target_act = act if act is not None else (PythonActivity.mActivity if PythonActivity is not None else None)
        if target_act is None:
            return None
        resolver = target_act.getContentResolver()
        stream = resolver.openInputStream(uri)
        if stream is None:
            return None
        chunks = bytearray()
        buf = bytearray(16384)
        try:
            while True:
                n = stream.read(buf)
                if n == -1:
                    break
                if n > 0:
                    chunks.extend(buf[:n])
                    if len(chunks) > max_bytes:
                        break
        finally:
            try:
                stream.close()
            except Exception:
                pass
        return bytes(chunks)

    def _select_backup_item_for_restore(self, item: dict, from_login: bool = False):
        if getattr(self, 'filter_dialog', None):
            try:
                self.filter_dialog.dismiss()
            except Exception:
                pass
            self.filter_dialog = None

        filepath = item.get('path', '')
        uri = item.get('uri')

        def _read_worker():
            try:
                raw_bytes = None
                if filepath and os.path.isfile(filepath):
                    if os.path.getsize(filepath) > 2 * 1024 * 1024:
                        Clock.schedule_once(lambda dt: self.notify('Fichier de sauvegarde invalide.', 'error'), 0)
                        return
                    with open(filepath, 'rb') as fp:
                        raw_bytes = fp.read()
                elif uri is not None:
                    raw_bytes = self._read_android_uri_bytes(uri)
                if not raw_bytes:
                    Clock.schedule_once(lambda dt: self.notify('Fichier introuvable.', 'error'), 0)
                    return
                self._parse_and_confirm_backup_bytes(raw_bytes, from_login=from_login)
            except Exception as exc:
                Clock.schedule_once(lambda dt, e=exc: self.notify(f'Erreur lecture fichier : {e}', 'error'), 0)

        threading.Thread(target=_read_worker, daemon=True).start()

    def _parse_and_confirm_backup_bytes(self, raw_bytes: bytes, from_login: bool = False):
        def _parse_worker():
            try:
                if not raw_bytes or len(raw_bytes) > 2 * 1024 * 1024:
                    Clock.schedule_once(lambda dt: self.notify('Fichier de sauvegarde invalide.', 'error'), 0)
                    return
                parsed = json.loads(raw_bytes.decode('utf-8-sig'))
                if not isinstance(parsed, dict):
                    Clock.schedule_once(lambda dt: self.notify('Format de fichier invalide.', 'error'), 0)
                    return
                raw_settings = parsed['settings'] if isinstance(parsed.get('settings'), dict) else parsed
                clean_settings = {}
                for key in self._BACKUP_SETTINGS_KEYS:
                    if key == 'license':
                        continue
                    val = raw_settings.get(key)
                    if isinstance(val, dict):
                        clean_settings[key] = {k: v for k, v in val.items() if k != 'activ_key'}

                if not clean_settings:
                    Clock.schedule_once(lambda dt: self.notify('Aucun paramètre valide trouvé dans ce fichier.', 'error'), 0)
                    return

                def _show_confirm(dt):
                    self._ui_confirm_dialog(
                        title='Restauration des paramètres',
                        message='Voulez-vous restaurer les paramètres ?',
                        confirm_text='RESTAURER',
                        cancel_text='ANNULER',
                        icon='restore',
                        accent_color=(0.09, 0.44, 0.84, 1),
                        soft_bg=(0.94, 0.97, 1, 1),
                        on_confirm=lambda: Clock.schedule_once(lambda d2: self._apply_imported_settings(clean_settings, from_login=from_login), 0.12),
                    )

                Clock.schedule_once(_show_confirm, 0)
            except Exception:
                Clock.schedule_once(lambda dt: self.notify('Impossible de lire ce fichier.', 'error'), 0)

        threading.Thread(target=_parse_worker, daemon=True).start()

    def _apply_imported_settings(self, clean_settings: dict, from_login: bool = False):
        if getattr(self, '_is_restoring_settings', False):
            return
        self._is_restoring_settings = True

        if getattr(self, 'dialog', None):
            try:
                self.dialog.dismiss()
            except Exception:
                pass
            self.dialog = None

        loading_content = MDBoxLayout(orientation='vertical', spacing=dp(12), padding=[0, dp(4), 0, dp(4)], size_hint_y=None, adaptive_height=True)
        badge = self._ui_icon_pill('restore', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), size_dp=56, radius=28, icon_size='28sp')
        badge.pos_hint = {'center_x': 0.5}
        loading_content.add_widget(badge)
        loading_content.add_widget(MDLabel(text='Restauration des paramètres', halign='center', font_style='H6', bold=True, theme_text_color='Primary', size_hint_y=None, height=dp(28)))

        bar_card = MDCard(orientation='vertical', size_hint=(1, None), adaptive_height=True, radius=[12], elevation=0, md_bg_color=(0.96, 0.97, 0.99, 1), line_color=(0.86, 0.89, 0.94, 1), line_width=1, padding=[dp(12), dp(12)], spacing=dp(8))
        lbl_step = MDLabel(text='Restauration des paramètres...', theme_text_color='Primary', font_style='Caption', bold=True, halign='center', size_hint_y=None, height=dp(20))
        prog_bar = MDProgressBar(value=10, max=100, size_hint_y=None, height=dp(8), color=(0.09, 0.44, 0.84, 1), back_color=(0.86, 0.89, 0.94, 1))
        lbl_detail = MDLabel(text='10%', theme_text_color='Secondary', font_style='Caption', bold=True, halign='center', size_hint_y=None, height=dp(18))
        for w in (lbl_step, prog_bar, lbl_detail):
            bar_card.add_widget(w)
        loading_content.add_widget(bar_card)

        restore_dlg = MDDialog(title='', type='custom', content_cls=loading_content, auto_dismiss=False, size_hint=(0.90, None), radius=[20, 20, 20, 20], buttons=[])
        self._fit_dialog(restore_dlg, top_pad=16, side_pad=14, bottom_pad=14, spacer_top=0)

        def _set_progress(pct: float):
            def _ui(dt):
                lbl_detail.text = f'{int(pct)}%'
                Animation.cancel_all(prog_bar)
                Animation(value=pct, duration=0.14).start(prog_bar)
            Clock.schedule_once(_ui, 0)

        def _worker():
            try:
                _set_progress(30)
                time.sleep(0.12)
                _set_progress(60)
                store_lock = getattr(self.store, '_lock', None)
                if store_lock is not None:
                    with store_lock:
                        for key, val in clean_settings.items():
                            if key == 'license' or key not in self._BACKUP_SETTINGS_KEYS:
                                continue
                            if isinstance(val, dict):
                                self.store.store_put(key, dict(val))
                        self.store.store_sync()
                else:
                    for key, val in clean_settings.items():
                        if key == 'license' or key not in self._BACKUP_SETTINGS_KEYS:
                            continue
                        if isinstance(val, dict):
                            self.store.put(key, **val)
                _set_progress(85)
                time.sleep(0.10)

                def _apply_ui_step(dt):
                    try:
                        if self.store.exists('deduction_config'):
                            d = self.store.get('deduction_config')
                            raw_amt = d.get('amount', d.get('points', 100))
                            self.deduct_amount = max(1, int(float(raw_amt or 100)))
                            self.attraction_name = str(d.get('attraction_name', 'Manège Principal') or 'Manège Principal')
                            self.auto_deduct_on_scan = bool(d.get('auto_deduct', True))
                            self.variable_amount_mode = bool(d.get('variable_mode', False))
                            self.scanner_sound_enabled = bool(d.get('sound', True))
                            self._sync_scanner_sound_ui()

                        if self.store.exists('config'):
                            conf = self.store.get('config')
                            self.local_server_ip = conf.get('ip', '192.168.1.100')
                            self.external_server_ip = conf.get('ext_ip', '')
                            self.is_seller_mode = bool(conf.get('seller_mode', False))

                        if self.store.exists('screen_config'):
                            keep_on = bool(self.store.get('screen_config').get('keep_on', True))
                            if platform == 'android':
                                self.set_screen_keep_alive(keep_on)

                        if self.store.exists('credentials'):
                            creds = self.store.get('credentials')
                            saved_u = creds.get('username', '')
                            saved_p = creds.get('password', '')
                            if saved_u:
                                self.current_user_name = saved_u
                            if getattr(self, 'username_field', None):
                                self.username_field.set_raw_value(saved_u)
                            if getattr(self, 'password_field', None):
                                self.password_field.set_raw_value(saved_p)

                        self.apply_active_server()
                        self._refresh_deduct_banner()

                        lbl_detail.text = '100%'
                        Animation.cancel_all(prog_bar)
                        Animation(value=100, duration=0.14).start(prog_bar)

                        def _close_progress(dt2):
                            try:
                                restore_dlg.dismiss()
                            except Exception:
                                pass

                            def _reopen_settings(dt3):
                                self._is_restoring_settings = False
                                self.open_ip_settings(from_login=from_login)
                                self.notify('Paramètres restaurés avec succès', 'success')

                            Clock.schedule_once(_reopen_settings, 0.25)

                        Clock.schedule_once(_close_progress, 0.35)
                    except Exception as ui_exc:
                        self._is_restoring_settings = False
                        try:
                            restore_dlg.dismiss()
                        except Exception:
                            pass
                        self.notify(f'Erreur restauration : {ui_exc}', 'error')

                Clock.schedule_once(_apply_ui_step, 0.05)
            except Exception as exc:
                def _on_err(dt, e=exc):
                    self._is_restoring_settings = False
                    try:
                        restore_dlg.dismiss()
                    except Exception:
                        pass
                    self.notify(f'Erreur restauration : {e}', 'error')
                Clock.schedule_once(_on_err, 0)

        def _open_and_start(dt):
            restore_dlg.open()
            threading.Thread(target=_worker, daemon=True).start()

        Clock.schedule_once(_open_and_start, 0.18)

    def _pick_backup_file_from_device(self, on_loaded):
        if platform == 'android':
            try:
                from android import activity as android_activity
                from jnius import autoclass as _jni_ac

                Intent = _jni_ac('android.content.Intent')
                StringCls = _jni_ac('java.lang.String')
                act = PythonActivity.mActivity if PythonActivity is not None else _jni_ac('org.kivy.android.PythonActivity').mActivity
                if act is None:
                    self.notify('Activité Android indisponible.', 'error')
                    return

                req_id = 7403

                def _on_res(req_code, res_code, intent_data):
                    if req_code != req_id:
                        return
                    try:
                        android_activity.unbind(on_activity_result=_on_res)
                    except Exception:
                        pass
                    if res_code != -1 or intent_data is None:
                        return
                    uri = intent_data.getData()
                    if uri is None:
                        return

                    def _worker():
                        try:
                            raw_bytes = self._read_android_uri_bytes(uri, act=act)
                            if raw_bytes is None:
                                Clock.schedule_once(lambda dt: self.notify('Impossible de lire le fichier.', 'error'), 0)
                                return
                            Clock.schedule_once(lambda dt: on_loaded(raw_bytes), 0)
                        except Exception as ex:
                            Clock.schedule_once(lambda dt, e=ex: self.notify(f'Erreur lecture fichier : {e}', 'error'), 0)

                    threading.Thread(target=_worker, daemon=True).start()

                android_activity.bind(on_activity_result=_on_res)
                pick_intent = Intent(Intent.ACTION_GET_CONTENT)
                pick_intent.setType('*/*')
                pick_intent.addCategory(Intent.CATEGORY_OPENABLE)
                pick_intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                act.startActivityForResult(Intent.createChooser(pick_intent, StringCls('Choisir un fichier de sauvegarde')), req_id)
            except Exception as exc:
                self.notify(f'Erreur sélection fichier : {exc}', 'error')
            return

        if platform == 'win':
            def _win_pick_worker():
                com_init = False
                try:
                    import ctypes
                    from ctypes import wintypes

                    try:
                        hr = ctypes.windll.ole32.CoInitialize(None)
                        com_init = hr in (0, 1)
                    except Exception:
                        pass

                    class OPENFILENAMEW(ctypes.Structure):
                        _fields_ = [
                            ('lStructSize', wintypes.DWORD),
                            ('hwndOwner', wintypes.HWND),
                            ('hInstance', wintypes.HINSTANCE),
                            ('lpstrFilter', wintypes.LPCWSTR),
                            ('lpstrCustomFilter', wintypes.LPWSTR),
                            ('nMaxCustFilter', wintypes.DWORD),
                            ('nFilterIndex', wintypes.DWORD),
                            ('lpstrFile', wintypes.LPWSTR),
                            ('nMaxFile', wintypes.DWORD),
                            ('lpstrFileTitle', wintypes.LPWSTR),
                            ('nMaxFileTitle', wintypes.DWORD),
                            ('lpstrInitialDir', wintypes.LPCWSTR),
                            ('lpstrTitle', wintypes.LPCWSTR),
                            ('Flags', wintypes.DWORD),
                            ('nFileOffset', wintypes.WORD),
                            ('nFileExtension', wintypes.WORD),
                            ('lpstrDefExt', wintypes.LPCWSTR),
                            ('lCustData', wintypes.LPARAM),
                            ('lpfnHook', ctypes.c_void_p),
                            ('lpTemplateName', wintypes.LPCWSTR),
                            ('pvReserved', ctypes.c_void_p),
                            ('dwReserved', wintypes.DWORD),
                            ('FlagsEx', wintypes.DWORD),
                        ]

                    buf = ctypes.create_unicode_buffer(1024)
                    ofn = OPENFILENAMEW()
                    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
                    ofn.hwndOwner = None
                    ofn.lpstrFilter = 'Fichiers de sauvegarde (*.json)\x00*.json\x00Tous (*.*)\x00*.*\x00\x00'
                    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
                    ofn.nMaxFile = 1024
                    ofn.lpstrInitialDir = os.path.join(os.path.expanduser('~'), 'Downloads')
                    ofn.lpstrTitle = 'Choisir un fichier de sauvegarde'
                    ofn.Flags = 0x00001000 | 0x00000800 | 0x00000008
                    if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
                        chosen = buf.value
                        if chosen and os.path.exists(chosen):
                            with open(chosen, 'rb') as fp:
                                raw_bytes = fp.read()
                            Clock.schedule_once(lambda dt: on_loaded(raw_bytes), 0)
                except Exception as exc:
                    Clock.schedule_once(lambda dt, e=exc: self.notify(f'Erreur lecture fichier : {e}', 'error'), 0)
                finally:
                    if com_init:
                        try:
                            import ctypes
                            ctypes.windll.ole32.CoUninitialize()
                        except Exception:
                            pass

            threading.Thread(target=_win_pick_worker, daemon=True).start()
            return

        from kivy.uix.filechooser import FileChooserIconView
        fc_box = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, height=min(dp(440), Window.height * 0.72))
        start_dir = os.path.join(os.path.expanduser('~'), 'Downloads')
        if not os.path.isdir(start_dir):
            start_dir = os.path.expanduser('~')
        fc = FileChooserIconView(path=start_dir, filters=['*.json'])
        fc_box.add_widget(fc)
        fc_dlg_ref = {'dlg': None}

        def _confirm_fc(*_):
            if fc.selection:
                chosen = fc.selection[0]
                if fc_dlg_ref['dlg']:
                    fc_dlg_ref['dlg'].dismiss()
                try:
                    with open(chosen, 'rb') as fp:
                        raw_bytes = fp.read()
                    on_loaded(raw_bytes)
                except Exception as exc:
                    self.notify(f'Erreur lecture fichier : {exc}', 'error')

        fc_btns = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(44))
        fc_btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.45, height=44, on_release=lambda *a: fc_dlg_ref['dlg'].dismiss() if fc_dlg_ref['dlg'] else None))
        fc_btns.add_widget(self._ui_card_btn('CHOISIR', (0.09, 0.44, 0.84, 1), icon='check', size_hint_x=0.55, height=44, on_release=_confirm_fc))
        fc_box.add_widget(fc_btns)
        fc_dlg = MDDialog(title='Choisir un fichier de sauvegarde', type='custom', content_cls=fc_box, size_hint=(0.94, None), radius=[18, 18, 18, 18], buttons=[])
        fc_dlg_ref['dlg'] = fc_dlg
        self.filter_dialog = fc_dlg
        self._fit_dialog(fc_dlg)
        fc_dlg.open()

    def _build_dashboard_screen(self):
        screen = MDScreen(name='dashboard')
        screen.md_bg_color = (0.91, 0.94, 0.98, 1)
        layout = MDBoxLayout(orientation='vertical')

        def _bind_auto_fit(lbl, base_sp: float, min_sp: float, align: str = 'left'):
            lbl.halign = align
            lbl.valign = 'middle'
            lbl.max_lines = 1
            lbl.shorten_from = 'right'

            def _fit(*_):
                w = float(lbl.width or 0)
                h = float(lbl.height or 0)
                if w <= 2:
                    return
                max_w = max(dp(10), w - dp(2))
                cur_sp = base_sp
                lbl.shorten = False
                lbl.text_size = (None, None)
                lbl.font_size = f'{cur_sp}sp'
                lbl.texture_update()
                nat_w = float(lbl.texture_size[0] or 0)
                while nat_w > max_w and cur_sp > min_sp:
                    cur_sp = max(min_sp, cur_sp - 0.5)
                    lbl.font_size = f'{cur_sp}sp'
                    lbl.texture_update()
                    nat_w = float(lbl.texture_size[0] or 0)
                lbl.shorten = nat_w > max_w
                lbl.text_size = (max_w, h if h > 0 else None)

            lbl.bind(width=_fit, height=_fit, text=_fit)
            Clock.schedule_once(_fit, 0)

        toolbar = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            height=dp(110),
            radius=[0, 0, 20, 20],
            elevation=3,
            md_bg_color=(0.05, 0.32, 0.76, 1),
            padding=[dp(12), dp(8), dp(12), dp(10)],
            spacing=dp(8),
        )
        top_row = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(44), spacing=dp(8))
        top_row.add_widget(MDIcon(icon='chart-areaspline', theme_text_color='Custom', text_color=(1, 1, 1, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
        self.lbl_dash_park_name = MDLabel(
            text=self.fix_text(self.park_name),
            font_name='ArabicFont',
            bold=True,
            font_size='14.5sp',
            theme_text_color='Custom',
            text_color=(1, 1, 1, 1),
            valign='middle',
            max_lines=2,
            pos_hint={'center_y': 0.5},
        )
        self.lbl_dash_park_name.bind(width=lambda inst, w: setattr(inst, 'text_size', (max(1, w), None)))
        top_row.add_widget(self.lbl_dash_park_name)
        top_row.add_widget(self._ui_icon_pill('cog-outline', (1, 1, 1, 0.18), (1, 1, 1, 1), on_release=self.open_ip_settings, size_dp=38, radius=19, icon_size='20sp'))
        top_row.add_widget(self._ui_icon_pill('logout', (0.86, 0.16, 0.18, 1), (1, 1, 1, 1), on_release=lambda x: self.logout(), size_dp=38, radius=19, icon_size='20sp'))
        toolbar.add_widget(top_row)

        tabs_container, self.dash_period_btns = self._ui_period_tabs(self.filter_admin_stats, self.open_admin_date_picker)
        toolbar.add_widget(tabs_container)
        layout.add_widget(toolbar)

        scroll = MDScrollView(bar_width=dp(4), scroll_type=['bars', 'content'])
        body = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(11), padding=dp(12))

        self.lbl_dash_period = self._ui_wrap_label("Statistiques : Aujourd'hui", font_style='Subtitle2', halign='center', bold=True, theme_color='Primary', min_h=22)
        body.add_widget(self.lbl_dash_period)

        self.hero_caisse_card = MDCard(
            orientation='vertical',
            padding=[dp(14), dp(12), dp(14), dp(12)],
            spacing=dp(4),
            radius=[16],
            md_bg_color=(0.88, 0.98, 0.91, 1),
            line_color=(0.04, 0.58, 0.22, 0.35),
            line_width=1.2,
            elevation=0,
            size_hint_y=None,
            adaptive_height=True,
        )
        h_top = MDBoxLayout(orientation='horizontal', size_hint_y=None, height=dp(28), spacing=dp(8))
        h_top.add_widget(self._ui_icon_pill('cash-register', (1, 1, 1, 0.95), (0.04, 0.58, 0.22, 1), size_dp=28, radius=14, icon_size='17sp'))
        h_top.add_widget(self._ui_wrap_label('TOTAL EN CAISSE', font_style='Caption', bold=True, theme_color='Custom', text_color=(0.04, 0.44, 0.17, 1), min_h=24, font_size='13sp'))
        self.hero_caisse_card.add_widget(h_top)

        self.lbl_st_caisse = MDLabel(text=f'0 {CURRENCY_SYM}', font_style='H5', font_size='26sp', bold=True, halign='center', theme_text_color='Custom', text_color=(0.03, 0.50, 0.18, 1), size_hint_y=None, height=dp(38))
        _bind_auto_fit(self.lbl_st_caisse, 26.0, 14.0, align='center')
        self.hero_caisse_card.add_widget(self.lbl_st_caisse)
        body.add_widget(self.hero_caisse_card)

        grid = MDGridLayout(cols=2, spacing=dp(10), adaptive_height=True)

        def _kpi(icon, title, attr, bg, col):
            c = MDCard(
                orientation='vertical',
                padding=[dp(10), dp(9)],
                spacing=dp(4),
                radius=[15],
                md_bg_color=bg,
                line_color=(col[0], col[1], col[2], 0.30),
                line_width=1,
                elevation=0,
                size_hint_y=None,
                height=dp(96),
            )
            top = MDBoxLayout(orientation='horizontal', size_hint_y=None, height=dp(34), spacing=dp(6))
            top.add_widget(self._ui_icon_pill(icon, (1, 1, 1, 0.95), col, size_dp=26, radius=13, icon_size='15sp'))
            t_lbl = MDLabel(
                text=title,
                font_name='ArabicFont',
                font_size='12.5sp',
                bold=True,
                theme_text_color='Custom',
                text_color=(0.20, 0.24, 0.32, 1),
                valign='middle',
                max_lines=1,
            )
            _bind_auto_fit(t_lbl, 12.5, 8.0, align='left')
            top.add_widget(t_lbl)
            val = MDLabel(
                text='0',
                font_name='ArabicFont',
                halign='center',
                valign='middle',
                font_size='16.5sp',
                bold=True,
                theme_text_color='Custom',
                text_color=col,
                max_lines=1,
            )
            _bind_auto_fit(val, 16.5, 10.0, align='center')
            setattr(self, attr, val)
            c.add_widget(top)
            c.add_widget(val)
            return c

        grid.add_widget(_kpi('plus-circle-outline', 'Recharges', 'lbl_st_recharged', (0.91, 0.99, 0.93, 1), (0.04, 0.58, 0.22, 1)))
        grid.add_widget(_kpi('cash-refund', 'Remboursements', 'lbl_st_refunded', (1.0, 0.93, 0.93, 1), (0.82, 0.14, 0.14, 1)))
        grid.add_widget(_kpi('ferris-wheel', 'Consommations', 'lbl_st_deducted', (0.95, 0.92, 1.0, 1), (0.48, 0.14, 0.72, 1)))
        grid.add_widget(_kpi('database-check', 'Solde Actif', 'lbl_st_circulation', (0.92, 0.96, 1.0, 1), (0.09, 0.44, 0.84, 1)))
        grid.add_widget(_kpi('cash-minus', 'Retraits', 'lbl_st_removed', (1.0, 0.94, 0.94, 1), (0.82, 0.14, 0.14, 1)))
        grid.add_widget(_kpi('credit-card-multiple', 'Cartes', 'lbl_st_cards', (0.93, 0.97, 1.0, 1), (0.09, 0.44, 0.84, 1)))
        grid.add_widget(_kpi('tune-vertical', 'Ajustements', 'lbl_st_adjusted', (1.0, 0.96, 0.90, 1), (0.85, 0.42, 0.0, 1)))
        grid.add_widget(_kpi('counter', 'Opérations', 'lbl_st_ops', (0.94, 0.95, 0.98, 1), (0.25, 0.32, 0.44, 1)))
        body.add_widget(grid)

        act_row = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(48))
        act_row.add_widget(self._ui_card_btn('CARTES', (0.09, 0.44, 0.84, 1), icon='credit-card-outline', size_hint_x=0.50, height=48, font_size='13.5sp', elevation=1, on_release=lambda x: self.open_cards_list_dialog()))
        act_row.add_widget(self._ui_card_btn('HISTORIQUE', (0.45, 0.22, 0.72, 1), icon='history', size_hint_x=0.50, height=48, font_size='13.5sp', elevation=1, on_release=lambda x: self.open_transactions_dialog()))
        body.add_widget(act_row)

        self.dash_breakdown_box = MDBoxLayout(orientation='vertical', adaptive_height=True, spacing=dp(10))
        body.add_widget(self.dash_breakdown_box)

        scroll.add_widget(body)
        layout.add_widget(scroll)
        screen.add_widget(layout)
        if self._stats_cache:
            Clock.schedule_once(lambda dt: self._render_stats_data(self._stats_cache), 0.1)
        return screen

    def _start_auto_refresh(self):
        self._stop_auto_refresh()
        self._refresh_event = Clock.schedule_interval(lambda dt: self.fetch_admin_stats() if self.sm.current == 'dashboard' and self.is_server_reachable else None, 10)

    def _stop_auto_refresh(self):
        if self._refresh_event:
            self._refresh_event.cancel()
            self._refresh_event = None

    def open_admin_date_picker(self, instance):
        dp_dlg = MDDatePicker(mode='range')
        dp_dlg.bind(on_save=lambda inst, val, dr: self.filter_admin_stats('custom', dr[0], dr[-1]) if dr else self.filter_admin_stats('custom', val, val))
        dp_dlg.open()

    def filter_admin_stats(self, filter_type='auj', start_d=None, end_d=None):
        active_k, s_str, e_str, cal_lbl, period_desc = self._resolve_period_dates(filter_type, start_d, end_d)
        self._dash_period_key = active_k

        if getattr(self, 'dash_period_btns', None):
            self._activate_period_tab(self.dash_period_btns, active_k, cal_lbl)
        if getattr(self, 'lbl_dash_period', None):
            self.lbl_dash_period.text = f'Statistiques : {period_desc}'

        self.admin_start_date = s_str
        self.admin_end_date = e_str
        self._last_rendered_stats = None
        self.fetch_admin_stats()

    def fetch_admin_stats(self):
        if not self.is_server_reachable or self.is_seller_mode:
            return
        self._stats_gen += 1
        cur_gen = self._stats_gen
        path = f'/api/stats?start_date={self.admin_start_date}&end_date={self.admin_end_date}'

        def _ok(res):
            if cur_gen != self._stats_gen:
                return
            if isinstance(res, dict) and res.get('status') == 'success':
                st = res.get('period', {})
                self._stats_cache = st
                if self.cache_store:
                    self.cache_store.put('stats_cache', data=st)
                self._render_stats_data(st)

        self._api_request_async('GET', path, on_success=_ok)

    def _render_stats_data(self, st: dict):
        if not st or not hasattr(self, 'lbl_st_caisse'):
            return
        if st == self._last_rendered_stats:
            return
        self._last_rendered_stats = json.loads(json.dumps(st))

        recharged = FinancialEngine.to_decimal(st.get('total_recharged', 0))
        refunded = FinancialEngine.to_decimal(st.get('total_refunded', 0))
        removed = abs(FinancialEngine.to_decimal(st.get('total_removed', 0)))
        adjusted = FinancialEngine.to_decimal(st.get('total_adjusted', 0))
        total_caisse = FinancialEngine.to_decimal(st['total_caisse']) if 'total_caisse' in st else (recharged - removed + adjusted)

        is_pos_caisse = total_caisse >= 0
        self.hero_caisse_card.md_bg_color = (0.88, 0.98, 0.91, 1) if is_pos_caisse else (1.0, 0.93, 0.93, 1)
        self.hero_caisse_card.line_color = (0.04, 0.58, 0.22, 0.35) if is_pos_caisse else (0.82, 0.14, 0.14, 0.35)
        self.lbl_st_caisse.text_color = (0.03, 0.50, 0.18, 1) if is_pos_caisse else (0.82, 0.14, 0.14, 1)
        self.lbl_st_caisse.text = FinancialEngine.format_da(total_caisse)

        if hasattr(self, 'lbl_st_recharged') and self.lbl_st_recharged:
            self.lbl_st_recharged.text = FinancialEngine.format_da(recharged)
        if hasattr(self, 'lbl_st_refunded') and self.lbl_st_refunded:
            self.lbl_st_refunded.text = FinancialEngine.format_da(refunded)

        self.lbl_st_deducted.text = FinancialEngine.format_da(st.get('total_deducted_mobile', 0))
        self.lbl_st_circulation.text = FinancialEngine.format_da(st.get('active_circulation', 0))
        self.lbl_st_removed.text = FinancialEngine.format_da(removed)
        self.lbl_st_cards.text = f"{st.get('cards_with_balance', 0)} / {st.get('total_cards', 0)}"
        self.lbl_st_adjusted.text = f"{'+' if adjusted > 0 else ''}{FinancialEngine.format_da(adjusted)}"
        self.lbl_st_ops.text = str(st.get('operations_count', 0))

        self.dash_breakdown_box.clear_widgets()

        def _build_section(title: str, icon: str, color, rows_list: list, mode_type: str):
            card = MDCard(orientation='vertical', radius=[14], padding=[dp(12), dp(10)], spacing=dp(6), elevation=0, adaptive_height=True, md_bg_color=(1, 1, 1, 1), line_color=(0.86, 0.89, 0.94, 1), line_width=1)
            hdr = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, adaptive_height=True)
            hdr.add_widget(MDIcon(icon=icon, theme_text_color='Custom', text_color=color, font_size='19sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            hdr.add_widget(self._ui_wrap_label(title, font_style='Subtitle2', bold=True, theme_color='Custom', text_color=color, min_h=24, font_size='13sp'))
            card.add_widget(hdr)
            card.add_widget(MDSeparator(height=dp(1), color=(0.90, 0.91, 0.94, 1)))
            if not rows_list:
                card.add_widget(MDLabel(text='Aucune donnée sur cette période.', font_style='Caption', theme_text_color='Hint', halign='center', size_hint_y=None, height=dp(28)))
            else:
                for it in rows_list[:15]:
                    r = MDBoxLayout(orientation='horizontal', size_hint_y=None, height=dp(36), padding=[0, dp(3)], spacing=dp(8))
                    ops_n = int(it.get('ops_count', 0) or 0)
                    op_word = 'opération' if ops_n <= 1 else 'opérations'
                    if mode_type == 'attr':
                        left_t = f"{it.get('attraction_name', 'Manège')} • {ops_n} {op_word}"
                        right_t = FinancialEngine.format_da(it.get('amount_total', 0))
                    elif mode_type == 'op':
                        left_t = f"{it.get('operator_name', '-')} • {ops_n} {op_word}"
                        right_t = FinancialEngine.format_da(it.get('amount_total', 0))
                    else:
                        d_rech = FinancialEngine.to_decimal(it.get('recharged', 0))
                        d_ref = FinancialEngine.to_decimal(it.get('refunded', 0))
                        d_rem = abs(FinancialEngine.to_decimal(it.get('removed', 0)))
                        d_adj = FinancialEngine.to_decimal(it.get('adjusted', 0))
                        d_net = FinancialEngine.to_decimal(it['net_caisse']) if 'net_caisse' in it else (d_rech - d_rem + d_adj)
                        d_ded = abs(FinancialEngine.to_decimal(it.get('deducted', 0)))
                        left_t = f"{it.get('date', '')} • {ops_n} {op_word}"
                        if d_ref > 0:
                            right_t = f"Caisse {FinancialEngine.format_amount(d_net)} • Remb +{FinancialEngine.format_amount(d_ref)} / -{FinancialEngine.format_amount(d_ded)} {CURRENCY_SYM}"
                        else:
                            right_t = f"Caisse {FinancialEngine.format_amount(d_net)} / Conso -{FinancialEngine.format_amount(d_ded)} {CURRENCY_SYM}"

                    l_lbl = self._ui_wrap_label(
                        left_t,
                        font_style='Caption',
                        bold=True,
                        theme_color='Primary',
                        min_h=24,
                        font_size='12sp',
                        size_hint_x=1,
                    )
                    l_lbl.pos_hint = {'center_y': 0.5}
                    l_lbl.bind(height=lambda inst, h, row_ref=r: setattr(row_ref, 'height', max(dp(36), h + dp(8))))

                    r_lbl = MDLabel(
                        text=right_t,
                        font_name='ArabicFont',
                        font_size='11.5sp',
                        bold=True,
                        theme_text_color='Custom',
                        text_color=color,
                        halign='right',
                        valign='middle',
                        adaptive_width=True,
                        max_lines=1,
                        shorten=False,
                        pos_hint={'center_y': 0.5},
                    )

                    r.add_widget(l_lbl)
                    r.add_widget(r_lbl)
                    card.add_widget(r)
            return card

        self.dash_breakdown_box.add_widget(_build_section('Consommation par Manège', 'ferris-wheel', (0.48, 0.14, 0.72, 1), st.get('by_attraction', []), 'attr'))
        self.dash_breakdown_box.add_widget(_build_section('Encaissements Nets par Opérateur', 'account-cash', (0.04, 0.58, 0.22, 1), st.get('by_operator', []), 'op'))
        self.dash_breakdown_box.add_widget(_build_section('Résumé par Jour', 'calendar-text', (0.09, 0.44, 0.84, 1), st.get('by_day', []), 'day'))

    def _fetch_paginated_api_list(self, endpoint: str, query_params: dict, list_key: str, max_items: int = None, on_done=None, on_error=None):
        base = self.api_base
        if not base:
            if on_error:
                Clock.schedule_once(lambda dt: on_error('Serveur non configuré.'), 0)
            return
        headers = ApiClient.build_headers()
        encoded_base = '&'.join(f'{k}={urllib.parse.quote(str(v))}' for k, v in query_params.items() if v is not None)

        def _worker():
            sess = ApiClient.get_thread_session()
            all_items = []
            seen_ids = set()
            offset = 0
            page_limit = 500
            err_msg = None
            while True:
                if max_items is not None and len(all_items) >= max_items:
                    break
                cur_limit = min(page_limit, max_items - len(all_items)) if max_items is not None else page_limit
                sep = f'{encoded_base}&' if encoded_base else ''
                url = f'{base}{endpoint}?{sep}offset={offset}&limit={cur_limit}'
                try:
                    r = sess.get(url, headers=headers, timeout=(2.5, 8.0), verify=False)
                    if r.status_code != 200:
                        try:
                            err_msg = ServerProtocol.translate_server_error_fr((r.json() or {}).get('message', ''))
                        except Exception:
                            err_msg = 'Erreur de chargement'
                        break
                    res = r.json() if r.content else {}
                    if not isinstance(res, dict) or res.get('status') != 'success':
                        err_msg = ServerProtocol.translate_server_error_fr(res.get('message', 'Erreur de chargement') if isinstance(res, dict) else 'Erreur de chargement')
                        break
                    batch = res.get(list_key, [])
                    if not batch:
                        break
                    for item in batch:
                        item_id = str(item.get('id', item.get('card_code', len(all_items))))
                        if item_id not in seen_ids:
                            seen_ids.add(item_id)
                            all_items.append(item)
                    if len(batch) < cur_limit:
                        break
                    offset += len(batch)
                except requests.exceptions.Timeout:
                    err_msg = 'Délai de connexion dépassé.'
                    break
                except Exception:
                    err_msg = 'Serveur inaccessible.'
                    break
            if err_msg and not all_items and on_error:
                Clock.schedule_once(lambda dt, em=err_msg: on_error(em), 0)
            elif on_done:
                Clock.schedule_once(lambda dt: on_done(all_items), 0)

        threading.Thread(target=_worker, daemon=True).start()

    def _fetch_all_cards_pages(self, search_q: str = '', bal_filter: str = 'all', on_done=None):
        self._fetch_paginated_api_list(
            '/api/cards',
            {'search': search_q, 'balance_filter': bal_filter},
            'cards',
            max_items=None,
            on_done=on_done,
        )

    def _fetch_all_transactions_pages(self, start_date: str, end_date: str, op_type: str = 'ALL', search_q: str = '', max_items: int = 1000, on_done=None, on_error=None):
        self._fetch_paginated_api_list(
            '/api/transactions',
            {'start_date': start_date, 'end_date': end_date, 'op_type': op_type, 'search': search_q},
            'transactions',
            max_items=max_items,
            on_done=on_done,
            on_error=on_error,
        )

    def _prefetch_cards_silent(self):
        if self.is_seller_mode or not self.is_server_reachable:
            return
        if (time.monotonic() - getattr(self, '_last_cards_prefetch_ts', 0.0)) < 12.0:
            return
        self._last_cards_prefetch_ts = time.monotonic()

        def _done(cards):
            if cards:
                self._cards_cache = list(cards)
                if self.cache_store:
                    self.cache_store.put('cards_cache', items=self._cards_cache[:300])

        self._fetch_all_cards_pages('', 'all', on_done=_done)

    def _cards_to_rv_rows(self, cards_list: list) -> list:
        rows = []
        for c in cards_list:
            bal = FinancialEngine.to_decimal(c.get('balance', 0))
            is_pos = bal > 0
            rows.append({
                'code_str': str(c.get('card_code', '')),
                'holder_str': str(c.get('holder_name') or 'Sans titulaire'),
                'balance_str': FinancialEngine.format_da(bal),
                'icon_color': [0.04, 0.58, 0.22, 1] if is_pos else [0.82, 0.14, 0.14, 1],
                'icon_bg': [0.90, 0.98, 0.92, 1] if is_pos else [1, 0.93, 0.93, 1],
                'bg_color': [1, 1, 1, 1],
                'raw_data': c,
            })
        return rows

    def _set_cards_rv_source(self, cards_list: list):
        self._cards_rv_seq = getattr(self, '_cards_rv_seq', 0) + 1
        self._cards_rv_source = list(cards_list or [])
        self._cards_page_offset = 0
        self._is_loading_more_cards = False
        dlg = getattr(self, 'cards_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if dlg else None
        if rv:
            rv.loading_lock = False
            rv.refresh_from_data()
        self._load_more_cards(reset=True)

    def _load_more_cards(self, reset: bool = False):
        dlg = getattr(self, 'cards_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if (dlg and dlg.parent) else None
        if not rv:
            self._is_loading_more_cards = False
            return
        if self._is_loading_more_cards and not reset:
            return
        if reset:
            self._cards_page_offset = 0
            self._is_loading_more_cards = False
            rv.loading_lock = False
            rv.scroll_y = 1.0
            rv.data = []

        src = getattr(self, '_cards_rv_source', [])
        total_items = len(src)
        if self._cards_page_offset >= total_items:
            self._is_loading_more_cards = False
            rv.loading_lock = False
            return

        self._is_loading_more_cards = True
        start = self._cards_page_offset
        end = min(start + LAZY_BATCH_SIZE, total_items)
        batch = src[start:end]
        seq = getattr(self, '_cards_rv_seq', 0)

        def _worker():
            rows = self._cards_to_rv_rows(batch)
            Clock.schedule_once(lambda dt: self._append_cards_to_rv(rows, reset, len(batch), seq), 0)

        threading.Thread(target=_worker, daemon=True).start()

    @mainthread
    def _append_cards_to_rv(self, new_data: list, reset: bool, consumed_len: int, seq: int):
        if seq != getattr(self, '_cards_rv_seq', 0):
            return
        dlg = getattr(self, 'cards_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if (dlg and dlg.parent) else None
        if not rv:
            self._is_loading_more_cards = False
            return
        if reset:
            self._cards_page_offset = consumed_len
        else:
            self._cards_page_offset += consumed_len
        self._preserve_rv_scroll_on_append(rv, new_data, reset)
        self._is_loading_more_cards = False

    def open_cards_list_dialog(self):
        if self.is_seller_mode:
            return
        if getattr(self, 'cards_dialog', None):
            try:
                self.cards_dialog.dismiss()
            except Exception:
                pass

        content = MDBoxLayout(orientation='vertical', spacing=dp(8), size_hint_y=None, height=min(dp(600), Window.height * 0.84), padding=[0, dp(2), 0, 0])

        search_row = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(48))
        search_card = MDCard(orientation='horizontal', size_hint=(1, 1), radius=[12], elevation=0, md_bg_color=(0.95, 0.96, 0.98, 1), line_color=(0.86, 0.88, 0.93, 1), line_width=1, padding=[dp(12), 0, dp(8), 0])
        search_tf = SmartTextField(hint_text='Rechercher une carte, un client...', mode='line', line_color_normal=(0, 0, 0, 0), line_color_focus=(0, 0, 0, 0), icon_right='magnify', pos_hint={'center_y': 0.5})
        search_card.add_widget(search_tf)
        search_row.add_widget(search_card)

        state_bal = {'filter': 'all'}
        btn_bal_flt = self._ui_icon_pill('filter-variant', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), size_dp=46, radius=12, icon_size='21sp', border_color=(0.76, 0.85, 0.97, 1))
        search_row.add_widget(btn_bal_flt)
        content.add_widget(search_row)

        lbl_count = MDLabel(text='Chargement...', font_style='Caption', bold=True, theme_text_color='Secondary', size_hint_y=None, height=dp(18), padding=[dp(4), 0])
        content.add_widget(lbl_count)

        rv = CardRecycleView(size_hint=(1, 1))
        content.add_widget(rv)

        dlg_ref = {'dlg': None}
        content.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), height=46, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))

        def _filter_local(q: str, bf: str):
            q_low = q.lower().strip()
            terms = q_low.split() if q_low else []
            filtered = []
            for c in self._cards_cache:
                bal = FinancialEngine.to_decimal(c.get('balance', 0))
                if bf == 'positive' and bal <= 0:
                    continue
                if bf == 'empty' and bal > 0:
                    continue
                if terms and not all(
                    t in str(c.get('card_code', '')).lower()
                    or t in str(c.get('holder_name', '')).lower()
                    or t in str(c.get('phone', '')).lower()
                    for t in terms
                ):
                    continue
                filtered.append(c)
            lbl_count.text = f'{len(filtered)} carte(s) trouvée(s)'
            self._set_cards_rv_source(filtered)

        def _fetch_cards(q: str = '', bf: str = 'all'):
            if not self.is_server_reachable:
                return
            self._cards_gen += 1
            cur_gen = self._cards_gen

            def _ok(cards):
                if cur_gen != self._cards_gen or not dlg_ref['dlg'] or not dlg_ref['dlg'].parent:
                    return
                if not q and bf == 'all':
                    self._cards_cache = list(cards)
                    if self.cache_store:
                        self.cache_store.put('cards_cache', items=self._cards_cache[:300])
                lbl_count.text = f'{len(cards)} carte(s)'
                self._set_cards_rv_source(cards)

            self._fetch_all_cards_pages(q, bf, on_done=_ok)

        def _open_bal_menu(*_):
            options = [
                {'label': 'Toutes les cartes', 'code': 'all', 'icon': 'credit-card-multiple', 'color': (0.09, 0.44, 0.84, 1)},
                {'label': 'Avec solde (> 0 DA)', 'code': 'positive', 'icon': 'check-circle-outline', 'color': (0.04, 0.58, 0.22, 1)},
                {'label': 'Solde vide (0 DA)', 'code': 'empty', 'icon': 'credit-card-off-outline', 'color': (0.82, 0.14, 0.14, 1)},
            ]

            def _on_sel(code):
                state_bal['filter'] = code
                btn_bal_flt.md_bg_color = (0.09, 0.44, 0.84, 1) if code != 'all' else (0.90, 0.95, 1, 1)
                btn_bal_flt._ico.text_color = (1, 1, 1, 1) if code != 'all' else (0.09, 0.44, 0.84, 1)
                q_val = search_tf.get_value().strip()
                if self._cards_cache:
                    _filter_local(q_val, code)
                _fetch_cards(q_val, code)

            self._ui_filter_menu('Filtrer les cartes', options, state_bal['filter'], _on_sel)

        btn_bal_flt.bind(on_release=_open_bal_menu)

        search_ev = {'ev': None}

        def _on_search(inst, txt):
            q_val = inst.get_value().strip() if hasattr(inst, 'get_value') else str(txt).strip()
            if self._cards_cache:
                _filter_local(q_val, state_bal['filter'])
            if search_ev['ev']:
                search_ev['ev'].cancel()
            search_ev['ev'] = Clock.schedule_once(lambda dt: _fetch_cards(q_val, state_bal['filter']), 0.22)

        search_tf.bind(text=_on_search)

        dlg = MDDialog(title='Cartes Enregistrées', type='custom', content_cls=content, size_hint=(0.96, None), radius=[18, 18, 18, 18], buttons=[])
        dlg_ref['dlg'] = dlg
        dlg._rv_ref = rv
        dlg._lbl_count_ref = lbl_count
        dlg._refresh_fn = lambda: _fetch_cards(search_tf.get_value().strip(), state_bal['filter'])
        self.cards_dialog = dlg
        self._fit_dialog(dlg)
        dlg.open()

        if self._cards_cache:
            lbl_count.text = f'{len(self._cards_cache)} carte(s) enregistrée(s)'
            self._set_cards_rv_source(self._cards_cache)
        elif not self.is_server_reachable:
            lbl_count.text = 'Serveur hors ligne — aucune donnée en cache'

        _fetch_cards('', 'all')

    def open_card_detail_dialog(self, card: dict):
        if self.is_seller_mode or not card:
            return
        if getattr(self, 'card_detail_dialog', None):
            try:
                self.card_detail_dialog.dismiss()
            except Exception:
                pass

        card_state = dict(card)
        code = str(card_state.get('card_code', ''))
        content = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(10), padding=[0, dp(2), 0, dp(2)])

        hdr_card = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(60), radius=[14], elevation=0, md_bg_color=(0.94, 0.97, 1, 1), line_color=(0.76, 0.86, 0.97, 1), line_width=1, padding=[dp(12), 0], spacing=dp(10))
        hdr_card.add_widget(self._ui_icon_pill('credit-card-check', (1, 1, 1, 0.95), (0.05, 0.32, 0.76, 1), size_dp=40, radius=12, icon_size='22sp'))
        h_box = MDBoxLayout(orientation='vertical', pos_hint={'center_y': 0.5}, spacing=dp(2))
        h_box.add_widget(self._ui_wrap_label(f'Carte : {code}', font_style='Subtitle1', bold=True, theme_color='Primary', min_h=22))
        lbl_holder = self._ui_wrap_label(card_state.get('holder_name') or 'Sans titulaire', font_style='Caption', theme_color='Secondary', min_h=16)
        h_box.add_widget(lbl_holder)
        hdr_card.add_widget(h_box)
        content.add_widget(hdr_card)

        bal_card = MDCard(orientation='vertical', size_hint=(1, None), height=dp(72), radius=[14], elevation=0, md_bg_color=(0.90, 0.98, 0.92, 1), line_color=(0.04, 0.58, 0.22, 0.35), line_width=1.2, padding=[dp(12), dp(8)])
        bal_card.add_widget(MDLabel(text='SOLDE ACTUEL DISPONIBLE', font_size='11sp', bold=True, halign='center', theme_text_color='Custom', text_color=(0.04, 0.44, 0.17, 1), size_hint_y=None, height=dp(18)))
        lbl_bal = MDLabel(text='', font_name='ArabicFont', font_size='22sp', bold=True, halign='center', theme_text_color='Custom', text_color=(0.03, 0.50, 0.18, 1))
        bal_card.add_widget(lbl_bal)
        content.add_widget(bal_card)

        stats_card = MDCard(orientation='vertical', size_hint=(1, None), adaptive_height=True, radius=[14], elevation=0, md_bg_color=(0.98, 0.99, 1, 1), line_color=(0.87, 0.90, 0.94, 1), line_width=1, padding=[dp(12), dp(10)], spacing=dp(6))

        def _info_row(left_t: str):
            r = MDBoxLayout(orientation='horizontal', size_hint_y=None, height=dp(22))
            r.add_widget(MDLabel(text=left_t, font_style='Caption', bold=True, theme_text_color='Secondary', size_hint_x=0.5))
            v_lbl = MDLabel(text='...', font_name='ArabicFont', font_style='Caption', bold=True, theme_text_color='Primary', halign='right', size_hint_x=0.5)
            r.add_widget(v_lbl)
            stats_card.add_widget(r)
            return v_lbl

        lbl_phone = _info_row('Téléphone :')
        lbl_rech = _info_row('Total rechargé :')
        lbl_ded = _info_row('Total consommé :')
        content.add_widget(stats_card)

        def _populate(c_obj: dict):
            card_state.update(c_obj)
            bal = FinancialEngine.to_decimal(c_obj.get('balance', 0))
            rech = FinancialEngine.to_decimal(c_obj.get('total_recharged', 0))
            ded = FinancialEngine.to_decimal(c_obj.get('total_deducted', 0))
            is_pos = bal > 0
            bal_card.md_bg_color = (0.90, 0.98, 0.92, 1) if is_pos else (1, 0.94, 0.94, 1)
            bal_card.line_color = (0.04, 0.58, 0.22, 0.35) if is_pos else (0.82, 0.14, 0.14, 0.35)
            lbl_bal.text_color = (0.03, 0.50, 0.18, 1) if is_pos else (0.82, 0.14, 0.14, 1)
            lbl_bal.text = FinancialEngine.format_da(bal)
            lbl_holder.text = self.fix_text(c_obj.get('holder_name') or 'Sans titulaire')
            lbl_phone.text = str(c_obj.get('phone') or '-')
            lbl_rech.text = FinancialEngine.format_da(rech)
            lbl_ded.text = FinancialEngine.format_da(ded)

        _populate(card_state)

        dlg_ref = {'dlg': None}

        def _launch_op(mode_op: str):
            if mode_op == OP_REMOVE and FinancialEngine.to_decimal(card_state.get('balance', 0)) <= 0:
                self.notify('Solde vide (0 DA) : aucun retrait possible.', 'warning')
                return
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()
            self.open_admin_operation_dialog(card_state, initial_mode=mode_op)

        row_top_ops = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(46))
        row_top_ops.add_widget(
            self._ui_card_btn(
                'RECHARGER (+)',
                (0.04, 0.62, 0.25, 1),
                icon='plus-circle-outline',
                size_hint_x=0.50,
                height=46,
                font_size='12.5sp',
                elevation=1,
                on_release=lambda *a: _launch_op(OP_RECHARGE),
            )
        )
        row_top_ops.add_widget(
            self._ui_card_btn(
                'REMBOURSER (+)',
                (0.82, 0.14, 0.14, 1),
                icon='cash-refund',
                size_hint_x=0.50,
                height=46,
                font_size='12.5sp',
                elevation=1,
                on_release=lambda *a: _launch_op(OP_REFUND),
            )
        )
        content.add_widget(row_top_ops)

        row_ops = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(44))
        row_ops.add_widget(
            self._ui_card_btn(
                'MODIFIER (=)',
                (0.09, 0.44, 0.84, 1),
                icon='tune-vertical',
                size_hint_x=0.50,
                height=44,
                font_size='12.5sp',
                elevation=1,
                on_release=lambda *a: _launch_op(OP_ADJUST),
            )
        )
        row_ops.add_widget(
            self._ui_card_btn(
                'RETIRER (-)',
                (0.85, 0.42, 0.0, 1),
                icon='cash-minus',
                size_hint_x=0.50,
                height=44,
                font_size='12.5sp',
                elevation=1,
                on_release=lambda *a: _launch_op(OP_REMOVE),
            )
        )
        content.add_widget(row_ops)

        content.add_widget(
            self._ui_card_btn(
                'FERMER',
                (0.92, 0.93, 0.95, 1),
                text_color=(0.35, 0.35, 0.4, 1),
                height=42,
                font_size='13sp',
                on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None,
            )
        )

        dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.94, None), radius=[20, 20, 20, 20], buttons=[])
        dlg_ref['dlg'] = dlg
        self.card_detail_dialog = dlg
        self._fit_dialog(dlg, top_pad=12, side_pad=14, bottom_pad=12, spacer_top=0)
        dlg.open()

        if self.is_server_reachable and code:
            self._api_request_async(
                'GET',
                f"/api/card/{urllib.parse.quote(code, safe='')}",
                on_success=lambda res: _populate(res['card']) if (isinstance(res, dict) and res.get('status') == 'success' and dlg.parent) else None,
            )

    def open_admin_operation_dialog(self, card: dict, initial_mode: str = OP_RECHARGE):
        if self.is_seller_mode or not card:
            return
        code = str(card.get('card_code', ''))
        cur_bal = FinancialEngine.to_decimal(card.get('balance', 0))
        if initial_mode not in (OP_RECHARGE, OP_REFUND, OP_ADJUST, OP_REMOVE):
            initial_mode = OP_RECHARGE

        content = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(10), padding=[0, dp(2), 0, 0])

        class _OpTabPill(MDCard):
            text = StringProperty('')
            text_color = ColorProperty([0.35, 0.38, 0.45, 1])

            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.size_hint_x = 1
                self.size_hint_y = 1
                self.radius = [9]
                self.elevation = 0
                self.ripple_behavior = True
                self._lbl = MDLabel(text=self.text, font_name='ArabicFont', bold=True, font_size='11.5sp', halign='center', valign='middle', max_lines=1, theme_text_color='Custom', text_color=self.text_color)
                self.add_widget(self._lbl)
                self.bind(text=lambda inst, val: setattr(self._lbl, 'text', val), text_color=lambda inst, val: setattr(self._lbl, 'text_color', val))

        tabs_card = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(42), radius=[12], elevation=0, md_bg_color=(0.94, 0.95, 0.97, 1), line_color=(0.84, 0.87, 0.92, 1), line_width=1, padding=dp(4), spacing=dp(3))
        tab_btns = {
            OP_RECHARGE: _OpTabPill(text='Recharger'),
            OP_REFUND: _OpTabPill(text='Remb.'),
            OP_ADJUST: _OpTabPill(text='Modifier'),
            OP_REMOVE: _OpTabPill(text='Retirer'),
        }
        for k in (OP_RECHARGE, OP_REFUND, OP_ADJUST, OP_REMOVE):
            tabs_card.add_widget(tab_btns[k])
        content.add_widget(tabs_card)

        bal_pill = MDCard(orientation='horizontal', size_hint=(1, None), height=dp(38), radius=[10], elevation=0, md_bg_color=(0.95, 0.97, 1, 1), line_color=(0.80, 0.88, 0.97, 1), line_width=1, padding=[dp(12), 0])
        bal_pill.add_widget(MDLabel(text='Solde actuel :', font_name='ArabicFont', font_size='12.5sp', bold=True, theme_text_color='Secondary', halign='left', valign='middle', size_hint_x=0.5))
        bal_pill.add_widget(MDLabel(text=FinancialEngine.format_da(cur_bal), font_name='ArabicFont', font_size='14sp', bold=True, theme_text_color='Custom', text_color=(0.05, 0.32, 0.76, 1), halign='right', valign='middle', size_hint_x=0.5))
        content.add_widget(bal_pill)

        cfg_card = self._ui_section_card((0.93, 0.99, 0.95, 1), (0.04, 0.58, 0.22, 0.35), 'cash-plus', f'Carte : {code}', icon_color=(0.04, 0.58, 0.22, 1))
        amt_tf = MDTextField(text='500' if initial_mode == OP_RECHARGE else '', hint_text=f'Montant ({CURRENCY_SYM}) *', input_type='number', icon_right='cash')
        amt_tf.input_filter = lambda sub, undo: self._amount_input_filter(amt_tf, sub, undo, allow_decimal=True)
        cfg_card.add_widget(amt_tf)

        chips = MDBoxLayout(orientation='horizontal', spacing=dp(6), size_hint=(1, None), height=dp(36))
        for val in (100, 200, 500, 1000, 2000):
            chips.add_widget(self._ui_card_btn(str(val), (0.88, 0.97, 0.91, 1), text_color=(0.04, 0.52, 0.20, 1), height=36, radius=9, font_size='12sp', on_release=lambda x, v=val: setattr(amt_tf, 'text', str(v))))
        cfg_card.add_widget(chips)

        preview_lbl = MDLabel(text='', font_name='ArabicFont', font_size='12sp', bold=True, halign='center', valign='middle', size_hint_y=None, height=dp(26), theme_text_color='Custom', text_color=(0.04, 0.54, 0.20, 1), max_lines=2)
        preview_lbl.bind(width=lambda inst, w: setattr(inst, 'text_size', (max(1, w), None)))
        cfg_card.add_widget(preview_lbl)
        content.add_widget(cfg_card)

        state = {'mode': initial_mode}
        dlg_ref = {'dlg': None}

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(46))
        btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.40, height=46, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))
        btn_validate = self._ui_card_btn('VALIDER', (0.04, 0.62, 0.25, 1), icon='check-circle-outline', size_hint_x=0.60, height=46, elevation=1)
        btns.add_widget(btn_validate)
        content.add_widget(btns)

        mode_theme = {
            OP_RECHARGE: {'color': (0.04, 0.58, 0.22, 1), 'bg': (0.93, 0.99, 0.95, 1), 'hint': f'Montant à ajouter ({CURRENCY_SYM}) *'},
            OP_REFUND: {'color': (0.04, 0.56, 0.50, 1), 'bg': (0.90, 0.98, 0.97, 1), 'hint': f'Montant à rembourser hors caisse ({CURRENCY_SYM}) *'},
            OP_ADJUST: {'color': (0.09, 0.44, 0.84, 1), 'bg': (0.93, 0.96, 1.0, 1), 'hint': f'Nouveau solde exact ({CURRENCY_SYM}) *'},
            OP_REMOVE: {'color': (0.85, 0.42, 0.0, 1), 'bg': (1.0, 0.96, 0.90, 1), 'hint': f'Montant à retirer ({CURRENCY_SYM}) *'},
        }

        def _update_preview(*_):
            raw = (amt_tf.text or '').strip().rstrip('.')
            amt = FinancialEngine.to_decimal(raw) if raw else Decimal('0')
            m = state['mode']
            if amt > MAX_SINGLE_OP_AMOUNT:
                preview_lbl.text_color = (0.82, 0.14, 0.14, 1)
                preview_lbl.text = f'Max autorisé : {FinancialEngine.format_da(MAX_SINGLE_OP_AMOUNT)}'
                return
            warn_pfx = '(!) > 1 000 DA  •  ' if amt > HIGH_AMOUNT_WARNING_LIMIT else ''
            if m == OP_RECHARGE:
                preview_lbl.text_color = (0.85, 0.42, 0.0, 1) if amt > HIGH_AMOUNT_WARNING_LIMIT else (0.04, 0.54, 0.20, 1)
                preview_lbl.text = f'{warn_pfx}Nouveau solde : {FinancialEngine.format_da(cur_bal + amt)}'
            elif m == OP_REFUND:
                preview_lbl.text_color = (0.85, 0.42, 0.0, 1) if amt > HIGH_AMOUNT_WARNING_LIMIT else (0.04, 0.56, 0.50, 1)
                preview_lbl.text = f'{warn_pfx}Remb. hors caisse : +{FinancialEngine.format_da(amt)} -> {FinancialEngine.format_da(cur_bal + amt)}'
            elif m == OP_ADJUST:
                diff = amt - cur_bal
                sign_s = '+' if diff > 0 else ''
                preview_lbl.text_color = (0.85, 0.42, 0.0, 1) if amt > HIGH_AMOUNT_WARNING_LIMIT else (0.09, 0.44, 0.84, 1)
                preview_lbl.text = f'{warn_pfx}Variation : {sign_s}{FinancialEngine.format_da(diff)}'
            else:
                nb = cur_bal - amt
                if nb < 0:
                    preview_lbl.text_color = (0.82, 0.14, 0.14, 1)
                    preview_lbl.text = f'Solde insuffisant ({FinancialEngine.format_da(cur_bal)})'
                else:
                    preview_lbl.text_color = (0.85, 0.42, 0.0, 1)
                    preview_lbl.text = f'{warn_pfx}Nouveau solde : {FinancialEngine.format_da(nb)}'

        def _select_mode(new_mode: str):
            state['mode'] = new_mode
            th = mode_theme[new_mode]
            for k, tb in tab_btns.items():
                is_sel = k == new_mode
                tb.md_bg_color = mode_theme[k]['color'] if is_sel else (0.94, 0.95, 0.97, 1)
                tb.text_color = (1, 1, 1, 1) if is_sel else (0.35, 0.38, 0.45, 1)
            cfg_card.md_bg_color = th['bg']
            cfg_card.line_color = (th['color'][0], th['color'][1], th['color'][2], 0.35)
            btn_validate.md_bg_color = th['color']
            amt_tf.hint_text = th['hint']
            amt_tf.error = False
            if new_mode == OP_ADJUST:
                if cur_bal <= MAX_SINGLE_OP_AMOUNT:
                    amt_tf.text = str(int(cur_bal)) if cur_bal == cur_bal.to_integral_value() else str(cur_bal.quantize(Decimal('0.01')))
                else:
                    amt_tf.text = ''
            elif new_mode == OP_RECHARGE and not amt_tf.text:
                amt_tf.text = '500'
            elif new_mode in (OP_REFUND, OP_REMOVE) and amt_tf.text == str(int(cur_bal) if cur_bal == cur_bal.to_integral_value() else cur_bal):
                amt_tf.text = ''
            _update_preview()

        for k in (OP_RECHARGE, OP_REFUND, OP_ADJUST, OP_REMOVE):
            tab_btns[k].bind(on_release=lambda x, m=k: _select_mode(m))

        amt_tf.bind(text=_update_preview)

        def _send_to_server(m: str, amt_dec: Decimal):
            Window.release_all_keyboards()
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()
            endpoint_map = {
                OP_RECHARGE: '/api/card/recharge',
                OP_REFUND: '/api/card/refund',
                OP_ADJUST: '/api/card/adjust',
                OP_REMOVE: '/api/card/remove',
            }
            note_map = {
                OP_RECHARGE: 'Recharge Mobile Admin',
                OP_REFUND: 'Remboursement Mobile Admin',
                OP_ADJUST: 'Ajustement Mobile Admin',
                OP_REMOVE: 'Retrait Mobile Admin',
            }
            self.notify('Opération en cours...', 'info')
            amt_payload = int(amt_dec) if amt_dec == amt_dec.to_integral_value() else float(amt_dec)
            payload = {'card_code': code, 'amount': amt_payload, 'user_name': self.current_user_name, 'note': note_map[m]}

            def _ok(res):
                if isinstance(res, dict) and res.get('status') == 'success':
                    nb = FinancialEngine.to_decimal(res.get('balance_after', 0))
                    self.notify(f'Validé : Nouveau solde {FinancialEngine.format_da(nb)}', 'success')
                    for c_it in self._cards_cache:
                        if str(c_it.get('card_code', '')) == code:
                            old_bal = FinancialEngine.to_decimal(c_it.get('balance', 0))
                            c_it['balance'] = float(nb)
                            if m == OP_RECHARGE:
                                c_it['total_recharged'] = float(FinancialEngine.to_decimal(c_it.get('total_recharged', 0)) + amt_dec)
                            elif m == OP_ADJUST:
                                diff_b = nb - old_bal
                                new_tot_rech = max(Decimal('0.00'), FinancialEngine.to_decimal(c_it.get('total_recharged', 0)) + diff_b)
                                c_it['total_recharged'] = float(new_tot_rech)
                            break
                    if getattr(self, 'cards_dialog', None) and self.cards_dialog.parent and callable(getattr(self.cards_dialog, '_refresh_fn', None)):
                        self.cards_dialog._refresh_fn()
                    self._last_rendered_stats = None
                    self.fetch_admin_stats()
                    self._last_cards_prefetch_ts = 0.0
                    self._prefetch_cards_silent()
                else:
                    self.notify(res.get('message', "Échec de l'opération."), 'error')

            self._api_request_async('POST', endpoint_map[m], payload=payload, on_success=_ok, on_error=lambda sc, em, d: self.notify(em, 'error'))

        def _submit(*_):
            raw = (amt_tf.text or '').strip()
            if not raw:
                amt_tf.error = True
                self.notify('Veuillez saisir un montant.', 'error')
                return
            if re.fullmatch(r'(?:0(?:\.\d{1,2})?|[1-9]\d{0,4}(?:\.\d{1,2})?)', raw) is None:
                amt_tf.error = True
                self.notify('Montant invalide (ex : 200, 500, 1000).', 'error')
                return

            amt_dec = FinancialEngine.to_decimal(raw).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            m = state['mode']

            if m in (OP_RECHARGE, OP_REFUND, OP_REMOVE) and amt_dec <= 0:
                amt_tf.error = True
                self.notify('Le montant doit être supérieur à 0 DA.', 'error')
                return

            if amt_dec > MAX_SINGLE_OP_AMOUNT:
                amt_tf.error = True
                self._ui_info_dialog(
                    'Montant refusé',
                    f'Le montant saisi ({FinancialEngine.format_da(amt_dec)}) est trop élevé.\nMaximum autorisé : {FinancialEngine.format_da(MAX_SINGLE_OP_AMOUNT)}.',
                    icon='alert-octagon-outline',
                )
                return

            if m == OP_REMOVE and amt_dec > cur_bal:
                amt_tf.error = True
                self.notify(f'Solde insuffisant (Disponible : {FinancialEngine.format_da(cur_bal)}).', 'error')
                return

            if amt_dec > HIGH_AMOUNT_WARNING_LIMIT:
                if self.scanner_sound_enabled:
                    self.play_sound('error')
                op_label = OP_VISUALS.get(m, {}).get('label', m)
                warn_msg = (
                    f'Attention : le montant saisi dépasse {FinancialEngine.format_da(HIGH_AMOUNT_WARNING_LIMIT)} !\n\n'
                    f'Opération : {op_label}\n'
                    f'Montant saisi : {FinancialEngine.format_da(amt_dec)}\n\n'
                    'Vérifiez bien le montant avant de confirmer.'
                )
                self._ui_confirm_dialog(
                    'Avertissement — Montant élevé',
                    warn_msg,
                    confirm_text='CONFIRMER',
                    cancel_text='MODIFIER',
                    icon='alert-outline',
                    accent_color=(0.85, 0.42, 0.0, 1),
                    soft_bg=(1, 0.96, 0.90, 1),
                    on_confirm=lambda: _send_to_server(m, amt_dec),
                )
                return

            _send_to_server(m, amt_dec)

        btn_validate.bind(on_release=_submit)
        _select_mode(initial_mode)

        dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.94, None), radius=[18, 18, 18, 18], buttons=[])
        dlg_ref['dlg'] = dlg
        self._active_info_dialog = dlg
        self._fit_dialog(dlg, top_pad=12, side_pad=14, bottom_pad=12, spacer_top=0)
        dlg.open()

    def _tx_to_rv_rows(self, tx_list: list) -> list:
        rows = []
        for tx in tx_list:
            op = tx.get('op_type', '')
            vis = OP_VISUALS.get(op, OP_VISUALS[OP_ADJUST])
            amt = FinancialEngine.to_decimal(tx.get('amount_change', 0))
            sign = '+' if amt > 0 else ''
            attr_or_src = tx.get('attraction_name') or ('Mobile' if tx.get('source') == 'MOBILE' else 'Caisse')
            op_user = tx.get('created_by') or tx.get('operator_name') or tx.get('user_name') or ''
            meta_parts = [str(tx.get('trans_date', ''))[:16], attr_or_src]
            if op_user and op_user not in meta_parts:
                meta_parts.append(op_user)
            rows.append({
                'type_str': vis['label'],
                'amount_str': f'{sign}{FinancialEngine.format_da(amt)}',
                'card_str': f"Carte : {tx.get('card_code', '')}  •  {tx.get('holder_name') or '-'}",
                'meta_str': '  •  '.join(p for p in meta_parts if p),
                'balance_str': f"Solde : {FinancialEngine.format_da(tx.get('balance_after', 0))}",
                'icon_name': vis['icon'],
                'icon_color': list(vis['color']),
                'bg_color': list(vis['bg']),
            })
        return rows

    def _set_tx_rv_source(self, tx_list: list):
        self._tx_rv_seq = getattr(self, '_tx_rv_seq', 0) + 1
        self._tx_rv_source = list(tx_list or [])
        self._tx_page_offset = 0
        self._is_loading_more_tx = False
        dlg = getattr(self, 'tx_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if dlg else None
        if rv:
            rv.loading_lock = False
            rv.refresh_from_data()
        self._load_more_tx(reset=True)

    def _load_more_tx(self, reset: bool = False):
        dlg = getattr(self, 'tx_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if (dlg and dlg.parent) else None
        if not rv:
            self._is_loading_more_tx = False
            return
        if self._is_loading_more_tx and not reset:
            return
        if reset:
            self._tx_page_offset = 0
            self._is_loading_more_tx = False
            rv.loading_lock = False
            rv.scroll_y = 1.0
            rv.data = []

        src = getattr(self, '_tx_rv_source', [])
        total_items = len(src)
        if self._tx_page_offset >= total_items:
            self._is_loading_more_tx = False
            rv.loading_lock = False
            return

        self._is_loading_more_tx = True
        start = self._tx_page_offset
        end = min(start + LAZY_BATCH_SIZE, total_items)
        batch = src[start:end]
        seq = getattr(self, '_tx_rv_seq', 0)

        def _worker():
            rows = self._tx_to_rv_rows(batch)
            Clock.schedule_once(lambda dt: self._append_tx_to_rv(rows, reset, len(batch), seq), 0)

        threading.Thread(target=_worker, daemon=True).start()

    @mainthread
    def _append_tx_to_rv(self, new_data: list, reset: bool, consumed_len: int, seq: int):
        if seq != getattr(self, '_tx_rv_seq', 0):
            return
        dlg = getattr(self, 'tx_dialog', None)
        rv = getattr(dlg, '_rv_ref', None) if (dlg and dlg.parent) else None
        if not rv:
            self._is_loading_more_tx = False
            return
        if reset:
            self._tx_page_offset = consumed_len
        else:
            self._tx_page_offset += consumed_len
        self._preserve_rv_scroll_on_append(rv, new_data, reset)
        self._is_loading_more_tx = False

    def open_transactions_dialog(self):
        if self.is_seller_mode:
            return
        if getattr(self, 'tx_dialog', None):
            try:
                self.tx_dialog.dismiss()
            except Exception:
                pass

        self._tx_start_date = self.admin_start_date
        self._tx_end_date = self.admin_end_date
        self._tx_period_key = getattr(self, '_dash_period_key', 'auj')

        content = MDBoxLayout(orientation='vertical', spacing=dp(8), size_hint_y=None, height=min(dp(615), Window.height * 0.85), padding=[0, dp(2), 0, 0])

        filter_card = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            adaptive_height=True,
            radius=[12],
            elevation=0,
            md_bg_color=(0.96, 0.97, 0.99, 1),
            line_color=(0.86, 0.89, 0.95, 1),
            line_width=1,
            padding=dp(7),
            spacing=dp(6),
        )
        tx_tabs_container, tx_period_btns = self._ui_period_tabs(
            lambda ft: _apply_tx_period(ft),
            lambda *a: _open_tx_date_picker(),
        )
        filter_card.add_widget(tx_tabs_container)

        lbl_tx_period = MDLabel(
            text='',
            font_name='ArabicFont',
            font_style='Caption',
            bold=True,
            theme_text_color='Secondary',
            halign='center',
            size_hint_y=None,
            height=dp(18),
        )
        filter_card.add_widget(lbl_tx_period)
        content.add_widget(filter_card)

        search_row = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint=(1, None), height=dp(46))
        search_card = MDCard(orientation='horizontal', size_hint=(1, 1), radius=[12], elevation=0, md_bg_color=(0.95, 0.96, 0.98, 1), line_color=(0.86, 0.88, 0.93, 1), line_width=1, padding=[dp(12), 0, dp(8), 0])
        search_tf = SmartTextField(hint_text='Filtrer carte, attraction, opérateur...', mode='line', line_color_normal=(0, 0, 0, 0), line_color_focus=(0, 0, 0, 0), icon_right='magnify', pos_hint={'center_y': 0.5})
        search_card.add_widget(search_tf)
        search_row.add_widget(search_card)

        state_op = {'op': 'ALL'}
        btn_op_flt = self._ui_icon_pill('filter-variant', (0.90, 0.95, 1, 1), (0.09, 0.44, 0.84, 1), size_dp=46, radius=12, icon_size='21sp', border_color=(0.76, 0.85, 0.97, 1))
        search_row.add_widget(btn_op_flt)
        content.add_widget(search_row)

        lbl_tx_count = MDLabel(text='Chargement...', font_name='ArabicFont', font_style='Caption', bold=True, theme_text_color='Secondary', size_hint_y=None, height=dp(18), padding=[dp(4), 0])
        content.add_widget(lbl_tx_count)

        rv = TxRecycleView(size_hint=(1, 1))
        content.add_widget(rv)
        dlg_ref = {'dlg': None}
        content.add_widget(self._ui_card_btn('FERMER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), height=46, on_release=lambda *a: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None))

        def _fetch_tx(q: str = '', op_t: str = 'ALL'):
            if not self.is_server_reachable:
                if self._tx_cache and not q and op_t == 'ALL':
                    lbl_tx_count.text = f'{len(self._tx_cache)} opération(s) (cache)'
                    self._set_tx_rv_source(self._tx_cache)
                else:
                    lbl_tx_count.text = 'Serveur hors ligne'
                return
            self._tx_gen += 1
            cur_gen = self._tx_gen
            lbl_tx_count.text = 'Chargement...'

            def _ok(items):
                if cur_gen != self._tx_gen or not dlg_ref['dlg'] or not dlg_ref['dlg'].parent:
                    return
                if not q and op_t == 'ALL':
                    self._tx_cache = list(items)
                    if self.cache_store:
                        self.cache_store.put('tx_cache', items=self._tx_cache[:150])
                lbl_tx_count.text = f'{len(items)} opération(s)'
                self._set_tx_rv_source(items)

            def _err(em):
                if cur_gen != self._tx_gen or not dlg_ref['dlg'] or not dlg_ref['dlg'].parent:
                    return
                lbl_tx_count.text = em

            self._fetch_all_transactions_pages(
                self._tx_start_date,
                self._tx_end_date,
                op_type=op_t,
                search_q=q,
                max_items=1000,
                on_done=_ok,
                on_error=_err,
            )

        def _apply_tx_period(filter_type: str = 'auj', start_d=None, end_d=None, trigger_fetch: bool = True):
            active_k, s_str, e_str, cal_lbl, period_desc = self._resolve_period_dates(filter_type, start_d, end_d)
            self._tx_period_key = active_k
            self._tx_start_date = s_str
            self._tx_end_date = e_str
            self._activate_period_tab(tx_period_btns, active_k, cal_lbl)
            lbl_tx_period.text = f'Période : {period_desc}'
            if trigger_fetch:
                _fetch_tx(search_tf.get_value().strip(), state_op['op'])

        def _open_tx_date_picker():
            dp_dlg = MDDatePicker(mode='range')
            dp_dlg.bind(
                on_save=lambda inst, val, dr: _apply_tx_period('custom', dr[0], dr[-1])
                if dr
                else _apply_tx_period('custom', val, val)
            )
            dp_dlg.open()

        def _open_op_menu(*_):
            options = [
                {'label': 'Toutes les opérations', 'code': 'ALL', 'icon': 'history', 'color': (0.09, 0.44, 0.84, 1)},
                {'label': 'Recharges (+)', 'code': OP_RECHARGE, 'icon': OP_VISUALS[OP_RECHARGE]['icon'], 'color': OP_VISUALS[OP_RECHARGE]['color']},
                {'label': 'Remboursements (+)', 'code': OP_REFUND, 'icon': OP_VISUALS[OP_REFUND]['icon'], 'color': OP_VISUALS[OP_REFUND]['color']},
                {'label': 'Consommations (-)', 'code': OP_DEDUCT, 'icon': OP_VISUALS[OP_DEDUCT]['icon'], 'color': OP_VISUALS[OP_DEDUCT]['color']},
                {'label': 'Retraits (-)', 'code': OP_REMOVE, 'icon': OP_VISUALS[OP_REMOVE]['icon'], 'color': OP_VISUALS[OP_REMOVE]['color']},
                {'label': 'Ajustements (=)', 'code': OP_ADJUST, 'icon': OP_VISUALS[OP_ADJUST]['icon'], 'color': OP_VISUALS[OP_ADJUST]['color']},
            ]

            def _on_sel(code):
                state_op['op'] = code
                btn_op_flt.md_bg_color = (0.09, 0.44, 0.84, 1) if code != 'ALL' else (0.90, 0.95, 1, 1)
                btn_op_flt._ico.text_color = (1, 1, 1, 1) if code != 'ALL' else (0.09, 0.44, 0.84, 1)
                _fetch_tx(search_tf.get_value().strip(), code)

            self._ui_filter_menu('Filtrer par type', options, state_op['op'], _on_sel)

        btn_op_flt.bind(on_release=_open_op_menu)

        search_ev = {'ev': None}

        def _on_search(inst, txt):
            q_val = inst.get_value().strip() if hasattr(inst, 'get_value') else str(txt).strip()
            if search_ev['ev']:
                search_ev['ev'].cancel()
            search_ev['ev'] = Clock.schedule_once(lambda dt: _fetch_tx(q_val, state_op['op']), 0.25)

        search_tf.bind(text=_on_search)

        dlg = MDDialog(title='Historique des Opérations', type='custom', content_cls=content, size_hint=(0.96, None), radius=[18, 18, 18, 18], buttons=[])
        dlg_ref['dlg'] = dlg
        dlg._rv_ref = rv
        self.tx_dialog = dlg
        self._fit_dialog(dlg)
        dlg.open()

        if self._tx_period_key == 'custom':
            try:
                sd_obj = datetime.strptime(self._tx_start_date, '%Y-%m-%d').date()
                ed_obj = datetime.strptime(self._tx_end_date, '%Y-%m-%d').date()
                _apply_tx_period('custom', sd_obj, ed_obj, trigger_fetch=False)
            except Exception:
                _apply_tx_period('auj', trigger_fetch=False)
        else:
            _apply_tx_period(self._tx_period_key, trigger_fetch=False)

        if self._tx_cache:
            lbl_tx_count.text = f'{len(self._tx_cache)} opération(s)'
            self._set_tx_rv_source(self._tx_cache)
        _fetch_tx('', 'ALL')

    def _build_scanner_screen(self):
        screen = MDScreen(name='scanner')
        screen.md_bg_color = (0.92, 0.95, 0.99, 1)
        root = MDBoxLayout(orientation='vertical', spacing=dp(8), padding=[dp(10), dp(8), dp(10), dp(8)])

        top_bar = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            height=dp(116),
            radius=[18],
            elevation=2,
            md_bg_color=(0.05, 0.32, 0.76, 1),
            padding=[dp(10), dp(8), dp(10), dp(10)],
            spacing=dp(8),
        )

        row_top = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(38), spacing=dp(8))
        row_top.add_widget(self._ui_icon_pill('ferris-wheel', (1, 1, 1, 0.18), (1, 1, 1, 1), size_dp=34, radius=10, icon_size='19sp'))
        self.lbl_deduct_attr = MDLabel(
            text=self.fix_text(self.attraction_name),
            font_name='ArabicFont',
            font_size='15sp',
            bold=True,
            theme_text_color='Custom',
            text_color=(1, 1, 1, 1),
            max_lines=1,
            shorten=True,
            valign='middle',
            pos_hint={'center_y': 0.5},
        )
        self.lbl_deduct_attr.bind(size=lambda inst, sz: setattr(inst, 'text_size', (max(1, sz[0]), sz[1])))
        row_top.add_widget(self.lbl_deduct_attr)

        self.btn_scan_sound = self._ui_icon_pill('volume-high', (1, 1, 1, 0.22), (1, 1, 1, 1), on_release=self._toggle_scanner_sound, size_dp=34, radius=10, icon_size='18sp')
        self._sync_scanner_sound_ui()
        self.btn_scan_close = self._ui_icon_pill('logout', (0.86, 0.16, 0.18, 1), (1, 1, 1, 1), on_release=self._on_scanner_exit_tap, size_dp=34, radius=10, icon_size='18sp')
        row_top.add_widget(self.btn_scan_sound)
        row_top.add_widget(self.btn_scan_close)
        top_bar.add_widget(row_top)

        deduct_banner = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(52),
            radius=[13],
            elevation=0,
            md_bg_color=(1, 1, 1, 1),
            line_color=(0.74, 0.85, 0.98, 1),
            line_width=1.2,
            padding=[dp(14), 0],
            spacing=dp(8),
        )
        deduct_banner.add_widget(MDIcon(icon='cash-minus', theme_text_color='Custom', text_color=(0.05, 0.32, 0.76, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
        self.lbl_deduct_amt = MDLabel(
            text=f'DÉDUCTION : -{FinancialEngine.format_da(self.deduct_amount)}',
            font_name='ArabicFont',
            font_size='20sp',
            bold=True,
            theme_text_color='Custom',
            text_color=(0.05, 0.32, 0.76, 1),
            halign='center',
            valign='middle',
            max_lines=1,
        )
        self.lbl_deduct_amt.bind(size=lambda inst, sz: setattr(inst, 'text_size', (max(1, sz[0]), sz[1])))
        deduct_banner.add_widget(self.lbl_deduct_amt)
        top_bar.add_widget(deduct_banner)
        root.add_widget(top_bar)

        cam_card = MDCard(
            size_hint=(1, 0.38),
            radius=[18],
            elevation=1,
            md_bg_color=(0, 0, 0, 1),
            line_color=(0.76, 0.85, 0.97, 1),
            line_width=1.3,
            padding=dp(3),
        )
        cam_area = MDFloatLayout()
        self.cam_area_ref = cam_area
        preview_clip = StencilView(size_hint=(1, 1), pos_hint={'x': 0, 'y': 0})
        self.preview_clip_ref = preview_clip
        preview_clip.bind(pos=self._update_camera_preview_layout, size=self._update_camera_preview_layout)
        cam_area.add_widget(preview_clip)

        with cam_area.canvas.after:
            self._scan_box_color = Color(0.20, 0.83, 0.60, 0.92)
            self._scan_box_line = Line(rounded_rectangle=(0, 0, 100, 100, dp(10)), width=dp(2.2))
            self._laser_color = Color(0.94, 0.27, 0.27, 0.95)
            self._laser_rect = Rectangle(pos=(0, 0), size=(100, dp(2)))
            self._focus_ring_color = Color(0.98, 0.75, 0.14, 0.0)
            self._focus_ring_line = Line(circle=(0, 0, dp(26)), width=dp(2))

        cam_area.bind(pos=self._update_scan_overlay_geometry, size=self._update_scan_overlay_geometry)

        def _on_cam_touch(inst, touch):
            if not inst.collide_point(*touch.pos):
                return False
            self._trigger_tap_to_focus(touch.pos)
            return True

        cam_area.bind(on_touch_down=_on_cam_touch)
        cam_card.add_widget(cam_area)
        root.add_widget(cam_card)

        controls_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(52),
            radius=[14],
            elevation=0,
            md_bg_color=(1, 1, 1, 1),
            line_color=(0.80, 0.87, 0.96, 1),
            line_width=1.1,
            padding=[dp(8), dp(6)],
            spacing=dp(8),
        )
        self.btn_scan_torch = self._ui_card_btn(
            'Flash',
            (0.94, 0.95, 0.98, 1),
            text_color=(0.22, 0.26, 0.34, 1),
            icon='flashlight-off',
            height=40,
            radius=10,
            size_hint_x=1,
            font_size='12.5sp',
            border_color=(0.86, 0.89, 0.94, 1),
            on_release=self._toggle_camera_torch,
        )
        self.btn_scan_zoom = self._ui_card_btn(
            'Zoom 1x',
            (0.94, 0.95, 0.98, 1),
            text_color=(0.22, 0.26, 0.34, 1),
            icon='magnify-plus-outline',
            height=40,
            radius=10,
            size_hint_x=1,
            font_size='12.5sp',
            border_color=(0.86, 0.89, 0.94, 1),
            on_release=self._toggle_camera_zoom,
        )
        self.btn_scan_pause = self._ui_card_btn(
            'Pause',
            (0.94, 0.95, 0.98, 1),
            text_color=(0.22, 0.26, 0.34, 1),
            icon='pause',
            height=40,
            radius=10,
            size_hint_x=1,
            font_size='12.5sp',
            border_color=(0.86, 0.89, 0.94, 1),
            on_release=self._toggle_camera_pause,
        )
        controls_card.add_widget(self.btn_scan_torch)
        controls_card.add_widget(self.btn_scan_zoom)
        controls_card.add_widget(self.btn_scan_pause)
        root.add_widget(controls_card)

        bottom_sheet = MDCard(
            orientation='vertical',
            size_hint=(1, 0.62),
            radius=[18],
            elevation=0,
            md_bg_color=(1, 1, 1, 1),
            line_color=(0.82, 0.88, 0.96, 1),
            line_width=1.2,
            padding=[dp(10), dp(10)],
            spacing=dp(8),
        )

        kpi_strip = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(40), spacing=dp(8))
        c1 = MDCard(size_hint=(0.44, 1), radius=[10], elevation=0, md_bg_color=(0.95, 0.97, 1.0, 1), line_color=(0.82, 0.88, 0.96, 1), line_width=1, padding=[dp(8), 0])
        self.lbl_scan_count = MDLabel(text='Passages : 0', font_name='ArabicFont', font_size='12sp', bold=True, theme_text_color='Primary', halign='center', valign='middle', max_lines=1)
        self.lbl_scan_count.bind(size=lambda inst, sz: setattr(inst, 'text_size', (max(1, sz[0]), sz[1])))
        c1.add_widget(self.lbl_scan_count)
        c2 = MDCard(size_hint=(0.56, 1), radius=[10], elevation=0, md_bg_color=(0.90, 0.98, 0.92, 1), line_color=(0.04, 0.58, 0.22, 0.30), line_width=1, padding=[dp(8), 0])
        self.lbl_scan_total = MDLabel(text=f'Total déduit : 0 {CURRENCY_SYM}', font_name='ArabicFont', font_size='12sp', bold=True, theme_text_color='Custom', text_color=(0.04, 0.54, 0.20, 1), halign='center', valign='middle', max_lines=1)
        self.lbl_scan_total.bind(size=lambda inst, sz: setattr(inst, 'text_size', (max(1, sz[0]), sz[1])))
        c2.add_widget(self.lbl_scan_total)
        kpi_strip.add_widget(c1)
        kpi_strip.add_widget(c2)
        bottom_sheet.add_widget(kpi_strip)

        scr = MDScrollView(size_hint_y=1, bar_width=dp(4), scroll_type=['bars', 'content'])
        self.scan_list_widget = MDList(spacing=dp(6), padding=[0, dp(2), 0, dp(2)])
        scr.add_widget(self.scan_list_widget)
        bottom_sheet.add_widget(scr)

        root.add_widget(bottom_sheet)
        screen.add_widget(root)
        return screen

    def _on_scanner_exit_tap(self, *args):
        self.logout()

    def _refresh_deduct_banner(self):
        if hasattr(self, 'lbl_deduct_attr') and hasattr(self, 'lbl_deduct_amt'):
            self.lbl_deduct_attr.text = self.fix_text(self.attraction_name)
            if self.variable_amount_mode:
                self.lbl_deduct_amt.text = 'SERVICES : VARIABLE'
            else:
                self.lbl_deduct_amt.text = f'DÉDUCTION : -{FinancialEngine.format_da(self.deduct_amount)}'

    def _sync_scanner_control_buttons(self):
        if getattr(self, 'btn_scan_torch', None):
            active_t = bool(getattr(self, '_torch_active', False))
            supported_t = bool(getattr(self, '_torch_supported', False))
            self.btn_scan_torch._ico.icon = 'flashlight' if active_t else 'flashlight-off'
            self.btn_scan_torch.md_bg_color = (0.95, 0.62, 0.04, 1) if active_t else (0.94, 0.95, 0.98, 1)
            self.btn_scan_torch.line_color = (0.85, 0.52, 0.0, 1) if active_t else (0.86, 0.89, 0.94, 1)
            t_col = (1, 1, 1, 1) if active_t else ((0.22, 0.26, 0.34, 1) if supported_t else (0.55, 0.58, 0.65, 1))
            self.btn_scan_torch._ico.text_color = t_col
            self.btn_scan_torch._lbl.text_color = t_col
            self.btn_scan_torch._lbl.text = 'Flash ON' if active_t else 'Flash'

        if getattr(self, 'btn_scan_zoom', None):
            z_val = float(getattr(self, '_current_zoom', 1.0) or 1.0)
            z_lbl = f'{int(z_val)}x' if float(z_val).is_integer() else f'{z_val:.1f}x'
            is_zoomed = z_val > 1.0
            self.btn_scan_zoom._lbl.text = f'Zoom {z_lbl}'
            self.btn_scan_zoom.md_bg_color = (0.09, 0.44, 0.84, 1) if is_zoomed else (0.94, 0.95, 0.98, 1)
            self.btn_scan_zoom.line_color = (0.07, 0.36, 0.72, 1) if is_zoomed else (0.86, 0.89, 0.94, 1)
            z_col = (1, 1, 1, 1) if is_zoomed else (0.22, 0.26, 0.34, 1)
            self.btn_scan_zoom._ico.text_color = z_col
            self.btn_scan_zoom._lbl.text_color = z_col

        if getattr(self, 'btn_scan_pause', None):
            is_paused = bool(getattr(self, 'is_scanner_paused', False))
            self.btn_scan_pause._ico.icon = 'play' if is_paused else 'pause'
            self.btn_scan_pause._lbl.text = 'Reprendre' if is_paused else 'Pause'
            self.btn_scan_pause.md_bg_color = (0.04, 0.60, 0.26, 1) if is_paused else (0.94, 0.95, 0.98, 1)
            self.btn_scan_pause.line_color = (0.03, 0.48, 0.20, 1) if is_paused else (0.86, 0.89, 0.94, 1)
            p_col = (1, 1, 1, 1) if is_paused else (0.22, 0.26, 0.34, 1)
            self.btn_scan_pause._ico.text_color = p_col
            self.btn_scan_pause._lbl.text_color = p_col

    def _load_saved_scanner_zoom(self) -> float:
        try:
            if self.store and self.store.exists('scanner_config'):
                scan_cfg = self.store.get('scanner_config')
                if 'zoom' in scan_cfg:
                    saved_zoom = float(scan_cfg.get('zoom', 1.5))
                else:
                    saved_zoom = 1.5
                    self.store.put('scanner_config', zoom=1.5)
            else:
                saved_zoom = 1.5
                if self.store:
                    self.store.put('scanner_config', zoom=1.5)
            if not math.isfinite(saved_zoom) or saved_zoom < 1.0:
                return 1.5
            return saved_zoom
        except Exception:
            return 1.5

    def open_scanner_screen(self, auto_start: bool = True):
        if not self.is_seller_mode:
            return
        self._current_zoom = self._load_saved_scanner_zoom()
        self._refresh_deduct_banner()
        self._sync_scanner_sound_ui()
        self._sync_scanner_control_buttons()
        self.sm.current = 'scanner'
        if auto_start:
            Clock.schedule_once(lambda dt: self._start_scanner_camera(), 0.12)

    def _start_scanner_camera(self):
        if not zbar_decode:
            self.notify('Module de lecture caméra indisponible.', 'warning')
            self._sync_scanner_control_buttons()
            return
        now = time.time()
        self.potential_code = None
        self.consecutive_frames = 0
        self._consensus_ts = 0.0
        self._last_any_scan_time = 0.0
        self._last_scanned_code = ''
        self.last_scan_time = 0.0
        self._card_cooldowns = {k: v for k, v in getattr(self, '_card_cooldowns', {}).items() if v > now}
        self._dup_alert_times = {k: v for k, v in getattr(self, '_dup_alert_times', {}).items() if (now - v) < 10.0}
        self._frame_scan_tick = 0
        self.is_detecting_frame = False
        self.is_scanner_paused = False
        self._laser_phase = 0.0
        self._laser_dir = 1.0
        self.scanner_start_time = now
        self._scanner_session_id = getattr(self, '_scanner_session_id', 0) + 1
        self._scanner_active = True

        self._current_zoom = self._load_saved_scanner_zoom()
        self._zoom_initialized = False
        self._zoom_ratios = []
        self._torch_active = False
        self._torch_supported = False
        self._sync_scanner_control_buttons()

        if getattr(self, '_laser_color', None):
            self._laser_color.a = 0.95
        if getattr(self, '_scan_box_color', None):
            self._scan_box_color.rgba = (0.20, 0.83, 0.60, 0.92)

        preview_clip = getattr(self, 'preview_clip_ref', None)
        if not preview_clip:
            return
        if getattr(self, 'camera_widget', None):
            self._stop_scanner_camera()
            self._scanner_active = True

        try:
            self.camera_widget = Camera(play=True, index=0, resolution=(640, 480), allow_stretch=True, keep_ratio=False)
            with self.camera_widget.canvas.before:
                PushMatrix()
                self.rotation = Rotate(angle=-90 if platform == 'android' else 0, origin=self.camera_widget.center)
            with self.camera_widget.canvas.after:
                PopMatrix()
            self.camera_widget.bind(
                center=lambda i, v: setattr(self.rotation, 'origin', i.center) if getattr(self, 'rotation', None) else None,
                texture=self._update_camera_preview_layout,
            )
            preview_clip.clear_widgets()
            preview_clip.add_widget(self.camera_widget)
            Clock.schedule_once(lambda dt: [self._update_camera_preview_layout(), self._update_scan_overlay_geometry()], 0.05)
            Clock.schedule_once(lambda dt: [self._update_camera_preview_layout(), self._optimize_camera_params()], 0.45)
            Clock.schedule_once(lambda dt: [self._update_camera_preview_layout(), self._optimize_camera_params()], 1.00)
            self._laser_ev = Clock.schedule_interval(self._animate_laser_step, 1.0 / 30.0)
            self.scan_event = Clock.schedule_interval(self.detect_barcode_frame, 1.0 / 20.0)
        except Exception as exc:
            self.notify(f'Erreur caméra : {exc}', 'error')

    def _stop_scanner_camera(self):
        self._scanner_active = False
        self._scanner_session_id = getattr(self, '_scanner_session_id', 0) + 1
        for ev_attr in ('scan_event', '_laser_ev', '_flash_reset_ev', '_focus_ring_ev'):
            ev = getattr(self, ev_attr, None)
            if ev is not None:
                ev.cancel()
                setattr(self, ev_attr, None)
        if getattr(self, '_torch_active', False):
            acam = self._get_android_camera()
            if acam is not None:
                try:
                    params = acam.getParameters()
                    if params is not None:
                        params.setFlashMode('off')
                        acam.setParameters(params)
                except Exception:
                    pass
            self._torch_active = False
        if getattr(self, 'camera_widget', None):
            try:
                self.camera_widget.play = False
                cam_core = getattr(self.camera_widget, '_camera', None)
                if cam_core is not None:
                    if hasattr(cam_core, 'stop'):
                        cam_core.stop()
                    acam = getattr(cam_core, '_android_camera', None) or getattr(cam_core, '_camera', None)
                    if acam is not None:
                        try:
                            acam.release()
                        except Exception:
                            pass
                        if hasattr(cam_core, '_android_camera'):
                            cam_core._android_camera = None
                        if hasattr(cam_core, '_camera'):
                            cam_core._camera = None
            except Exception:
                pass
            if getattr(self, 'preview_clip_ref', None):
                self.preview_clip_ref.clear_widgets()
            self.camera_widget = None
        self.is_detecting_frame = False
        self.is_scanner_paused = False
        self._sync_scanner_control_buttons()

    def _get_qr_zbar_symbols(self):
        if hasattr(self, '_cached_qr_symbols'):
            return self._cached_qr_symbols
        qr_sym = getattr(ZBarSymbol, 'QRCODE', None) if ZBarSymbol is not None else None
        self._cached_qr_symbols = [qr_sym] if qr_sym is not None else None
        return self._cached_qr_symbols

    def _get_android_camera(self):
        if platform != 'android' or not getattr(self, 'camera_widget', None):
            return None
        try:
            cam_core = getattr(self.camera_widget, '_camera', None)
            if cam_core is None:
                return None
            return getattr(cam_core, '_android_camera', None) or getattr(cam_core, '_camera', None)
        except Exception:
            return None

    def _optimize_camera_params(self):
        if not getattr(self, '_scanner_active', False) or self.sm.current != 'scanner':
            return
        acam = self._get_android_camera()
        if acam is None:
            self._sync_scanner_control_buttons()
            return
        try:
            params = acam.getParameters()
            if params is None:
                return
            params_changed = False
            try:
                f_modes = params.getSupportedFocusModes()
                if f_modes is not None:
                    modes_list = [str(m) for m in f_modes.toArray()]
                    cur_focus = str(params.getFocusMode() or '')
                    if 'continuous-picture' in modes_list and cur_focus != 'continuous-picture':
                        params.setFocusMode('continuous-picture')
                        params_changed = True
                    elif 'continuous-video' in modes_list and cur_focus not in ('continuous-picture', 'continuous-video'):
                        params.setFocusMode('continuous-video')
                        params_changed = True
                    elif 'auto' in modes_list and not cur_focus:
                        params.setFocusMode('auto')
                        params_changed = True
            except Exception:
                pass

            try:
                if params.isZoomSupported():
                    ratios_raw = params.getZoomRatios()
                    self._zoom_ratios = [int(r) for r in ratios_raw.toArray()] if ratios_raw is not None else []
                    max_ratio = max(self._zoom_ratios) if self._zoom_ratios else 100
                    if not self._zoom_initialized:
                        self._zoom_initialized = True
                        if self._current_zoom > 1.0 and self._zoom_ratios and max_ratio >= 150:
                            z_clamped = min(self._current_zoom, max_ratio / 100.0)
                            self._current_zoom = z_clamped
                            target_hundred = int(round(z_clamped * 100))
                            best_idx = min(range(len(self._zoom_ratios)), key=lambda i: abs(self._zoom_ratios[i] - target_hundred))
                            params.setZoom(best_idx)
                            params_changed = True
                        elif max_ratio < 150:
                            self._current_zoom = 1.0
                else:
                    self._zoom_ratios = []
                    self._current_zoom = 1.0
            except Exception:
                pass

            try:
                fl_modes = params.getSupportedFlashModes()
                fl_list = [str(m) for m in fl_modes.toArray()] if fl_modes is not None else []
                self._torch_supported = 'torch' in fl_list
            except Exception:
                self._torch_supported = False

            if params_changed:
                acam.setParameters(params)
        except Exception:
            pass
        finally:
            self._sync_scanner_control_buttons()

    def _trigger_tap_to_focus(self, touch_pos):
        if getattr(self, 'is_scanner_paused', False):
            return
        if getattr(self, '_focus_ring_line', None) and getattr(self, '_focus_ring_color', None):
            self._focus_ring_line.circle = (touch_pos[0], touch_pos[1], dp(26))
            self._focus_ring_color.a = 1.0
            if getattr(self, '_focus_ring_ev', None):
                self._focus_ring_ev.cancel()
            self._focus_ring_ev = Clock.schedule_once(
                lambda dt: setattr(self._focus_ring_color, 'a', 0.0) if getattr(self, '_focus_ring_color', None) else None,
                0.55,
            )
        acam = self._get_android_camera()
        if acam is None:
            return
        try:
            params = acam.getParameters()
            if params is None:
                return
            f_modes = params.getSupportedFocusModes()
            modes_list = [str(m) for m in f_modes.toArray()] if f_modes is not None else []
            if 'auto' in modes_list:
                params.setFocusMode('auto')
                acam.setParameters(params)
            acam.autoFocus(None)

            def _restore_cont(dt):
                c_obj = self._get_android_camera()
                if c_obj is None:
                    return
                try:
                    p2 = c_obj.getParameters()
                    fm2 = p2.getSupportedFocusModes()
                    ml2 = [str(m) for m in fm2.toArray()] if fm2 is not None else []
                    if 'continuous-picture' in ml2:
                        p2.setFocusMode('continuous-picture')
                        c_obj.setParameters(p2)
                except Exception:
                    pass

            Clock.schedule_once(_restore_cont, 0.65)
        except Exception:
            pass

    def _toggle_camera_zoom(self, instance=None):
        acam = self._get_android_camera()
        if acam is None or not getattr(self, '_zoom_ratios', None):
            self.notify('Zoom non disponible sur cet appareil.', 'warning')
            return
        try:
            params = acam.getParameters()
            if params is None or not params.isZoomSupported():
                self.notify('Zoom non supporté.', 'warning')
                return
            max_ratio = max(self._zoom_ratios)
            if max_ratio < 150:
                self.notify('Zoom non supporté.', 'warning')
                return
            if self._current_zoom < 1.4:
                target = min(1.5, max_ratio / 100.0)
            elif self._current_zoom < 1.9 and max_ratio >= 200:
                target = 2.0
            elif self._current_zoom < 2.8 and max_ratio >= 300:
                target = 3.0
            else:
                target = 1.0
            target_hundred = int(round(target * 100))
            best_idx = min(range(len(self._zoom_ratios)), key=lambda i: abs(self._zoom_ratios[i] - target_hundred))
            params.setZoom(best_idx)
            acam.setParameters(params)
            self._current_zoom = target
            if self.store:
                self.store.put('scanner_config', zoom=float(target))
            self._sync_scanner_control_buttons()
        except Exception:
            self.notify('Zoom non disponible.', 'warning')

    def _toggle_camera_torch(self, instance=None):
        if not getattr(self, '_torch_supported', False):
            self.notify('Flash non disponible', 'warning')
            return
        acam = self._get_android_camera()
        if acam is None:
            self.notify('Flash non disponible', 'warning')
            return
        try:
            params = acam.getParameters()
            if params is None:
                return
            self._torch_active = not getattr(self, '_torch_active', False)
            params.setFlashMode('torch' if self._torch_active else 'off')
            acam.setParameters(params)
            self._sync_scanner_control_buttons()
        except Exception:
            self._torch_active = False
            self._sync_scanner_control_buttons()
            self.notify('Flash non disponible', 'warning')

    def _toggle_camera_pause(self, instance=None):
        if not getattr(self, 'camera_widget', None):
            self.notify('Caméra inactive.', 'warning')
            return
        self.is_scanner_paused = not getattr(self, 'is_scanner_paused', False)
        if self.is_scanner_paused:
            if getattr(self, '_torch_active', False):
                self._toggle_camera_torch()
            self.camera_widget.play = False
            self.potential_code = None
            self.consecutive_frames = 0
            if getattr(self, '_laser_color', None):
                self._laser_color.a = 0.0
        else:
            self.scanner_start_time = time.time()
            self.camera_widget.play = True
            self._zoom_initialized = False
            if getattr(self, '_laser_color', None):
                self._laser_color.a = 0.95
            Clock.schedule_once(lambda dt: self._optimize_camera_params(), 0.4)
        self._sync_scanner_control_buttons()

    def _toggle_scanner_sound(self, instance=None):
        self.scanner_sound_enabled = not self.scanner_sound_enabled
        self.store.put(
            'deduction_config',
            amount=self.deduct_amount,
            attraction_name=self.attraction_name,
            auto_deduct=self.auto_deduct_on_scan,
            variable_mode=self.variable_amount_mode,
            sound=self.scanner_sound_enabled,
        )
        self._sync_scanner_sound_ui()

    def _update_camera_preview_layout(self, *args):
        preview_clip = getattr(self, 'preview_clip_ref', None)
        cam_wgt = getattr(self, 'camera_widget', None)
        if not preview_clip or not cam_wgt:
            return
        area_w, area_h = preview_clip.size
        if area_w <= 1 or area_h <= 1:
            return
        tex = getattr(cam_wgt, 'texture', None)
        if tex and tex.size[0] > 0 and tex.size[1] > 0:
            cam_w, cam_h = float(tex.size[0]), float(tex.size[1])
        else:
            res = getattr(cam_wgt, 'resolution', (640, 480))
            cam_w, cam_h = float(res[0]), float(res[1])
        is_android = platform == 'android'
        upright_ratio = (cam_h / cam_w) if is_android else (cam_w / cam_h)
        area_ratio = area_w / area_h
        if area_ratio > upright_ratio:
            disp_w = area_w
            disp_h = area_w / upright_ratio
        else:
            disp_h = area_h
            disp_w = area_h * upright_ratio
        cam_wgt.size_hint = (None, None)
        cam_wgt.size = (disp_h, disp_w) if is_android else (disp_w, disp_h)
        cam_wgt.center = preview_clip.center
        if getattr(self, 'rotation', None):
            self.rotation.origin = cam_wgt.center

    def _update_scan_overlay_geometry(self, *args):
        cam_area = getattr(self, 'cam_area_ref', None)
        if not cam_area or not getattr(self, '_scan_box_line', None):
            return
        x, y = cam_area.pos
        w, h = cam_area.size
        box_sz = min(max(dp(40), w * 0.72), max(dp(40), h * 0.78), dp(240))
        box_w = box_sz
        box_h = box_sz
        box_x = x + (w - box_w) / 2.0
        box_y = y + (h - box_h) / 2.0
        self._scan_box_rect = (box_x, box_y, box_w, box_h)
        self._scan_box_line.rounded_rectangle = (box_x, box_y, box_w, box_h, dp(12))
        if getattr(self, '_laser_rect', None):
            ly = box_y + dp(8) + max(0.0, (box_h - dp(16))) * getattr(self, '_laser_phase', 0.5)
            self._laser_rect.pos = (box_x + dp(8), ly)
            self._laser_rect.size = (max(dp(10), box_w - dp(16)), dp(2))

    def _animate_laser_step(self, dt):
        if getattr(self, 'is_scanner_paused', False) or not getattr(self, '_laser_rect', None):
            return
        rect = getattr(self, '_scan_box_rect', None)
        if not rect:
            return
        box_x, box_y, box_w, box_h = rect
        step = dt * 1.25 * getattr(self, '_laser_dir', 1.0)
        phase = getattr(self, '_laser_phase', 0.0) + step
        if phase >= 1.0:
            phase = 1.0
            self._laser_dir = -1.0
        elif phase <= 0.0:
            phase = 0.0
            self._laser_dir = 1.0
        self._laser_phase = phase
        ly = box_y + dp(8) + max(0.0, (box_h - dp(16))) * phase
        self._laser_rect.pos = (box_x + dp(8), ly)
        self._laser_rect.size = (max(dp(10), box_w - dp(16)), dp(2))

    def _flash_scan_frame(self, is_success: bool):
        if not getattr(self, '_scan_box_color', None):
            return
        if getattr(self, '_flash_reset_ev', None):
            self._flash_reset_ev.cancel()
        self._scan_box_color.rgba = (0.06, 0.72, 0.50, 1.0) if is_success else (0.94, 0.27, 0.27, 1.0)
        self._flash_reset_ev = Clock.schedule_once(
            lambda dt: setattr(self._scan_box_color, 'rgba', (0.20, 0.83, 0.60, 0.92)) if getattr(self, '_scan_box_color', None) else None,
            0.46,
        )

    def _has_open_modal_dialog(self) -> bool:
        for d_attr in ('_var_deduct_dialog', '_active_confirm_dialog', '_active_info_dialog', '_logout_dialog', '_exit_dialog'):
            d = getattr(self, d_attr, None)
            if d and d.parent:
                return True
        return False

    def detect_barcode_frame(self, dt):
        if not self._scanner_active or self.sm.current != 'scanner':
            return
        if getattr(self, 'is_scanner_paused', False) or self.is_detecting_frame or self._is_processing_scan:
            return
        if self._has_open_modal_dialog():
            return
        if not getattr(self, 'camera_widget', None) or not self.camera_widget.texture:
            return
        if time.time() - getattr(self, 'scanner_start_time', 0) < 0.8:
            return
        try:
            tex = self.camera_widget.texture
            raw_pixels = bytes(tex.pixels)
            tex_size = tuple(tex.size)
            color_fmt = str(getattr(tex, 'colorfmt', 'rgba') or 'rgba').upper()
            if not raw_pixels or tex_size[0] <= 0 or tex_size[1] <= 0:
                return
            self.is_detecting_frame = True
            sid = self._scanner_session_id
            threading.Thread(
                target=self._decode_frame_worker,
                args=(raw_pixels, tex_size, color_fmt, sid),
                daemon=True,
            ).start()
        except Exception:
            self.is_detecting_frame = False

    def _detect_frame_target(self, img: Image.Image) -> tuple:
        vw, vh = img.size
        self._frame_scan_tick = getattr(self, '_frame_scan_tick', 0) + 1
        if vw < 320 or vh < 240 or (self._frame_scan_tick % 3 == 0):
            return img, False
        roi_w = max(160, int(vw * 0.86))
        roi_h = max(160, int(vh * 0.68))
        sx = max(0, (vw - roi_w) // 2)
        sy = max(0, (vh - roi_h) // 2)
        ex = min(vw, sx + roi_w)
        ey = min(vh, sy + roi_h)
        return img.crop((sx, sy, ex, ey)), True

    def _pick_best_detected_code(self, bcs, is_roi: bool, surf_w: int, surf_h: int):
        if not bcs:
            return None
        center_x = surf_w / 2.0
        center_y = surf_h / 2.0
        best = None
        best_dist = float('inf')

        for b in bcs:
            raw_data = getattr(b, 'data', None)
            if not raw_data:
                continue
            fmt_str = str(getattr(b, 'type', '') or '').lower()
            if 'qr' not in fmt_str:
                continue
            rect = getattr(b, 'rect', None)
            if rect and rect.width > 0 and rect.height > 0:
                if rect.width < 18 or rect.height < 18:
                    continue
                bx = rect.left + rect.width / 2.0
                by = rect.top + rect.height / 2.0
                dist = math.hypot(bx - center_x, by - center_y)
                if dist < best_dist:
                    best_dist = dist
                    best = b
            elif best is None:
                best = b

        if best is None:
            return None
        code_str = best.data.decode('utf-8', errors='ignore').strip()
        fmt_str = str(getattr(best, 'type', '') or '')
        return (code_str, fmt_str) if code_str else None

    def _decode_frame_worker(self, raw_pixels: bytes, tex_size: tuple, color_fmt: str, session_id: int):
        try:
            if session_id != self._scanner_session_id:
                return
            mode = 'RGB' if color_fmt == 'RGB' else 'RGBA'
            img = Image.frombytes(mode=mode, size=tex_size, data=raw_pixels).convert('L')
            if platform == 'android':
                img = img.transpose(Image.ROTATE_270)
            target_img, is_roi = self._detect_frame_target(img)
            qr_syms = self._get_qr_zbar_symbols()
            bcs = zbar_decode(target_img, symbols=qr_syms) if qr_syms else zbar_decode(target_img)
            picked = self._pick_best_detected_code(bcs, is_roi, target_img.size[0], target_img.size[1])
            if not picked and session_id == self._scanner_session_id:
                flipped_img = target_img.transpose(Image.FLIP_LEFT_RIGHT)
                qr_candidates = [flipped_img]
                try:
                    tick = getattr(self, '_frame_scan_tick', 0)
                    if tick % 2 == 0:
                        qr_candidates.append(ImageOps.autocontrast(target_img, cutoff=2))
                    else:
                        qr_candidates.append(ImageOps.autocontrast(flipped_img, cutoff=2))
                    if tick % 4 == 2:
                        qr_candidates.append(ImageOps.invert(target_img))
                    elif tick % 4 == 3:
                        qr_candidates.append(ImageOps.invert(flipped_img))
                except Exception:
                    pass
                for cand in qr_candidates:
                    if session_id != self._scanner_session_id:
                        return
                    qr_bcs = zbar_decode(cand, symbols=qr_syms) if qr_syms else zbar_decode(cand)
                    picked = self._pick_best_detected_code(qr_bcs, False, cand.size[0], cand.size[1])
                    if picked:
                        break
            if picked and session_id == self._scanner_session_id:
                code_str, fmt_str = picked
                Clock.schedule_once(lambda dt, c=code_str, f=fmt_str, sid=session_id: self._on_barcode_detected(c, f, sid), 0)
        except Exception:
            pass
        finally:
            self.is_detecting_frame = False

    def _evaluate_qr_code(self, code: str, format_str: str) -> dict:
        if not code:
            return {'valid': False, 'is_qr': False}
        fmt = str(format_str or '').lower()
        if 'qr' not in fmt:
            return {'valid': False, 'is_qr': False}
        return {'valid': 1 <= len(code) <= 1024, 'is_qr': True}

    def _on_barcode_detected(self, raw_code: str, format_str: str, session_id: int):
        if session_id != getattr(self, '_scanner_session_id', 0) or not self._scanner_active:
            return
        if self.sm.current != 'scanner' or getattr(self, 'is_scanner_paused', False) or self._has_open_modal_dialog() or self._is_processing_scan:
            return

        clean_code = re.sub(r'[\r\n\t\x00-\x1f\x7f]', '', str(raw_code or '')).strip()
        if not clean_code:
            return

        check = self._evaluate_qr_code(clean_code, format_str)
        if not check['valid']:
            return

        now = time.time()
        if clean_code == getattr(self, 'potential_code', None) and (now - getattr(self, '_consensus_ts', 0.0)) <= 0.95:
            self.consecutive_frames = getattr(self, 'consecutive_frames', 0) + 1
        else:
            self.potential_code = clean_code
            self.consecutive_frames = 1
        self._consensus_ts = now

        if self.consecutive_frames < 2:
            return

        cooldowns = getattr(self, '_card_cooldowns', {})
        if len(cooldowns) > 200:
            cooldowns = {k: v for k, v in cooldowns.items() if v > now}
            self._card_cooldowns = cooldowns

        blocked_until = cooldowns.get(clean_code, 0.0)
        if now < blocked_until:
            self.potential_code = None
            self.consecutive_frames = 0
            rem_sec = max(1, int(math.ceil(blocked_until - now)))
            dup_alerts = getattr(self, '_dup_alert_times', {})
            if (now - dup_alerts.get(clean_code, 0.0)) >= 2.5:
                dup_alerts[clean_code] = now
                self._dup_alert_times = dup_alerts
                self._flash_scan_frame(False)
                if self.scanner_sound_enabled:
                    self.play_sound('duplicate')
                self.notify(f'Carte déjà scannée — attendez {rem_sec} s.', 'warning')
            return

        if (now - getattr(self, '_last_any_scan_time', 0.0)) < 0.6:
            return

        self._last_scanned_code = clean_code
        self.last_scan_time = now
        self._last_any_scan_time = now
        self.potential_code = None
        self.consecutive_frames = 0

        self._process_card_scan(clean_code)

    def _process_card_scan(self, card_code: str):
        if self._is_processing_scan or not self.is_seller_mode:
            return
        now = time.time()
        cooldowns = getattr(self, '_card_cooldowns', {})
        if now < cooldowns.get(card_code, 0.0):
            return
        if not self.is_server_reachable:
            cooldowns[card_code] = now + 2.5
            self._card_cooldowns = cooldowns
            self._flash_scan_frame(False)
            if self.scanner_sound_enabled:
                self.play_sound('error')
            self.notify('Serveur hors ligne : opération impossible.', 'error')
            return
        if self.variable_amount_mode:
            self._start_variable_card_deduction(card_code)
            return
        if self.deduct_amount <= 0:
            cooldowns[card_code] = now + 2.5
            self._card_cooldowns = cooldowns
            self.notify("Aucun tarif configuré. Contactez l'administrateur.", 'warning')
            return
        if not self.auto_deduct_on_scan:
            self._confirm_card_deduction(card_code)
            return
        self._execute_card_deduction(card_code)

    def _confirm_card_deduction(self, card_code: str):
        self._is_processing_scan = True

        def _ok(res):
            if isinstance(res, dict) and res.get('status') == 'success':
                card = res.get('card', {})
                bal = FinancialEngine.to_decimal(card.get('balance', 0))
                holder = card.get('holder_name') or '-'
                msg = (
                    f"Carte : {card_code} ({holder})\n"
                    f"Solde actuel : {FinancialEngine.format_da(bal)}\n\n"
                    f"Déduire {FinancialEngine.format_da(self.deduct_amount)} pour « {self.attraction_name} » ?"
                )

                def _on_cancel():
                    self._is_processing_scan = False
                    self._card_cooldowns[card_code] = time.time() + 2.0

                self._ui_confirm_dialog(
                    'Confirmer la déduction',
                    msg,
                    confirm_text=f'DÉDUIRE -{FinancialEngine.format_da(self.deduct_amount)}',
                    icon='credit-card-minus',
                    accent_color=(0.09, 0.44, 0.84, 1),
                    soft_bg=(0.94, 0.97, 1, 1),
                    on_confirm=lambda: self._execute_card_deduction(card_code),
                    on_cancel=_on_cancel,
                )
            else:
                self._on_deduct_result(False, card_code, {'message': 'Carte non enregistrée.'})

        def _err(sc, em, data):
            self._on_deduct_result(False, card_code, {'message': em})

        self._api_request_async('GET', f"/api/card/{urllib.parse.quote(card_code, safe='')}", on_success=_ok, on_error=_err)

    def _start_variable_card_deduction(self, card_code: str):
        self._is_processing_scan = True
        self.notify(f'Lecture carte {card_code}...', 'info')

        def _ok(res):
            if not self._scanner_active or self.sm.current != 'scanner':
                self._is_processing_scan = False
                return
            if isinstance(res, dict) and res.get('status') == 'success':
                card = res.get('card', {})
                cur_bal = FinancialEngine.to_decimal(card.get('balance', 0))
                if cur_bal <= 0:
                    self._on_deduct_result(False, card_code, {'message': f'Solde insuffisant ({FinancialEngine.format_da(cur_bal)}).'})
                    return
                self._open_variable_deduction_dialog(card_code, card)
            else:
                self._on_deduct_result(False, card_code, {'message': 'Carte non enregistrée.'})

        def _err(sc, em, data):
            self._on_deduct_result(False, card_code, {'message': em})

        self._api_request_async('GET', f"/api/card/{urllib.parse.quote(card_code, safe='')}", on_success=_ok, on_error=_err)

    def _open_variable_deduction_dialog(self, card_code: str, card: dict):
        if getattr(self, '_var_deduct_dialog', None):
            try:
                self._var_deduct_dialog.dismiss()
            except Exception:
                pass

        cur_bal = FinancialEngine.to_decimal(card.get('balance', 0))
        holder = str(card.get('holder_name') or 'Sans titulaire')

        panel_h = min(dp(680), Window.height * 0.88)
        content = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            height=panel_h,
            spacing=dp(8),
            padding=[0, dp(2), 0, 0],
        )

        hdr_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(54),
            radius=[14],
            elevation=0,
            md_bg_color=(0.94, 0.97, 1, 1),
            line_color=(0.76, 0.86, 0.97, 1),
            line_width=1,
            padding=[dp(10), 0],
            spacing=dp(10),
        )
        hdr_card.add_widget(self._ui_icon_pill('ferris-wheel', (1, 1, 1, 0.95), (0.05, 0.32, 0.76, 1), size_dp=36, radius=10, icon_size='19sp'))
        h_box = MDBoxLayout(orientation='vertical', pos_hint={'center_y': 0.5}, spacing=dp(1))
        h_box.add_widget(self._ui_wrap_label(f'Carte : {card_code}', font_style='Subtitle2', bold=True, theme_color='Primary', min_h=18, font_size='13.5sp'))
        h_box.add_widget(self._ui_wrap_label(f'{holder} • {self.attraction_name}', font_style='Caption', theme_color='Secondary', min_h=15, font_size='11.5sp'))
        hdr_card.add_widget(h_box)
        content.add_widget(hdr_card)

        bal_pill = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(38),
            radius=[10],
            elevation=0,
            md_bg_color=(0.90, 0.98, 0.92, 1),
            line_color=(0.04, 0.58, 0.22, 0.30),
            line_width=1,
            padding=[dp(12), 0],
        )
        bal_pill.add_widget(MDLabel(text='Solde disponible :', font_name='ArabicFont', font_size='12sp', bold=True, theme_text_color='Custom', text_color=(0.04, 0.44, 0.17, 1), halign='left', valign='middle', size_hint_x=0.52))
        bal_pill.add_widget(MDLabel(text=FinancialEngine.format_da(cur_bal), font_name='ArabicFont', font_size='14.5sp', bold=True, theme_text_color='Custom', text_color=(0.03, 0.50, 0.18, 1), halign='right', valign='middle', size_hint_x=0.48))
        content.add_widget(bal_pill)

        display_card = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            height=dp(88),
            radius=[14],
            elevation=0,
            md_bg_color=(0.97, 0.99, 1, 1),
            line_color=(0.09, 0.44, 0.84, 0.45),
            line_width=1.4,
            padding=[dp(12), dp(6), dp(8), dp(6)],
            spacing=dp(4),
        )
        disp_top = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(46), spacing=dp(8))
        lbl_title_amt = MDLabel(
            text='Montant :',
            font_name='ArabicFont',
            font_size='12sp',
            bold=True,
            theme_text_color='Secondary',
            halign='left',
            valign='middle',
            size_hint_x=None,
            width=dp(68),
        )
        lbl_amt_display = MDLabel(
            text=f'0 {CURRENCY_SYM}',
            font_name='ArabicFont',
            font_size='25sp',
            bold=True,
            theme_text_color='Custom',
            text_color=(0.55, 0.60, 0.68, 1),
            halign='right',
            valign='middle',
            max_lines=1,
            size_hint_x=1,
        )

        def _fit_amt_display(*_):
            w = float(lbl_amt_display.width or 0)
            if w <= 2:
                return
            cur_sp, min_sp = 25.0, 15.0
            lbl_amt_display.shorten = False
            lbl_amt_display.text_size = (None, None)
            lbl_amt_display.font_size = f'{cur_sp}sp'
            lbl_amt_display.texture_update()
            while float(lbl_amt_display.texture_size[0] or 0) > w and cur_sp > min_sp:
                cur_sp = max(min_sp, cur_sp - 1.0)
                lbl_amt_display.font_size = f'{cur_sp}sp'
                lbl_amt_display.texture_update()
            lbl_amt_display.text_size = (w, dp(46))

        lbl_amt_display.bind(width=_fit_amt_display, text=_fit_amt_display)

        btn_clear_amt = self._ui_icon_pill(
            'close-circle-outline',
            (1, 0.93, 0.93, 1),
            (0.82, 0.14, 0.14, 1),
            size_dp=36,
            radius=10,
            icon_size='19sp',
            clickable=True,
        )
        disp_top.add_widget(lbl_title_amt)
        disp_top.add_widget(lbl_amt_display)
        disp_top.add_widget(btn_clear_amt)
        display_card.add_widget(disp_top)
        display_card.add_widget(MDSeparator(height=dp(1), color=(0.09, 0.44, 0.84, 0.15)))

        preview_lbl = MDLabel(
            text='Saisissez le montant à déduire',
            font_name='ArabicFont',
            font_size='12sp',
            bold=True,
            halign='center',
            valign='middle',
            size_hint_y=1,
            theme_text_color='Custom',
            text_color=(0.35, 0.40, 0.48, 1),
            max_lines=1,
            shorten=True,
        )
        preview_lbl.bind(width=lambda inst, w: setattr(inst, 'text_size', (max(1, w), None)))
        display_card.add_widget(preview_lbl)
        content.add_widget(display_card)

        state = {'submitted': False, 'raw': ''}
        dlg_ref = {'dlg': None}

        def _refresh_display():
            raw = state['raw']
            if not raw:
                lbl_amt_display.text = f'0 {CURRENCY_SYM}'
                lbl_amt_display.text_color = (0.55, 0.60, 0.68, 1)
                display_card.line_color = (0.09, 0.44, 0.84, 0.45)
                display_card.md_bg_color = (0.97, 0.99, 1, 1)
                preview_lbl.text_color = (0.35, 0.40, 0.48, 1)
                preview_lbl.text = 'Saisissez le montant à déduire'
                return

            lbl_amt_display.text = f'{raw} {CURRENCY_SYM}'
            clean_num = raw.rstrip('.')
            amt = FinancialEngine.to_decimal(clean_num) if clean_num else Decimal('0')
            if amt <= 0:
                lbl_amt_display.text_color = (0.09, 0.44, 0.84, 1)
                display_card.line_color = (0.09, 0.44, 0.84, 0.55)
                display_card.md_bg_color = (0.97, 0.99, 1, 1)
                preview_lbl.text_color = (0.35, 0.40, 0.48, 1)
                preview_lbl.text = 'Montant en cours de saisie...'
                return
            if amt > MAX_SINGLE_OP_AMOUNT:
                lbl_amt_display.text_color = (0.82, 0.14, 0.14, 1)
                display_card.line_color = (0.82, 0.14, 0.14, 0.70)
                display_card.md_bg_color = (1, 0.95, 0.95, 1)
                preview_lbl.text_color = (0.82, 0.14, 0.14, 1)
                preview_lbl.text = f'Max autorisé : {FinancialEngine.format_da(MAX_SINGLE_OP_AMOUNT)}'
                return
            nb = cur_bal - amt
            if nb < 0:
                lbl_amt_display.text_color = (0.82, 0.14, 0.14, 1)
                display_card.line_color = (0.82, 0.14, 0.14, 0.70)
                display_card.md_bg_color = (1, 0.95, 0.95, 1)
                preview_lbl.text_color = (0.82, 0.14, 0.14, 1)
                preview_lbl.text = f'Solde insuffisant (Max : {FinancialEngine.format_da(cur_bal)})'
            elif amt > HIGH_AMOUNT_WARNING_LIMIT:
                lbl_amt_display.text_color = (0.85, 0.42, 0.0, 1)
                display_card.line_color = (0.85, 0.42, 0.0, 0.70)
                display_card.md_bg_color = (1, 0.97, 0.92, 1)
                preview_lbl.text_color = (0.85, 0.42, 0.0, 1)
                preview_lbl.text = f'(!) > 1 000 DA  •  Nouveau solde : {FinancialEngine.format_da(nb)}'
            else:
                lbl_amt_display.text_color = (0.04, 0.50, 0.20, 1)
                display_card.line_color = (0.04, 0.58, 0.22, 0.65)
                display_card.md_bg_color = (0.94, 0.99, 0.95, 1)
                preview_lbl.text_color = (0.04, 0.54, 0.20, 1)
                preview_lbl.text = f'Nouveau solde : {FinancialEngine.format_da(nb)}'

        def _set_raw(val_str: str):
            state['raw'] = str(val_str or '')
            _refresh_display()

        def _on_key_press(k: str):
            cur = state['raw']
            if k == 'CLEAR':
                state['raw'] = ''
                _refresh_display()
                return
            if k == 'BKSP':
                state['raw'] = cur[:-1]
                _refresh_display()
                return
            if k == '.':
                if '.' in cur:
                    return
                candidate = '0.' if not cur else (cur + '.')
            else:
                candidate = k if cur == '0' else (cur + k)
            if re.fullmatch(r'(?:0(?:\.\d{0,2})?|[1-9]\d{0,4}(?:\.\d{0,2})?)', candidate) is None:
                return
            state['raw'] = candidate
            _refresh_display()

        btn_clear_amt.bind(on_release=lambda *a: _on_key_press('CLEAR'))

        chips = MDBoxLayout(orientation='horizontal', spacing=dp(6), size_hint=(1, None), height=dp(36))
        for val in (50, 100, 200, 500, 1000):
            chips.add_widget(
                self._ui_card_btn(
                    str(val),
                    (0.90, 0.95, 1, 1),
                    text_color=(0.09, 0.44, 0.84, 1),
                    height=36,
                    radius=9,
                    font_size='12.5sp',
                    border_color=(0.76, 0.86, 0.97, 1),
                    on_release=lambda x, v=val: _set_raw(str(v)),
                )
            )
        content.add_widget(chips)

        keypad_card = MDCard(
            orientation='vertical',
            size_hint=(1, 1),
            radius=[14],
            elevation=0,
            md_bg_color=(0.94, 0.96, 0.99, 1),
            line_color=(0.82, 0.88, 0.96, 1),
            line_width=1,
            padding=dp(6),
        )
        keypad_grid = MDGridLayout(cols=3, spacing=dp(6), size_hint=(1, 1))

        def _make_pad_key(key_code: str):
            is_bksp = key_code == 'BKSP'
            is_dot = key_code == '.'
            bg_c = (1, 0.93, 0.93, 1) if is_bksp else ((0.91, 0.95, 1, 1) if is_dot else (1, 1, 1, 1))
            bd_c = (0.94, 0.76, 0.76, 1) if is_bksp else ((0.76, 0.85, 0.97, 1) if is_dot else (0.84, 0.88, 0.94, 1))
            fg_c = (0.82, 0.14, 0.14, 1) if is_bksp else ((0.09, 0.44, 0.84, 1) if is_dot else (0.08, 0.14, 0.26, 1))
            key_card = MDCard(
                size_hint=(1, 1),
                radius=[11],
                elevation=0,
                md_bg_color=bg_c,
                line_color=bd_c,
                line_width=1,
                ripple_behavior=True,
                on_release=lambda x, kc=key_code: _on_key_press(kc),
            )
            if is_bksp:
                fl = MDFloatLayout()
                fl.add_widget(
                    MDIcon(
                        icon='backspace-outline',
                        theme_text_color='Custom',
                        text_color=fg_c,
                        font_size='22sp',
                        size_hint=(None, None),
                        size=(dp(26), dp(26)),
                        halign='center',
                        valign='middle',
                        pos_hint={'center_x': 0.5, 'center_y': 0.5},
                    )
                )
                key_card.add_widget(fl)
            else:
                key_card.add_widget(
                    MDLabel(
                        text=key_code,
                        font_name='ArabicFont',
                        font_size='21sp',
                        bold=True,
                        theme_text_color='Custom',
                        text_color=fg_c,
                        halign='center',
                        valign='middle',
                    )
                )
            return key_card

        for k_code in ('1', '2', '3', '4', '5', '6', '7', '8', '9', '.', '0', 'BKSP'):
            keypad_grid.add_widget(_make_pad_key(k_code))

        keypad_card.add_widget(keypad_grid)
        content.add_widget(keypad_card)

        def _commit_deduct(amt_dec: Decimal):
            state['submitted'] = True
            Window.release_all_keyboards()
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()
            amt_payload = int(amt_dec) if amt_dec == amt_dec.to_integral_value() else float(amt_dec)
            self._execute_card_deduction(card_code, custom_amount=amt_payload)

        def _submit(*_):
            raw = (state['raw'] or '').strip()
            if not raw:
                display_card.line_color = (0.82, 0.14, 0.14, 0.8)
                self.notify('Veuillez saisir un montant.', 'error')
                return
            if re.fullmatch(r'(?:0(?:\.\d{1,2})?|[1-9]\d{0,4}(?:\.\d{1,2})?)', raw) is None:
                display_card.line_color = (0.82, 0.14, 0.14, 0.8)
                self.notify('Montant invalide (ex : 100, 250, 500).', 'error')
                return

            amt_dec = FinancialEngine.to_decimal(raw).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            if amt_dec <= 0:
                display_card.line_color = (0.82, 0.14, 0.14, 0.8)
                self.notify('Le montant doit être supérieur à 0 DA.', 'error')
                return

            if amt_dec > MAX_SINGLE_OP_AMOUNT:
                display_card.line_color = (0.82, 0.14, 0.14, 0.8)
                if self.scanner_sound_enabled:
                    self.play_sound('error')
                self._ui_info_dialog(
                    'Montant refusé',
                    f'Le montant saisi ({FinancialEngine.format_da(amt_dec)}) est trop élevé.\nMaximum autorisé : {FinancialEngine.format_da(MAX_SINGLE_OP_AMOUNT)}.',
                    icon='alert-octagon-outline',
                )
                return

            if amt_dec > cur_bal:
                display_card.line_color = (0.82, 0.14, 0.14, 0.8)
                if self.scanner_sound_enabled:
                    self.play_sound('error')
                self._ui_info_dialog(
                    'Solde insuffisant',
                    f'Montant demandé : {FinancialEngine.format_da(amt_dec)}\nSolde disponible : {FinancialEngine.format_da(cur_bal)}.',
                    icon='cash-remove',
                )
                return

            if amt_dec > HIGH_AMOUNT_WARNING_LIMIT:
                if self.scanner_sound_enabled:
                    self.play_sound('error')
                self._ui_confirm_dialog(
                    'Avertissement — Montant élevé',
                    (
                        f'Attention : le montant saisi dépasse {FinancialEngine.format_da(HIGH_AMOUNT_WARNING_LIMIT)} !\n\n'
                        f'Carte : {card_code}\n'
                        f'Montant à déduire : {FinancialEngine.format_da(amt_dec)}\n\n'
                        'Vérifiez bien le montant avant de confirmer.'
                    ),
                    confirm_text='CONFIRMER',
                    cancel_text='MODIFIER',
                    icon='alert-outline',
                    accent_color=(0.85, 0.42, 0.0, 1),
                    soft_bg=(1, 0.96, 0.90, 1),
                    on_confirm=lambda: _commit_deduct(amt_dec),
                )
                return

            _commit_deduct(amt_dec)

        def _on_cancel(*_):
            Window.release_all_keyboards()
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()

        def _on_dismiss(*_):
            if self._var_deduct_dialog is dlg_ref['dlg']:
                self._var_deduct_dialog = None
            if not state['submitted']:
                self._is_processing_scan = False
                self._card_cooldowns[card_code] = time.time() + 2.0

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(48))
        btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.40, height=48, on_release=_on_cancel))
        btns.add_widget(self._ui_card_btn('DÉDUIRE', (0.04, 0.62, 0.25, 1), icon='check-circle-outline', size_hint_x=0.60, height=48, elevation=1, on_release=_submit))
        content.add_widget(btns)

        dlg = MDDialog(title='', type='custom', content_cls=content, size_hint=(0.96, None), radius=[20, 20, 20, 20], buttons=[])
        dlg_ref['dlg'] = dlg
        dlg.bind(on_dismiss=_on_dismiss)
        self._var_deduct_dialog = dlg
        self._fit_dialog(dlg, top_pad=10, side_pad=12, bottom_pad=10, spacer_top=0)
        dlg.open()

    def _execute_card_deduction(self, card_code: str, custom_amount=None):
        self._is_processing_scan = True
        deduct_val = custom_amount if custom_amount is not None else self.deduct_amount
        cooldowns = getattr(self, '_card_cooldowns', {})
        cooldowns[card_code] = time.time() + 15.0
        self._card_cooldowns = cooldowns
        self.notify(f'Validation carte {card_code}...', 'info')

        payload = {
            'card_code': card_code,
            'amount': deduct_val,
            'attraction_name': self.attraction_name,
            'user_name': self.current_user_name,
            'note': f'Scan mobile ({self.attraction_name})',
        }

        def _ok(res):
            ok = isinstance(res, dict) and res.get('status') == 'success'
            self._on_deduct_result(ok, card_code, res if isinstance(res, dict) else {}, expected_amount=deduct_val)

        def _err(sc, em, data):
            self._on_deduct_result(False, card_code, {'message': em}, expected_amount=deduct_val)

        self._api_request_async('POST', '/api/card/deduct', payload=payload, on_success=_ok, on_error=_err, timeout=(2.5, 6.0))

    @mainthread
    def _on_deduct_result(self, ok: bool, card_code: str, res: dict, expected_amount=None):
        self._is_processing_scan = False
        now = time.time()
        midnight_ts, today_str = self._today_midnight_bounds()
        now_str = datetime.now().strftime('%H:%M:%S')
        cooldown_sec = getattr(self, 'same_card_cooldown', 5.0)
        cur_scope = self._scanner_history_scope()

        kept = [it for it in self.session_scans if self._is_entry_for_today(it, midnight_ts, today_str, now)]
        if len(kept) != len(self.session_scans):
            self.session_scans = kept
            self.session_deducted_total = sum(
                (FinancialEngine.to_decimal(it.get('deducted_val', 0)) for it in self.session_scans if it.get('ok')),
                Decimal('0'),
            )
            if hasattr(self, 'scan_list_widget') and self.scan_list_widget:
                self.scan_list_widget.clear_widgets()
                for it in reversed(self.session_scans[:300]):
                    self._prepend_session_scan_card(it, update_totals=False)
                self.lbl_scan_count.text = f'Passages : {len(self.session_scans)}'
                self.lbl_scan_total.text = f'Total déduit : {FinancialEngine.format_da(self.session_deducted_total)}'

        cooldowns = getattr(self, '_card_cooldowns', {})
        dup_alerts = getattr(self, '_dup_alert_times', {})
        dup_alerts[card_code] = now
        self._dup_alert_times = dup_alerts

        fallback_amt = expected_amount if expected_amount is not None else self.deduct_amount

        if ok:
            cooldowns[card_code] = now + cooldown_sec
            self._card_cooldowns = cooldowns
            self._flash_scan_frame(True)
            if self.scanner_sound_enabled:
                self.play_sound('success')
            ded = FinancialEngine.to_decimal(res.get('deducted_amount', fallback_amt))
            bal_after = FinancialEngine.to_decimal(res.get('balance_after', 0))
            holder = res.get('holder_name') or ''
            self.session_deducted_total += ded
            h_txt = f' • {holder}' if holder else ''
            entry = {
                'ok': True,
                'ts': now,
                'date': today_str,
                'time': now_str,
                'code': card_code,
                'amount': f'-{FinancialEngine.format_da(ded)}',
                'deducted_val': str(ded),
                'msg': f'Solde : {FinancialEngine.format_da(bal_after)}{h_txt}',
                'park': self.park_name,
                'user': self.current_user_name,
                'scope': cur_scope,
            }
            self.notify(f'Validé : -{FinancialEngine.format_da(ded)} • Solde : {FinancialEngine.format_da(bal_after)}', 'success')
        else:
            cooldowns[card_code] = now + 3.0
            self._card_cooldowns = cooldowns
            self._flash_scan_frame(False)
            if self.scanner_sound_enabled:
                self.play_sound('error')
            err_msg = ServerProtocol.translate_server_error_fr(res.get('message', 'Opération refusée.'))
            entry = {
                'ok': False,
                'ts': now,
                'date': today_str,
                'time': now_str,
                'code': card_code,
                'amount': 'Refusé',
                'deducted_val': '0',
                'msg': err_msg,
                'park': self.park_name,
                'user': self.current_user_name,
                'scope': cur_scope,
            }
            self.notify(f'Refusé ({card_code}) : {err_msg}', 'error')

        self.session_scans.insert(0, entry)
        self._save_scanner_history()
        self._prepend_session_scan_card(entry)

    def _prepend_session_scan_card(self, it: dict, update_totals: bool = True):
        if update_totals:
            self.lbl_scan_count.text = f'Passages : {len(self.session_scans)}'
            self.lbl_scan_total.text = f'Total déduit : {FinancialEngine.format_da(self.session_deducted_total)}'

        is_ok = it['ok']
        card = MDCard(
            orientation='horizontal',
            size_hint_y=None,
            height=dp(64),
            padding=[dp(10), dp(8)],
            spacing=dp(8),
            radius=[12],
            elevation=0,
            md_bg_color=(0.96, 1.0, 0.97, 1) if is_ok else (1.0, 0.96, 0.96, 1),
            line_color=(0.74, 0.91, 0.79, 1) if is_ok else (0.95, 0.78, 0.78, 1),
            line_width=1,
        )
        card.add_widget(
            MDIcon(
                icon='check-circle' if is_ok else 'close-circle',
                theme_text_color='Custom',
                text_color=(0.04, 0.62, 0.25, 1) if is_ok else (0.82, 0.14, 0.14, 1),
                font_size='21sp',
                size_hint=(None, None),
                size=(dp(22), dp(22)),
                pos_hint={'center_y': 0.5},
            )
        )

        box = MDBoxLayout(
            orientation='vertical',
            size_hint_x=1,
            size_hint_y=None,
            adaptive_height=True,
            pos_hint={'center_y': 0.5},
            spacing=dp(3),
        )
        top_l = self._ui_wrap_label(
            f"Carte {it['code']}  •  {it['time']}",
            font_style='Caption',
            bold=True,
            theme_color='Primary',
            min_h=18,
            font_size='12.5sp',
        )
        sub_l = self._ui_wrap_label(
            it['msg'],
            font_style='Caption',
            bold=False,
            theme_color='Secondary',
            min_h=17,
            font_size='11.5sp',
        )
        box.add_widget(top_l)
        box.add_widget(sub_l)
        box.bind(height=lambda inst, h: setattr(card, 'height', max(dp(64), h + dp(16))))
        card.add_widget(box)

        pill = MDCard(
            size_hint=(None, None),
            size=(dp(100), dp(30)),
            radius=[8],
            elevation=0,
            md_bg_color=(0.88, 0.97, 0.91, 1) if is_ok else (1, 0.91, 0.91, 1),
            padding=[dp(4), 0],
            pos_hint={'center_y': 0.5},
        )
        pill_lbl = MDLabel(
            text=it['amount'],
            font_name='ArabicFont',
            font_size='11.5sp',
            bold=True,
            theme_text_color='Custom',
            text_color=(0.04, 0.55, 0.20, 1) if is_ok else (0.80, 0.14, 0.14, 1),
            halign='center',
            valign='middle',
            max_lines=1,
        )
        pill_lbl.bind(size=lambda inst, sz: setattr(inst, 'text_size', (max(1, sz[0]), sz[1])))
        pill.add_widget(pill_lbl)
        card.add_widget(pill)

        self.scan_list_widget.add_widget(card, index=len(self.scan_list_widget.children))
        while len(self.scan_list_widget.children) > 300:
            self.scan_list_widget.remove_widget(self.scan_list_widget.children[0])

    def open_deduction_settings_dialog(self, instance=None, reopen_ip_settings: bool = False):
        if self.is_seller_mode:
            return
        if getattr(self, 'deduct_cfg_dialog', None):
            try:
                self.deduct_cfg_dialog.dismiss()
            except Exception:
                pass

        content = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, adaptive_height=True, padding=[0, dp(4), 0, 0])
        card_cfg = self._ui_section_card((0.96, 0.98, 1, 1), (0.82, 0.89, 0.97, 1), 'ferris-wheel', 'Tarif - Scan QR')
        amt_tf = MDTextField(text=str(self.deduct_amount), hint_text=f'Montant à déduire par scan ({CURRENCY_SYM}) *', input_type='number', icon_right='minus-circle-outline')
        amt_tf.input_filter = lambda sub, undo: self._amount_input_filter(amt_tf, sub, undo, allow_decimal=False)
        attr_tf = SmartTextField(text=self.attraction_name, hint_text='Nom du Manège / Zone *', icon_right='tag-text-outline')
        card_cfg.add_widget(amt_tf)
        card_cfg.add_widget(attr_tf)

        chips_row = MDBoxLayout(orientation='horizontal', spacing=dp(6), size_hint=(1, None), height=dp(36))
        for val in (50, 100, 150, 200, 300, 500):
            chips_row.add_widget(self._ui_card_btn(str(val), (0.90, 0.95, 1, 1), text_color=(0.09, 0.44, 0.84, 1), height=36, radius=9, font_size='12sp', on_release=lambda x, v=val: setattr(amt_tf, 'text', str(v))))
        card_cfg.add_widget(chips_row)
        content.add_widget(card_cfg)

        var_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(52),
            radius=[12],
            elevation=0,
            md_bg_color=(0.94, 0.97, 1, 1) if self.variable_amount_mode else (0.97, 0.98, 0.99, 1),
            line_color=(0.09, 0.44, 0.84, 0.55) if self.variable_amount_mode else (0.86, 0.89, 0.94, 1),
            line_width=1.1,
            padding=[dp(12), dp(4), dp(4), dp(4)],
            spacing=dp(8),
        )
        var_txt_box = MDBoxLayout(orientation='vertical', size_hint_x=1, adaptive_height=True, pos_hint={'center_y': 0.5}, spacing=dp(1))
        var_txt_box.add_widget(self._ui_wrap_label('Mode Services', font_style='Body2', bold=True, theme_color='Primary', min_h=18))
        var_txt_box.add_widget(self._ui_wrap_label('Saisir le montant après le scan', font_style='Caption', theme_color='Secondary', min_h=15))
        var_chk = MDCheckbox(active=self.variable_amount_mode, size_hint=(None, None), size=(dp(38), dp(38)), pos_hint={'center_y': 0.5})
        var_card.add_widget(var_txt_box)
        var_card.add_widget(var_chk)
        content.add_widget(var_card)

        auto_row = MDBoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(42), spacing=dp(8), padding=[dp(4), 0])
        auto_chk = MDCheckbox(active=self.auto_deduct_on_scan, size_hint=(None, None), size=(dp(38), dp(38)), pos_hint={'center_y': 0.5})
        auto_row.add_widget(MDLabel(text='Déduction automatique dès le scan QR', font_style='Body2', bold=True, valign='middle'))
        auto_row.add_widget(auto_chk)
        content.add_widget(auto_row)

        def _sync_var_mode_ui(inst=None, is_var=False):
            amt_tf.disabled = bool(is_var)
            amt_tf.error = False
            chips_row.disabled = bool(is_var)
            chips_row.opacity = 0.42 if is_var else 1.0
            auto_chk.disabled = bool(is_var)
            auto_row.opacity = 0.42 if is_var else 1.0
            var_card.md_bg_color = (0.94, 0.97, 1, 1) if is_var else (0.97, 0.98, 0.99, 1)
            var_card.line_color = (0.09, 0.44, 0.84, 0.55) if is_var else (0.86, 0.89, 0.94, 1)

        var_chk.bind(active=_sync_var_mode_ui)
        _sync_var_mode_ui(None, self.variable_amount_mode)

        dlg_ref = {'dlg': None}

        def _close(*_):
            Window.release_all_keyboards()
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()
            if reopen_ip_settings:
                self.open_ip_settings()

        def _commit_save(val_int: int, attr_s: str, auto_val: bool, var_val: bool):
            self.deduct_amount = val_int
            self.attraction_name = attr_s
            self.auto_deduct_on_scan = auto_val
            self.variable_amount_mode = var_val
            self.store.put(
                'deduction_config',
                amount=self.deduct_amount,
                attraction_name=self.attraction_name,
                auto_deduct=self.auto_deduct_on_scan,
                variable_mode=self.variable_amount_mode,
                sound=self.scanner_sound_enabled,
            )
            self._refresh_deduct_banner()
            _close()
            if var_val:
                self.notify(f'Enregistré : Mode Services ({self.attraction_name})', 'success')
            else:
                self.notify(f'Enregistré : -{FinancialEngine.format_da(self.deduct_amount)} ({self.attraction_name})', 'success')

        def _save(*_):
            var_val = bool(var_chk.active)
            attr_s = attr_tf.get_value().strip() or 'Manège Principal'
            auto_val = bool(auto_chk.active)
            raw_a = amt_tf.text.strip()

            if var_val:
                val_int = int(raw_a) if (raw_a and re.fullmatch(r'[1-9]\d{0,4}', raw_a) and Decimal(int(raw_a)) <= MAX_SINGLE_OP_AMOUNT) else self.deduct_amount
                _commit_save(val_int, attr_s, auto_val, True)
                return

            if not raw_a or re.fullmatch(r'[1-9]\d{0,4}', raw_a) is None:
                amt_tf.error = True
                self.notify('Veuillez saisir un tarif valide (> 0 DA).', 'error')
                return
            val_int = int(raw_a)
            if Decimal(val_int) > MAX_SINGLE_OP_AMOUNT:
                amt_tf.error = True
                self._ui_info_dialog(
                    'Tarif refusé',
                    f'Le tarif saisi ({FinancialEngine.format_da(val_int)}) dépasse le maximum autorisé ({FinancialEngine.format_da(MAX_SINGLE_OP_AMOUNT)}).',
                    icon='alert-octagon-outline',
                )
                return
            if Decimal(val_int) > HIGH_AMOUNT_WARNING_LIMIT:
                self._ui_confirm_dialog(
                    'Avertissement — Tarif élevé',
                    f'Attention : le tarif par scan dépasse {FinancialEngine.format_da(HIGH_AMOUNT_WARNING_LIMIT)} !\n\nTarif saisi : {FinancialEngine.format_da(val_int)}\n\nConfirmer ce tarif ?',
                    confirm_text='CONFIRMER',
                    cancel_text='MODIFIER',
                    icon='alert-outline',
                    accent_color=(0.85, 0.42, 0.0, 1),
                    soft_bg=(1, 0.96, 0.90, 1),
                    on_confirm=lambda: _commit_save(val_int, attr_s, auto_val, False),
                )
                return
            _commit_save(val_int, attr_s, auto_val, False)

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(46))
        btns.add_widget(self._ui_card_btn('ANNULER', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.40, height=46, on_release=_close))
        btns.add_widget(self._ui_card_btn('ENREGISTRER', (0.04, 0.62, 0.25, 1), icon='check-circle-outline', size_hint_x=0.60, height=46, elevation=1, on_release=_save))
        content.add_widget(btns)

        dlg = MDDialog(title='Paramètres du Scanner', type='custom', content_cls=content, size_hint=(0.94, None), radius=[18, 18, 18, 18], buttons=[])
        dlg_ref['dlg'] = dlg
        self.deduct_cfg_dialog = dlg
        self._fit_dialog(dlg)
        dlg.open()

    def on_keyboard(self, window, key, scancode, codepoint, modifier):
        if key == 27:
            act_dlg = getattr(self, 'activation_dialog_ref', None)
            if act_dlg and act_dlg.parent:
                if getattr(self, '_activation_trial_expired', True):
                    return True
                self.continue_trial(act_dlg)
                return True

            win_children = list(Window.children)
            if win_children and isinstance(win_children[0], MDDatePicker):
                win_children[0].dismiss()
                return True

            d_attrs = (
                'filter_dialog',
                'card_detail_dialog',
                'cards_dialog',
                'tx_dialog',
                'deduct_cfg_dialog',
                'dialog_edit_srv',
                'stores_dialog',
                'dialog_select_magasin',
                'multi_status_dialog',
                '_var_deduct_dialog',
                '_active_info_dialog',
                '_active_confirm_dialog',
                '_logout_dialog',
                '_exit_dialog',
                'dialog',
            )
            open_dialogs = []
            seen_ids = set()
            for idx, d_attr in enumerate(d_attrs):
                d = getattr(self, d_attr, None)
                if d and d.parent and id(d) not in seen_ids:
                    seen_ids.add(id(d))
                    z_idx = win_children.index(d) if d in win_children else (10000 + idx)
                    open_dialogs.append((z_idx, d_attr, d))

            if open_dialogs:
                open_dialogs.sort(key=lambda item: item[0])
                _, top_attr, top_dlg = open_dialogs[0]
                try:
                    top_dlg.dismiss()
                except Exception:
                    pass
                setattr(self, top_attr, None)
                if top_attr == '_var_deduct_dialog':
                    self._is_processing_scan = False
                return True

            def _hard_exit():
                if getattr(self, 'is_seller_mode', False) and self.session_scans:
                    self._save_scanner_history()
                self._stop_scanner_camera()
                self._stop_auto_refresh()
                self.stop()
                sys.exit(0)

            self._ui_confirm_dialog(
                'Quitter',
                f'Voulez-vous vraiment quitter {APP_NAME} ?',
                confirm_text='OUI, QUITTER',
                icon='power',
                on_confirm=_hard_exit,
                track_attr='_exit_dialog',
            )
            return True
        return False


# ================= 8. RAPPORT D'ERREURS GLOBAL TELEGRAM & POINT D'ENTRÉE ================================

def send_error_to_telegram(error_traceback: str, error_type: str = 'Erreur Système'):
    def _worker():
        bot_token, master_admin_id, is_valid = _get_telegram_credentials()
        if not is_valid:
            return
        device_id = 'PC_WINDOWS'
        if platform == 'android' and PythonActivity is not None and autoclass is not None:
            try:
                resolver = PythonActivity.mActivity.getContentResolver()
                secure = autoclass('android.provider.Settings$Secure')
                device_id = str(secure.getString(resolver, secure.ANDROID_ID))
            except Exception:
                device_id = 'ANDROID_ERROR'

        err_type_map = {
            'Console Exception Hook': 'Exception Non Gérée (Console)',
            'App Critical Crash': "Arrêt Critique de l'Application",
            'Crash Application': "Arrêt Critique de l'Application",
        }
        error_type_fr = err_type_map.get(str(error_type), str(error_type))
        time_now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        safe_tb = str(error_traceback or '').replace('```', "'''")
        if len(safe_tb) > 3500:
            safe_tb = '... [TRONQUÉ] ...\n' + safe_tb[-3500:]
        msg = (
            f"🚨 *RAPPORT D'ERREUR - {APP_NAME}* 🚨\n\n"
            f"🏷 *Version :* `v{APP_VERSION}`\n"
            f"📱 *Appareil :* `{device_id}`\n"
            f"⏰ *Heure :* `{time_now}`\n"
            f"📌 *Type :* {error_type_fr}\n\n"
            f"🛠 *Détails :*\n```python\n{safe_tb}\n```"
        )
        try:
            requests.post(
                f'https://api.telegram.org/bot{bot_token}/sendMessage',
                json={'chat_id': master_admin_id, 'text': msg, 'parse_mode': 'Markdown'},
                timeout=10,
            )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def console_excepthook(exc_type, exc_value, exc_tb):
    import traceback
    traceback.print_exception(exc_type, exc_value, exc_tb)
    err_msg = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
    send_error_to_telegram(err_msg, error_type='Console Exception Hook')


sys.excepthook = console_excepthook

if __name__ == '__main__':
    try:
        ParcProMobileApp().run()
    except Exception:
        import traceback
        err_msg = traceback.format_exc()
        send_error_to_telegram(err_msg, error_type='App Critical Crash')
        try:
            with open('crash_log.txt', 'w', encoding='utf-8') as f:
                f.write(err_msg)
        except Exception:
            pass
