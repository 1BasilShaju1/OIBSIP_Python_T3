from __future__ import annotations

import datetime
import json
import math
import os
import queue
import random
import re
import smtplib
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from enum import Enum
from typing import Any, Dict, List, Optional

import requests as req
import speech_recognition as sr
from PySide6.QtCore import QObject, Signal

from audio_engine import TTSAudioEngine

try:
    import screen_brightness_control as sbc
    BRIGHTNESS_AVAILABLE = True
except Exception:
    BRIGHTNESS_AVAILABLE = False

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


# ============================================================
#   STATE
# ============================================================

class AssistantState(str, Enum):
    """State machine"""
    BOOTING = "booting"
    IDLE = "idle"
    WAKE_ACK = "wake_ack"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    ERROR = "error"


SETTINGS_FILE = "sky_settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai_name": "Eva",
    "user_name": "Boss",
    "voice_name": "en-US-JennyNeural",
    "voice_rate": "+0%",
    "wake_words": [
        "hey eva", "hi eva", "eva", "wake up",
        "hello eva", "hello", "eva you there",
    ],
    "default_city": "Thrissur",
    "sleep_timeout": 600,
    "contacts": {
        "mum": "mum@gmail.com",
        "dad": "dad@gmail.com",
        "myself": "desisaju05@gmail.com",
    },
}


@dataclass
class SharedState:
    """Shared state"""
    settings: Dict[str, Any] = field(default_factory=dict)
    reminders: List[Dict[str, str]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    last_query: str = ""
    last_shown_note: Optional[int] = None

    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self):
        if not self.settings:
            self.settings = self.load_settings()

    def load_settings(self) -> Dict[str, Any]:
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r") as f:
                    saved = json.load(f)
                merged = DEFAULT_SETTINGS.copy()
                merged.update(saved)
                if "voice_index" in merged and "voice_name" not in saved:
                    print(
                        "[state] found legacy 'voice_index' setting from the "
                        "pyttsx3-based engine; it doesn't map to an edge-tts "
                        "voice name, so falling back to the default voice. "
                        "Use the 'change voice' command to pick a new one."
                    )
                    merged["voice_name"] = DEFAULT_SETTINGS["voice_name"]
                if isinstance(merged.get("voice_rate"), int):
                    print(
                        "[state] found legacy numeric 'voice_rate' (words-per-"
                        "minute) from the pyttsx3-based engine; edge-tts "
                        "expects a percentage string instead, so resetting "
                        "to the default rate."
                    )
                    merged["voice_rate"] = DEFAULT_SETTINGS["voice_rate"]
                return merged
            except Exception as e:
                print(f"[state] settings load error: {e}. Using defaults.")
        return DEFAULT_SETTINGS.copy()

    def save_settings(self):
        with self._lock:
            try:
                with open(SETTINGS_FILE, "w") as f:
                    json.dump(self.settings, f, indent=2)
            except Exception as e:
                print(f"[state] settings save error: {e}")

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.settings.get(key, default)

    def set_setting(self, key: str, value: Any, persist: bool = True):
        with self._lock:
            self.settings[key] = value
        if persist:
            self.save_settings()

    def snapshot_settings(self) -> Dict[str, Any]:
        """Shallow copy, safe to read from the GUI thread."""
        with self._lock:
            return dict(self.settings)

    def add_reminder(self, task: str, time_str: str):
        with self._lock:
            self.reminders.append({"task": task, "time": time_str})

    def pop_due_reminders(self, now_str: str) -> List[Dict[str, str]]:
        with self._lock:
            due = [r for r in self.reminders if r["time"] == now_str]
            for r in due:
                self.reminders.remove(r)
            return due

    def list_reminders(self) -> List[Dict[str, str]]:
        with self._lock:
            return list(self.reminders)

    def add_note(self, entry: str):
        with self._lock:
            self.notes.append(entry)

    def set_last_query(self, q: str):
        with self._lock:
            self.last_query = q

    def get_last_query(self) -> str:
        with self._lock:
            return self.last_query

    def add_contact(self, name: str, email: str):
        with self._lock:
            self.settings.setdefault("contacts", {})[name] = email
        self.save_settings()


# ============================================================
#   API KEYS
# ============================================================

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "your_groq_api_key_here")
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "your_nvidia_api_key_here")
WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "your_openweathermap_key_here")
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "youremail@gmail.com")
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "your_gmail_app_password_here")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"


# ============================================================
#   WORD NUMBERS & MATH
# ============================================================

WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000, "million": 1000000,
}

MATH_WORDS = [
    "plus", "minus", "times", "divided", "multiplied", "into", "power",
    "root", "percent", "factorial", "sine", "cosine", "tangent", "log", "pi",
    "sin", "cos", "tan", "sqrt", "ln", "squared", "cubed", "half", "double",
    "triple", "mod", "modulo", "remainder", "raised", "negative", "subtract",
    "add", "multiply", "divide", "over", "+", "-", "*", "/",
]

NLP_SYSTEM_PROMPT = """
You are the brain of a voice assistant.
The user will say something and you must figure out what they want.

Reply ONLY with a valid JSON object — nothing else.
No explanation, no preamble, no markdown. Just raw JSON.

JSON structure:
{
  "intent":     "<intent>",
  "contact":    "<name if emailing, else null>",
  "topic":      "<search topic or question, else null>",
  "city":       "<city name if weather, else null>",
  "task":       "<reminder or note content, else null>",
  "time":       "<reminder time e.g. 3 pm, else null>",
  "duration":   "<timer duration e.g. 5 minutes, else null>",
  "expression": "<math expression, else null>",
  "app":        "<app name if opening, else null>",
  "reply":      "<short friendly reply for small talk, else null>",
  "value":      "<number value for volume/brightness as integer, else null>",
  "action":     "<increase/decrease/set/mute/unmute/max/min/check, else null>",
  "setting":    "<ai_name/user_name/voice/speed/wake_word/city, else null>",
  "new_value":  "<the new value for the setting, else null>"
}

Valid intents:
- greeting        (hello, hi, hey)
- how_are_you
- name            (what is your name)
- time            (what time is it)
- date            (what is today's date)
- time_and_date
- reminder_set    (remind me to X at Y)
- reminder_show   (show my reminders)
- timer           (set a timer for X)
- note_take       (take a note, remember this)
- note_show       (show my notes)
- send_email      (send email to X)
- add_contact     (add contact, save contact)
- calculate       (math questions, calculations)
- weather         (weather in X)
- ask             (ANY general knowledge: who is, what is, full form, explain, define, news, opinions, latest)
- search          (search for X, open google and search)
- open_app        (open notepad, open chrome)
- volume_control  (volume up, mute, set volume to 50)
- brightness_control (brightness up, dim screen)
- change          (change your name, change my name, change voice, change speed)
- add_contact
- joke
- sleep           (bye, goodbye, go to sleep)
- small_talk      (casual conversation)
- unknown

IMPORTANT for the "setting" field:
- If user says "change my name" or "call me" -> set setting to "user_name"
- If user says "change your name" or "call you" -> set setting to "ai_name"
- If user says "change voice" -> set setting to "voice"
- If user says "change speed" or "speak faster/slower" -> set setting to "speed"
- If user says "change city" or "default city" -> set setting to "city"
- If user says "change wake word" -> set setting to "wake_word"
"""


class AssistantCore(QObject):
    """Assistant core"""

    # -- lifecycle / visual state --------------------------------------
    state_changed = Signal(str)
    error = Signal(str)

    # -- conversation bubbles --------------------------------------------
    user_text = Signal(str)
    assistant_text_ready = Signal(str, list)
    speaking_finished = Signal()

    # -- live audio-reactive waveform -------------------------------------
    amplitude = Signal(float)
    word_progress = Signal(int)

    # -- OS integration ------------------------------------------------------
    wake_detected = Signal()
    sleep_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = SharedState()
        self.audio = TTSAudioEngine(
            voice=self.state.get_setting("voice_name", DEFAULT_SETTINGS["voice_name"]),
            rate=self.state.get_setting("voice_rate", DEFAULT_SETTINGS["voice_rate"]),
        )
        self._alert_queue: "queue.Queue[str]" = queue.Queue()
        self._stop_event = threading.Event()
        self._current_state = AssistantState.BOOTING
        self._is_awake = False
        self._recognizer = sr.Recognizer()
        self._recognizer_calibrated = False

    # ------------------------------------------------------------------
    # state helper
    # ------------------------------------------------------------------
    def _set_state(self, s: AssistantState):
        self._current_state = s
        self.state_changed.emit(s.value)

    # ------------------------------------------------------------------
    # SPEAK
    # ------------------------------------------------------------------
    def speak(self, text: str):
        if not text:
            return
        print(f"[assistant] speaking: {text}")
        self._set_state(AssistantState.SPEAKING)

        try:
            self.audio.voice = self.state.get_setting("voice_name", DEFAULT_SETTINGS["voice_name"])
            self.audio.rate = self.state.get_setting("voice_rate", DEFAULT_SETTINGS["voice_rate"])
            samples, framerate, word_boundaries = self.audio.synthesize(text)
        except Exception as e:
            print(f"[assistant] TTS render failed, falling back to silent bubble: {e}")
            self.assistant_text_ready.emit(text, [])
            self._set_state(AssistantState.IDLE)
            self.speaking_finished.emit()
            return

        spoken_words = [b.text for b in word_boundaries]
        self.assistant_text_ready.emit(text, spoken_words)

        try:
            amplitude_timeline = self.audio.compute_amplitude_timeline(samples, framerate)
            self.audio.play_with_timeline(
                samples,
                framerate,
                amplitude_timeline,
                word_boundaries,
                on_amplitude=lambda a: self.amplitude.emit(a),
                on_word=lambda i: self.word_progress.emit(i),
                stop_event=self._stop_event,
            )
        except Exception as e:
            print(f"[assistant] playback/analysis failed (audio device may be unavailable): {e}")
        finally:
            self.speaking_finished.emit()

    # ------------------------------------------------------------------
    # LISTEN
    # ------------------------------------------------------------------
    def _transcribe_with_groq(self, audio: "sr.AudioData") -> Optional[str]:
        try:
            headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
            files = {"file": ("audio.wav", audio.get_wav_data(), "audio/wav")}
            data = {"model": "whisper-large-v3-turbo", "response_format": "json"}
            response = req.post(GROQ_TRANSCRIPTION_URL, headers=headers, files=files, data=data, timeout=10)
            result = response.json()
            if "error" in result:
                print(f"[assistant] groq transcription error: {result['error']}")
                return None
            text = (result.get("text") or "").strip()
            return text if text else None
        except Exception as e:
            print(f"[assistant] groq transcription failed, falling back: {e}")
            return None

    def listen(self, timeout=1000):
        try:
            with sr.Microphone() as source:
                if not self._recognizer_calibrated:
                    self._recognizer.adjust_for_ambient_noise(source, duration=1)
                    self._recognizer_calibrated = True
                self._recognizer.pause_threshold = 1
                audio = self._recognizer.listen(source, timeout=timeout)

            text = self._transcribe_with_groq(audio)
            if text is None:
                text = self._recognizer.recognize_google(audio)

            print(f"[assistant] heard: {text}")
            return text.lower()
        except sr.WaitTimeoutError:
            return ""
        except sr.UnknownValueError:
            return ""
        except sr.RequestError:
            self._alert_queue.put("Internet connection problem!")
            return ""
        except OSError as e:
            print(f"[assistant] microphone error: {e}")
            time.sleep(1.0)
            return ""

    def check_alerts(self):
        while not self._alert_queue.empty():
            self.speak(self._alert_queue.get())

    def _alert_monitor_loop(self):
        while not self._stop_event.is_set():
            try:
                self.speak(self._alert_queue.get(timeout=1))
            except queue.Empty:
                continue

    def _reminder_loop(self):
        while not self._stop_event.is_set():
            now = datetime.datetime.now().strftime("%I:%M %p").lower()
            due = self.state.pop_due_reminders(now)
            for r in due:
                user_name = self.state.get_setting("user_name", "Boss")
                self._alert_queue.put(f"Hey {user_name}! Reminder: {r['task']}")
            time.sleep(30)

    # ==================================================================
    #   HELPERS
    # ==================================================================

    @staticmethod
    def open_chrome_search(query):
        chrome = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        url = "https://www.google.com/search?q=" + query.replace(" ", "+")
        try:
            subprocess.Popen([chrome, url])
        except Exception:
            webbrowser.open(url)

    @staticmethod
    def extract_number(text):
        if not text:
            return None
        match = re.search(r'(\d+)', text)
        if match:
            return int(match.group(1))
        for word, value in sorted(WORD_NUMBERS.items(), key=lambda x: len(x[0]), reverse=True):
            if word in text.lower():
                return value
        return None

    @staticmethod
    def convert_word_numbers(text):
        operator_words = ["plus", "minus", "times", "into", "multiplied by", "divided by", "to the power of"]
        tokens = re.split(
            r'(\bplus\b|\bminus\b|\btimes\b|\binto\b|\bmultiplied by\b|\bdivided by\b|\bto the power of\b)',
            text,
        )
        result = []
        for token in tokens:
            token = token.strip()
            if not token:
                continue
            if token in operator_words:
                result.append(token)
            else:
                chunk = token
                for word, value in sorted(WORD_NUMBERS.items(), key=lambda x: len(x[0]), reverse=True):
                    if word in chunk:
                        chunk = chunk.replace(word, str(value), 1)
                result.append(chunk)
        return " ".join(result)

    @classmethod
    def is_math_question(cls, command):
        has_math = any(w in command for w in MATH_WORDS)
        has_digit = any(c.isdigit() for c in command)
        has_wordnum = any(w in command for w in WORD_NUMBERS)
        return has_math and (has_digit or has_wordnum)

    @staticmethod
    def parse_time_string(time_str):
        try:
            t = time_str.strip().lower()
            period = "PM" if ("p.m" in t or t.endswith("pm") or " pm" in t) else "AM"
            for marker in ["p.m.", "a.m.", " pm", " am", "pm", "am", "p m", "a m"]:
                t = t.replace(marker, "")
            t = t.replace(".", "").replace(":", " ").strip()
            parts = t.split()
            if not parts or not parts[0].isdigit():
                return None
            if len(parts) == 1:
                num = parts[0]
                if len(num) <= 2:
                    hour, minute = num.zfill(2), "00"
                elif len(num) == 3:
                    hour, minute = num[0].zfill(2), num[1:]
                elif len(num) == 4:
                    hour, minute = num[:2], num[2:]
                else:
                    return None
            else:
                hour = parts[0].zfill(2)
                minute = parts[1].zfill(2) if parts[1].isdigit() else "00"
            return f"{hour}:{minute} {period}"
        except Exception as e:
            print(f"[assistant] time parse error: {e}")
            return None

    @staticmethod
    def clean_ai_text(text):
        text = re.sub(r'\*+', '', text)
        text = re.sub(r'#+', '', text)
        text = re.sub(r'\n+', ' ', text)
        text = re.sub(r'\s+', ' ', text)
        return text.strip()

    @staticmethod
    def strip_question_prefixes(query):
        q = query.lower().strip()
        prefixes = sorted([
            "who is", "who was", "who were", "who are",
            "what is", "what was", "what are", "what's",
            "what does", "what do", "where is", "where was",
            "when is", "when was", "when did", "how is",
            "how does", "how do", "how did", "how many", "how much",
            "why is", "why was", "why did",
            "tell me about", "tell me", "wikipedia", "define",
            "definition of", "look up", "find out about",
            "give me info on", "can you tell me about",
            "i want to know about", "explain to me", "explain",
            "full form of", "full form", "abbreviation of",
            "meaning of", "means", "stands for",
            "do you know about", "search for", "find",
            "get me info on", "info on", "about",
            "what do people think about", "feedback on",
            "opinions on", "news about", "latest news on",
            "latest news about", "what is happening with",
            "whats happening with", "latest on", "updates on",
        ], key=len, reverse=True)

        for phrase in prefixes:
            if q.startswith(phrase):
                q = q[len(phrase):].strip()
                break

        for article in ["the ", "a ", "an "]:
            if q.startswith(article):
                q = q[len(article):].strip()

        return q if q else query

    # ==================================================================
    #   INTENT DETECTION
    # ==================================================================

    # ------------------------------------------------------------------
    # FAST LOCAL INTENT
    # ------------------------------------------------------------------
    def try_fast_local_intent(self, command):
        c = (command or "").strip().lower().rstrip(".!?")

        if c in ("what time is it", "what's the time", "whats the time",
                 "current time", "tell me the time", "what is the time"):
            return {"intent": "time"}
        if c in ("what's the date", "whats the date", "what is the date",
                 "what's today's date", "whats todays date",
                 "what day is it", "today's date", "todays date"):
            return {"intent": "date"}
        if c in ("time and date", "what's the time and date",
                  "whats the time and date", "date and time"):
            return {"intent": "time_and_date"}
        if c in ("hello", "hi", "hey", "hello there", "hi there"):
            return {"intent": "greeting"}
        if c in ("how are you", "how are you doing"):
            return {"intent": "how_are_you"}
        if c in ("what is your name", "what's your name", "whats your name",
                  "who are you"):
            return {"intent": "name"}
        if c in ("tell me a joke", "say a joke", "make me laugh"):
            return {"intent": "joke"}
        if c in ("goodbye", "bye", "bye bye", "go to sleep"):
            return {"intent": "sleep"}

        return None

    def understand_command(self, command):
        try:
            headers = {
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": "llama-3.3-70b-versatile",
                "messages": [
                    {"role": "system", "content": NLP_SYSTEM_PROMPT},
                    {"role": "user", "content": "User said: " + command},
                ],
                "temperature": 0.1,
                "max_tokens": 300,
            }
            response = req.post(GROQ_URL, headers=headers, json=payload, timeout=8)
            data = response.json()
            if "error" in data:
                raise Exception(data["error"].get("message", str(data["error"])))
            raw = data["choices"][0]["message"]["content"].strip()
            raw = raw.replace("```json", "").replace("```", "").strip()
            result = json.loads(raw)
            print(f"[assistant] intent (groq): {result}")
            return result
        except Exception as e:
            print(f"[assistant] groq intent failed: {e}")

        try:
            headers = {
                "Authorization": f"Bearer {NVIDIA_API_KEY}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": "meta/llama-3.3-70b-instruct",
                "messages": [
                    {"role": "system", "content": NLP_SYSTEM_PROMPT},
                    {"role": "user", "content": "User said: " + command},
                ],
                "temperature": 0.1,
                "max_tokens": 300,
            }
            response = req.post(NVIDIA_URL, headers=headers, json=payload, timeout=8)
            data = response.json()
            if "choices" in data:
                raw = data["choices"][0]["message"]["content"].strip()
                raw = raw.replace("```json", "").replace("```", "").strip()
                result = json.loads(raw)
                print(f"[assistant] intent (nvidia): {result}")
                return result
        except Exception as e:
            print(f"[assistant] nvidia intent failed: {e}")

        print("[assistant] using keyword fallback for intent")
        return self.fallback_understand(command)

    def fallback_understand(self, command):
        c = command.lower()

        knowledge = [
            "who is", "who was", "what is", "what was", "what are", "what's",
            "where is", "when is", "when was", "how does", "how many", "how much",
            "why is", "tell me about", "define", "full form", "abbreviation",
            "meaning of", "stands for", "explain", "look up", "find out",
            "what do people think", "feedback on", "opinions on",
            "news about", "latest news", "what is happening", "updates on",
        ]
        if any(t in c for t in knowledge):
            return {"intent": "ask", "topic": c}

        if any(w in c for w in ["hello", "hi there", "hey"]):
            return {"intent": "greeting"}
        elif "how are you" in c:
            return {"intent": "how_are_you"}
        elif "your name" in c:
            return {"intent": "name"}
        elif "time" in c and "date" in c:
            return {"intent": "time_and_date"}
        elif "time" in c and "timer" not in c:
            return {"intent": "time"}
        elif "date" in c:
            return {"intent": "date"}
        elif ("show" in c or "list" in c) and "reminder" in c:
            return {"intent": "reminder_show"}
        elif "reminder" in c or "remind me" in c:
            return {"intent": "reminder_set", "task": None, "time": None}
        elif "timer" in c:
            return {"intent": "timer", "duration": c}
        elif ("show" in c or "read" in c) and "note" in c:
            return {"intent": "note_show"}
        elif any(p in c for p in ["take a note", "make a note", "note down", "save note"]):
            return {"intent": "note_take", "task": c}
        elif "email" in c or "send mail" in c:
            return {"intent": "send_email", "contact": None}
        elif "add contact" in c or "save contact" in c or "new contact" in c:
            return {"intent": "add_contact"}
        elif "calculate" in c or self.is_math_question(c):
            return {"intent": "calculate", "expression": c}
        elif "weather" in c:
            city = c.split("in")[-1].strip() if "in" in c else self.state.get_setting("default_city")
            return {"intent": "weather", "city": city}
        elif any(w in c for w in ["change my name", "call me", "what should i call you"]):
            return {"intent": "change", "setting": "user_name", "new_value": None}
        elif any(w in c for w in ["change your name", "rename yourself"]):
            return {"intent": "change", "setting": "ai_name", "new_value": None}
        elif "change" in c:
            return {"intent": "change", "setting": None, "new_value": None}
        elif "search" in c:
            topic = c.split("search for")[-1].strip() if "search for" in c else c.split("search")[-1].strip()
            return {"intent": "search", "topic": topic}
        elif "open" in c:
            return {"intent": "open_app", "app": c.replace("open", "").strip()}
        elif any(w in c for w in ["volume", "mute", "unmute", "louder", "quieter"]):
            return {"intent": "volume_control", "task": c, "action": None, "value": None}
        elif any(w in c for w in ["brightness", "brighter", "dimmer", "dim"]):
            return {"intent": "brightness_control", "task": c, "action": None, "value": None}
        elif "joke" in c:
            return {"intent": "joke"}
        elif any(p in c for p in ["bye", "exit", "go to sleep", "goodbye"]):
            return {"intent": "sleep"}
        else:
            return {"intent": "unknown"}

    # ==================================================================
    #   GENERAL Q&A
    # ==================================================================

    def ask_groq(self, prompt, system=(
        "You are a helpful voice assistant. "
        "Answer in 2 clear natural spoken sentences. "
        "No markdown, no bullet points, no asterisks, no symbols, no numbering."
    )):
        try:
            headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
            payload = {
                "model": "llama-3.3-70b-versatile",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 200,
            }
            response = req.post(GROQ_URL, headers=headers, json=payload, timeout=10)
            data = response.json()
            if "error" in data or "choices" not in data:
                return None
            answer = self.clean_ai_text(data["choices"][0]["message"]["content"])
            return answer if answer and len(answer) > 10 else None
        except Exception as e:
            print(f"[assistant] groq answer error: {e}")
            return None

    def ask_nvidia(self, prompt):
        try:
            headers = {"Authorization": f"Bearer {NVIDIA_API_KEY}", "Content-Type": "application/json"}
            payload = {
                "model": "llama-3.3-70b-versatile",
                "messages": [
                    {"role": "system", "content": (
                        "You are a helpful voice assistant. "
                        "Answer in 2 clear natural spoken sentences. "
                        "No markdown, no bullet points, no asterisks, no symbols, no numbering."
                    )},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.1,
                "max_tokens": 200,
            }
            response = req.post(NVIDIA_URL, headers=headers, json=payload, timeout=10)
            data = response.json()
            if "error" in data:
                return None
            answer = self.clean_ai_text(data["choices"][0]["message"]["content"])
            return answer if answer and len(answer) > 10 else None
        except Exception as e:
            print(f"[assistant] nvidia answer error: {e}")
            return None

    def answer_question(self, query):
        try:
            q = self.strip_question_prefixes(query)
            if not q:
                self.speak("What would you like to know about?")
                q = self.listen(timeout=15)
                if not q:
                    self.speak("Sorry, I did not catch that!")
                    return

            self.state.set_last_query(q)

            answer = self.ask_groq(q)
            if answer:
                self.speak(answer)
                return

            answer = self.ask_nvidia(q)
            if answer:
                self.speak(answer)
                return

            self.speak(f"Sorry, I could not find a good answer. Opening Chrome for {q}.")
            self.open_chrome_search(q)
        except Exception as e:
            self.speak("Sorry, something went wrong!")
            print(f"[assistant] answer_question error: {e}")

    # ==================================================================
    #   VOLUME CONTROL
    # ==================================================================

    def control_volume(self, command, action=None, value=None):
        try:
            cmd = (command or "").lower()

            def set_vol(level):
                level = max(0, min(100, int(level)))
                script = f"""
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
    int f(); int g(); int h(); int i();
    int SetMasterVolumeLevelScalar(float fLevel, System.Guid pguidEventContext);
    int j();
    int GetMasterVolumeLevelScalar(out float pfLevel);
    int k(); int l(); int m(); int n();
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, System.Guid pguidEventContext);
    int GetMute(out bool pbMute);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{
    int Activate(ref System.Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev);
}}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{
    int f();
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
}}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{ }}
public class Audio {{
    static IAudioEndpointVolume Vol() {{
        var enumerator = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
        IMMDevice dev = null;
        Marshal.ThrowExceptionForHR(enumerator.GetDefaultAudioEndpoint(0, 1, out dev));
        IAudioEndpointVolume epv = null;
        var epvid = typeof(IAudioEndpointVolume).GUID;
        Marshal.ThrowExceptionForHR(dev.Activate(ref epvid, 23, 0, out epv));
        return epv;
    }}
    public static float Volume {{
        get {{ float v = -1; Marshal.ThrowExceptionForHR(Vol().GetMasterVolumeLevelScalar(out v)); return v; }}
        set {{ Marshal.ThrowExceptionForHR(Vol().SetMasterVolumeLevelScalar(value, System.Guid.Empty)); }}
    }}
    public static bool Mute {{
        get {{ bool mute; Marshal.ThrowExceptionForHR(Vol().GetMute(out mute)); return mute; }}
        set {{ Marshal.ThrowExceptionForHR(Vol().SetMute(value, System.Guid.Empty)); }}
    }}
}}
'@
[Audio]::Volume = {level / 100}
"""
                subprocess.run(['powershell', '-command', script], capture_output=True, text=True)
                return level

            def get_vol():
                script = """
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
    int f(); int g(); int h(); int i();
    int SetMasterVolumeLevelScalar(float fLevel, System.Guid pguidEventContext);
    int j();
    int GetMasterVolumeLevelScalar(out float pfLevel);
    int k(); int l(); int m(); int n();
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, System.Guid pguidEventContext);
    int GetMute(out bool pbMute);
}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {
    int Activate(ref System.Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev);
}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {
    int f();
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {}
public class Audio {
    static IAudioEndpointVolume Vol() {
        var enumerator = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
        IMMDevice dev = null;
        Marshal.ThrowExceptionForHR(enumerator.GetDefaultAudioEndpoint(0, 1, out dev));
        IAudioEndpointVolume epv = null;
        var epvid = typeof(IAudioEndpointVolume).GUID;
        Marshal.ThrowExceptionForHR(dev.Activate(ref epvid, 23, 0, out epv));
        return epv;
    }
    public static float Volume {
        get { float v = -1; Marshal.ThrowExceptionForHR(Vol().GetMasterVolumeLevelScalar(out v)); return v; }
    }
}
'@
[Math]::Round([Audio]::Volume * 100)
"""
                result = subprocess.run(['powershell', '-command', script], capture_output=True, text=True)
                try:
                    return int(result.stdout.strip().split('\n')[-1])
                except Exception:
                    return 50

            if not action:
                if "unmute" in cmd:
                    action = "unmute"
                elif "mute" in cmd:
                    action = "mute"
                elif any(w in cmd for w in ["max", "maximum", "full", "blast", "100"]):
                    action = "max"
                elif any(w in cmd for w in ["min", "minimum", "zero", "silent", "0"]):
                    action = "min"
                elif any(w in cmd for w in ["up", "increase", "raise", "louder", "higher", "more", "boost"]):
                    action = "increase"
                elif any(w in cmd for w in ["down", "decrease", "lower", "quieter", "less", "reduce", "softer"]):
                    action = "decrease"
                elif re.search(r'\bset\b|\bput\b|\bmake\b', cmd):
                    action = "set"
                else:
                    action = "check"

            if action == "mute":
                subprocess.run(['powershell', '-command',
                                 '$obj = New-Object -ComObject WScript.Shell; '
                                 'for($i=0;$i -lt 50;$i++){$obj.SendKeys([char]173)}'], capture_output=True)
                self.speak("Done, your PC is muted!")
            elif action == "unmute":
                subprocess.run(['powershell', '-command',
                                 '$obj = New-Object -ComObject WScript.Shell; '
                                 'for($i=0;$i -lt 1;$i++){$obj.SendKeys([char]173)}'], capture_output=True)
                set_vol(50)
                self.speak("Unmuted! Volume is back to 50 percent.")
            elif action == "max":
                set_vol(100)
                self.speak("Volume is at maximum, full blast!")
            elif action == "min":
                set_vol(0)
                self.speak("Volume is at minimum!")
            elif action == "set":
                number = int(value) if value else self.extract_number(cmd)
                if number is None:
                    self.speak("What level should I set the volume to?")
                    resp = self.listen(timeout=10)
                    number = self.extract_number(resp)
                    if number is None:
                        self.speak("Sorry, I did not catch a number!")
                        return
                number = max(0, min(100, int(number)))
                set_vol(number)
                self.speak(f"Done! Volume is now at {number} percent.")
            elif action == "increase":
                number = int(value) if value else self.extract_number(cmd) or 10
                current = get_vol()
                new_vol = min(100, current + int(number))
                set_vol(new_vol)
                self.speak(f"Turned it up! Volume is now at {new_vol} percent.")
            elif action == "decrease":
                number = int(value) if value else self.extract_number(cmd) or 10
                current = get_vol()
                new_vol = max(0, current - int(number))
                set_vol(new_vol)
                self.speak(f"Turned it down. Volume is now at {new_vol} percent.")
            elif action == "check":
                current = get_vol()
                self.speak(f"Your volume is currently at {current} percent.")
        except Exception as e:
            self.speak("Sorry, I could not control the volume!")
            print(f"[assistant] volume error: {e}")

    # ==================================================================
    #   BRIGHTNESS CONTROL
    # ==================================================================

    def control_brightness(self, command, action=None, value=None):
        if not BRIGHTNESS_AVAILABLE:
            self.speak("Sorry, brightness control is not available on this display.")
            return
        try:
            current = sbc.get_brightness()[0]
            cmd = (command or "").lower()

            if not action:
                if any(w in cmd for w in ["max", "maximum", "full"]):
                    action = "max"
                elif any(w in cmd for w in ["min", "minimum"]):
                    action = "min"
                elif any(w in cmd for w in ["up", "increase", "raise", "brighter", "higher"]):
                    action = "increase"
                elif any(w in cmd for w in ["down", "decrease", "lower", "dimmer", "dim"]):
                    action = "decrease"
                elif "set" in cmd or "to" in cmd:
                    action = "set"
                else:
                    action = "check"

            if action == "set":
                number = int(value) if value else self.extract_number(cmd)
                if number is None:
                    self.speak("What brightness level? Say a number between 0 and 100.")
                    resp = self.listen(timeout=10)
                    number = self.extract_number(resp) or 70
                number = max(0, min(100, int(number)))
                sbc.set_brightness(number)
                self.speak(f"Brightness set to {number} percent!")
            elif action == "increase":
                number = int(value) if value else self.extract_number(cmd) or 10
                new_val = min(100, current + int(number))
                sbc.set_brightness(new_val)
                self.speak(f"Brightness increased to {new_val} percent!")
            elif action == "decrease":
                number = int(value) if value else self.extract_number(cmd) or 10
                new_val = max(10, current - int(number))
                sbc.set_brightness(new_val)
                self.speak(f"Brightness decreased to {new_val} percent!")
            elif action == "max":
                sbc.set_brightness(100)
                self.speak("Brightness set to maximum!")
            elif action == "min":
                sbc.set_brightness(10)
                self.speak("Brightness set to minimum!")
            elif action == "check":
                self.speak(f"Current brightness is {current} percent.")
        except Exception as e:
            self.speak("Sorry, I could not control the brightness!")
            print(f"[assistant] brightness error: {e}")

    # ==================================================================
    #   SETTING CUSTOMIZATION
    # ==================================================================

    def customize(self, setting, new_value, command=""):
        if not setting:
            self.speak("What would you like to customize? Say my name, your name, voice, speed, city, or wake word.")
            resp = self.listen(timeout=15)
            setting = resp.lower() if resp else ""
        setting = (setting or "").lower()

        if any(w in setting for w in ["your name", "ai name", "assistant name", "ai_name"]):
            ai_name = self.state.get_setting("ai_name")
            if not new_value:
                self.speak(f"What would you like to call me instead of {ai_name}?")
                new_value = self.listen(timeout=10)
            if new_value:
                new_value = new_value.strip().title()
                old_name = ai_name
                self.state.set_setting("ai_name", new_value, persist=False)
                self.state.set_setting("wake_words", [
                    f"hey {new_value.lower()}", f"hi {new_value.lower()}",
                    new_value.lower(), "wake up",
                ])
                self.speak(f"Done! You can now call me {new_value} instead of {old_name}!")
            else:
                self.speak("Sorry, I did not catch the new name!")

        elif any(w in setting for w in ["my name", "user name", "call me", "user_name"]):
            user_name = self.state.get_setting("user_name")
            if not new_value:
                self.speak(f"What should I call you instead of {user_name}?")
                new_value = self.listen(timeout=10)
            if new_value:
                self.state.set_setting("user_name", new_value.strip().title())
                self.speak(f"Got it! I will call you {self.state.get_setting('user_name')} from now on!")
            else:
                self.speak("Sorry, I did not catch your name!")

        elif "voice" in setting:
            names = self.audio.list_voice_names()
            preview_count = 10
            preview = names[:preview_count]
            voice_list = " ".join([f"Voice {i}: {n}." for i, n in enumerate(preview)])
            self.speak(
                f"Here are the first {preview_count} available voices: {voice_list} "
                f"Which number would you like? Say 'more' to hear additional voices."
            )
            resp = (self.listen(timeout=10) or "").lower()
            if "more" in resp:
                more_preview = names[preview_count:preview_count * 2]
                more_list = " ".join([
                    f"Voice {i + preview_count}: {n}."
                    for i, n in enumerate(more_preview)
                ])
                self.speak(f"{more_list} Which number?")
                resp = self.listen(timeout=10) or ""

            num = self.extract_number(resp)
            if num is not None and 0 <= num < len(names):
                self.state.set_setting("voice_name", names[num])
                self.speak(f"Voice changed to {names[num]}!")
            else:
                self.speak("Sorry, I did not catch a valid voice number!")

        elif any(w in setting for w in ["speed", "rate", "faster", "slower"]):
            self.speak("Say slow, normal, or fast.")
            resp = (self.listen(timeout=10) or "").lower()
            rate = "-20%" if "slow" in resp else "+20%" if "fast" in resp else "+0%"
            self.state.set_setting("voice_rate", rate)
            self.speak(f"Speed adjusted. How does this sound?")

        elif any(w in setting for w in ["city", "location", "default city"]):
            if not new_value:
                self.speak("What city should I use as your default for weather?")
                new_value = self.listen(timeout=10)
            if new_value:
                self.state.set_setting("default_city", new_value.strip().title())
                self.speak(f"Default city set to {self.state.get_setting('default_city')}!")
            else:
                self.speak("Sorry, I did not catch the city name!")

        elif any(w in setting for w in ["wake word", "wake up word", "trigger word", "wake_word"]):
            if not new_value:
                self.speak("What new wake word would you like to add?")
                new_value = self.listen(timeout=10)
            if new_value:
                new_value = new_value.strip().lower()
                wake_words = self.state.get_setting("wake_words", [])
                if new_value not in wake_words:
                    wake_words.append(new_value)
                    self.state.set_setting("wake_words", wake_words)
                    self.speak(f"Done! You can now say {new_value} to wake me up!")
                else:
                    self.speak(f"{new_value} is already a wake word!")
            else:
                self.speak("Sorry, I did not catch the wake word!")

        elif any(w in setting for w in ["settings", "show", "what are", "current"]):
            s = self.state.snapshot_settings()
            self.speak(
                f"My name is {s['ai_name']}. I call you {s['user_name']}. "
                f"Voice is {s.get('voice_name', 'en-US-AriaNeural')}. "
                f"Speed is {s.get('voice_rate', '+0%')}. "
                f"Default city is {s['default_city']}. "
                f"Wake words are {', '.join(s['wake_words'])}."
            )
        else:
            self.speak("Sorry, I did not understand what to customize.")

    # ==================================================================
    #   ADD CONTACT
    # ==================================================================

    def add_contact(self, command=""):
        try:
            self.speak("What is the contact's name?")
            name = self.listen(timeout=10)
            if not name:
                self.speak("Sorry, I did not catch the name!")
                return
            name = name.strip().lower()

            self.speak(f"What is {name}'s email address?")
            email_raw = self.listen(timeout=15)
            if not email_raw:
                self.speak("Sorry, I did not catch the email!")
                return

            email = (email_raw.strip()
                     .replace(" at ", "@").replace(" dot ", ".")
                     .replace(" underscore", "_").replace(" hyphen", "-")
                     .replace(" dash", "-").replace(" ", ""))

            self.speak(f"Save {name} with email {email}? Say yes or no.")
            confirm = self.listen(timeout=15)

            if confirm and any(w in confirm for w in ["yes", "okay", "ok", "sure", "go ahead"]):
                self.state.add_contact(name, email)
                self.speak(f"Done! {name} is now saved in your contacts.")
            else:
                self.speak("Contact not saved.")
        except Exception as e:
            self.speak("Sorry, I could not add that contact!")
            print(f"[assistant] add_contact error: {e}")

    # ==================================================================
    #   REMINDERS
    # ==================================================================

    def set_reminder(self, task, reminder_time):
        try:
            if not task:
                self.speak("What would you like me to remind you about?")
                task = self.listen(timeout=15)
                if not task:
                    self.speak("Sorry, I did not catch that!")
                    return
                task = task.replace("to", "").strip()

            if not reminder_time:
                self.speak(f"What time should I remind you to {task}?")
                time_response = self.listen(timeout=15)
                if not time_response:
                    self.speak("Sorry, I did not catch the time!")
                    return
                reminder_time = time_response.replace("at", "").strip()

            parsed = self.parse_time_string(reminder_time)
            if not parsed:
                self.speak("Sorry, I could not understand that time. Try saying 3 PM or 10 30 AM.")
                return

            self.state.add_reminder(task, parsed.lower())
            self.speak(f"Done! I will remind you to {task} at {parsed}.")
        except Exception as e:
            self.speak("Sorry, I could not set that reminder!")
            print(f"[assistant] reminder error: {e}")

    def show_reminders(self):
        reminders = self.state.list_reminders()
        if not reminders:
            self.speak("You have no reminders set!")
        else:
            self.speak(f"You have {len(reminders)} reminder{'s' if len(reminders) != 1 else ''}.")
            for i, r in enumerate(reminders):
                self.speak(f"Reminder {i+1}: {r['task']} at {r['time']}.")

    # ==================================================================
    #   TIMER
    # ==================================================================

    def set_timer(self, duration_str):
        try:
            if not duration_str or not duration_str.strip():
                self.speak("How long should I set the timer for?")
                duration_str = self.listen(timeout=15)
                if not duration_str:
                    self.speak("Sorry, I did not catch the duration!")
                    return

            duration_text = duration_str.lower().strip()
            number = self.extract_number(duration_text)

            if number is None:
                self.speak("Sorry, I could not find a number. Try saying 5 minutes or ten seconds.")
                return

            if "second" in duration_text:
                total_seconds = number
                unit = "second" if number == 1 else "seconds"
            elif "minute" in duration_text:
                total_seconds = number * 60
                unit = "minute" if number == 1 else "minutes"
            elif "hour" in duration_text:
                total_seconds = number * 3600
                unit = "hour" if number == 1 else "hours"
            else:
                self.speak("Please say seconds, minutes, or hours.")
                return

            self.speak(f"Timer started for {number} {unit}!")

            def timer_thread():
                time.sleep(total_seconds)
                user_name = self.state.get_setting("user_name", "Boss")
                self._alert_queue.put(f"Hey {user_name}! Your {number} {unit} timer is done!")

            threading.Thread(target=timer_thread, daemon=True).start()
        except Exception as e:
            self.speak("Sorry, I could not start that timer!")
            print(f"[assistant] timer error: {e}")

    # ==================================================================
    #   CALCULATOR
    # ==================================================================

    def calculate(self, expression):
        try:
            for prefix in ["calculate", "compute", "solve", "what's", "what is",
                           "how much is", "how much", "tell me", "find", "give me"]:
                expression = expression.replace(prefix, "")
            expression = expression.replace(" the ", " ").strip()

            if not expression:
                self.speak("What would you like me to calculate?")
                expression = self.listen(timeout=15)
                if not expression:
                    self.speak("Sorry, I did not catch that!")
                    return

            expression = self.convert_word_numbers(expression)
            expression = re.sub(r'(\d+)\s*point\s*(\d+)', r'\1.\2', expression)
            e = expression.strip()

            if e in ("pi", "value of pi"):
                self.speak(f"Pi is approximately {round(math.pi, 5)}")
                return
            if e in ("e", "value of e", "euler", "eulers number"):
                self.speak(f"Euler's number is approximately {round(math.e, 5)}")
                return
            if re.search(r'square root of|square root|sqrt', expression):
                n = float(re.sub(r'square root of|square root|sqrt', '', expression).strip())
                self.speak(f"Square root of {n} is {round(math.sqrt(n), 4)}")
                return
            if re.search(r'cube root of|cube root', expression):
                n = float(re.sub(r'cube root of|cube root', '', expression).strip())
                self.speak(f"Cube root of {n} is {round(n ** (1/3), 4)}")
                return
            if "squared" in expression:
                n = float(expression.replace("squared", "").strip())
                self.speak(f"{n} squared is {round(n**2, 4)}")
                return
            if "cubed" in expression:
                n = float(expression.replace("cubed", "").strip())
                self.speak(f"{n} cubed is {round(n**3, 4)}")
                return
            if "factorial" in expression:
                n = int(re.sub(r'factorial of|factorial', '', expression).strip())
                self.speak(f"Factorial of {n} is {math.factorial(n)}")
                return
            if "percent of" in expression:
                parts = expression.split("percent of")
                pct, total = float(parts[0].strip()), float(parts[1].strip())
                self.speak(f"{pct} percent of {total} is {round((pct/100)*total, 2)}")
                return
            if re.search(r'\b(cosine of|cosine|cos)\b', expression):
                a = float(re.sub(r'\b(cosine of|cosine|cos)\b', '', expression).strip())
                self.speak(f"Cosine of {a} degrees is {round(math.cos(math.radians(a)), 4)}")
                return
            if re.search(r'\b(sine of|sine|sin|sign)\b', expression):
                a = float(re.sub(r'\b(sine of|sine|sin|sign)\b', '', expression).strip())
                self.speak(f"Sine of {a} degrees is {round(math.sin(math.radians(a)), 4)}")
                return
            if re.search(r'\b(tangent of|tangent|tan)\b', expression):
                a = float(re.sub(r'\b(tangent of|tangent|tan)\b', '', expression).strip())
                self.speak(f"Tangent of {a} degrees is {round(math.tan(math.radians(a)), 4)}")
                return
            if re.search(r'natural log of|natural log|\bln\b', expression):
                n = float(re.sub(r'natural log of|natural log|\bln\b', '', expression).strip())
                self.speak(f"Natural log of {n} is {round(math.log(n), 4)}")
                return
            if re.search(r'\b(log of|log)\b', expression):
                n = float(re.sub(r'\b(log of|log)\b', '', expression).strip())
                self.speak(f"Log of {n} is {round(math.log10(n), 4)}")
                return
            if "half of" in expression:
                n = float(expression.replace("half of", "").strip())
                self.speak(f"Half of {n} is {round(n/2, 4)}")
                return
            if re.search(r'\bdouble\b', expression):
                n = float(re.sub(r'\bdouble\b', '', expression).strip())
                self.speak(f"Double of {n} is {round(n*2, 4)}")
                return
            if re.search(r'\btriple\b', expression):
                n = float(re.sub(r'\btriple\b', '', expression).strip())
                self.speak(f"Triple of {n} is {round(n*3, 4)}")
                return
            if re.search(r'\b(mod|modulo|remainder)\b', expression):
                clean = re.sub(r'remainder of|remainder when|remainder', '', expression)
                clean = re.sub(r'divided by|modulo|mod', 'MOD', clean)
                parts = clean.split('MOD')
                if len(parts) == 2:
                    a, b = float(parts[0].strip()), float(parts[1].strip())
                    self.speak(f"{int(a)} mod {int(b)} is {int(a%b)}")
                    return
            if "from" in expression and re.search(r'\b(subtract|take)\b', expression):
                clean = re.sub(r'\b(subtract|take|away)\b', '', expression)
                parts = clean.split("from")
                if len(parts) == 2:
                    a, b = float(parts[0].strip()), float(parts[1].strip())
                    self.speak(f"The answer is {round(b-a, 4)}")
                    return

            expression = (expression
                .replace("multiplied by", "*").replace("multiply by", "*")
                .replace("divided by", "/").replace("divide by", "/")
                .replace("to the power of", "**").replace("to the power", "**")
                .replace("raised to", "**").replace("power", "**")
                .replace("plus", "+").replace("add", "+")
                .replace("minus", "-").replace("subtract", "-")
                .replace("times", "*").replace("multiply", "*")
                .replace("into", "*").replace("divide", "/")
                .replace("over", "/")
            )
            expression = re.sub(r'\bx\b', '*', expression)
            expression = re.sub(r'\bby\b', '/', expression)
            expression = re.sub(r'\band\b', '+', expression)
            expression = re.sub(r'\bnegative\b', '-', expression)
            expression = re.sub(r'[^0-9+\-*/.()\s]', '', expression)
            expression = re.sub(r'\s+', ' ', expression).strip()

            if not expression:
                self.speak("Sorry, I could not understand the math expression!")
                return

            result = round(eval(expression), 4)
            if result == int(result):
                result = int(result)
            self.speak(f"The answer is {result}")
        except ZeroDivisionError:
            self.speak("Sorry, you cannot divide by zero!")
        except Exception as e:
            self.speak("Sorry, I could not calculate that!")
            print(f"[assistant] calc error: {e}")

    # ==================================================================
    #   NOTES
    # ==================================================================

    def take_note(self, task):
        try:
            note_text = (task or "").replace("take a note", "").replace("make a note", "") \
                .replace("note down", "").replace("save note", "").replace("remember", "").strip()
            if not note_text:
                self.speak("What would you like me to note down?")
                note_text = self.listen(timeout=15)
                if not note_text:
                    self.speak("Sorry, I did not catch that!")
                    return

            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
            entry = f"[{timestamp}] {note_text}"
            self.state.add_note(entry)

            with open("sky_notes.txt", "a") as f:
                f.write(entry + "\n")

            self.speak(f"Got it! I have noted: {note_text}")
        except Exception as e:
            self.speak("Sorry, I could not save that note!")
            print(f"[assistant] note error: {e}")

    def show_notes(self, query=None):
        try:
            if not os.path.exists("sky_notes.txt"):
                self.speak("You have no notes saved yet!")
                return
            with open("sky_notes.txt", "r") as f:
                lines = [line.strip() for line in f if line.strip()]
            if not lines:
                self.speak("You have no notes saved yet!")
                return

            total = len(lines)
            q = (query or "").lower()
            last_idx = self.state.last_shown_note

            if any(w in q for w in ["latest", "last", "newest", "recent"]):
                last_idx = total - 1
                self.speak(f"Your latest note: {lines[last_idx]}")
            elif any(w in q for w in ["oldest", "first", "earliest"]):
                last_idx = 0
                self.speak(f"Your oldest note: {lines[0]}")
            elif any(w in q for w in ["again", "repeat"]):
                if last_idx is not None:
                    self.speak(f"Note {last_idx+1}: {lines[last_idx]}")
                else:
                    self.speak("I haven't read a note yet!")
            elif any(w in q for w in ["previous", "before"]):
                if last_idx is not None and last_idx > 0:
                    last_idx -= 1
                    self.speak(f"Note {last_idx+1}: {lines[last_idx]}")
                else:
                    self.speak("That is the oldest note!")
            elif any(w in q for w in ["next", "after"]):
                if last_idx is not None and last_idx < total - 1:
                    last_idx += 1
                    self.speak(f"Note {last_idx+1}: {lines[last_idx]}")
                else:
                    self.speak("That is the latest note!")
            elif any(w in q for w in ["all", "everything", "five"]):
                count = min(5, total)
                self.speak(f"Here are your last {count} notes.")
                for i, line in enumerate(lines[-count:]):
                    self.speak(f"Note {total-count+i+1}: {line}")
                last_idx = total - 1
            else:
                num = self.extract_number(q)
                if num is not None and 1 <= num <= total:
                    last_idx = num - 1
                    self.speak(f"Note {num}: {lines[last_idx]}")
                else:
                    self.speak(f"You have {total} note{'s' if total != 1 else ''}.")
                    last_idx = total - 1
                    self.speak(f"Your latest note: {lines[last_idx]}")
                    if total > 1:
                        self.speak("Say next, previous, or a number to browse.")

            self.state.last_shown_note = last_idx
        except Exception as e:
            self.speak("Sorry, I could not read your notes!")
            print(f"[assistant] notes error: {e}")

    # ==================================================================
    #   SEND EMAIL
    # ==================================================================

    def send_email(self, contact_name):
        try:
            recipient_email = None
            recipient_name = None
            contacts = self.state.get_setting("contacts", {})

            if contact_name:
                for name, address in contacts.items():
                    if name in contact_name.lower():
                        recipient_name, recipient_email = name, address
                        break

            if not recipient_email:
                self.speak("Who would you like to send the email to?")
                spoken = self.listen(timeout=15)
                if not spoken:
                    self.speak("Sorry, I did not catch that!")
                    return
                for name, address in contacts.items():
                    if name in spoken.lower():
                        recipient_name, recipient_email = name, address
                        break

            if not recipient_email:
                self.speak("Sorry, I could not find that person in your contacts. Try adding them first!")
                return

            self.speak(f"What is the subject of the email to {recipient_name}?")
            subject = self.listen(timeout=20)
            if not subject:
                self.speak("Sorry, I did not catch the subject!")
                return

            self.speak("What should the email say?")
            body = self.listen(timeout=30)
            if not body:
                self.speak("Sorry, I did not catch the message!")
                return

            self.speak(f"Sending email to {recipient_name} with subject {subject}. Say yes to confirm.")
            confirm = self.listen(timeout=10)

            if not confirm or not any(w in confirm for w in ["yes", "send", "go", "okay", "ok"]):
                self.speak("Email cancelled!")
                return

            msg = MIMEMultipart()
            msg["From"] = SENDER_EMAIL
            msg["To"] = recipient_email
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "plain"))

            with smtplib.SMTP("smtp.gmail.com", 587) as server:
                server.starttls()
                server.login(SENDER_EMAIL, SENDER_PASSWORD)
                server.sendmail(SENDER_EMAIL, recipient_email, msg.as_string())

            self.speak(f"Email sent to {recipient_name} successfully!")
        except smtplib.SMTPAuthenticationError:
            self.speak("Authentication failed! Please check your Gmail and App Password in the .env file.")
        except Exception as e:
            self.speak("Sorry, something went wrong with the email!")
            print(f"[assistant] email error: {e}")

    # ==================================================================
    #   WEATHER
    # ==================================================================

    def get_weather(self, city):
        target = city if city else self.state.get_setting("default_city")
        try:
            response = req.get(
                f"https://api.openweathermap.org/data/2.5/weather"
                f"?q={target}&appid={WEATHER_API_KEY}&units=metric",
                timeout=5,
            )
            data = response.json()

            if data.get("cod") != 200:
                self.speak(f"Sorry, I could not find weather data for {target}.")
                return

            temp = round(data["main"]["temp"])
            feels_like = round(data["main"]["feels_like"])
            condition = data["weather"][0]["description"]
            main_weather = data["weather"][0]["main"].lower()
            humidity = data["main"]["humidity"]
            wind_speed = round(data.get("wind", {}).get("speed", 0) * 3.6)

            feels_part = f", though it feels more like {feels_like}" if abs(feels_like - temp) >= 2 else ""

            if wind_speed < 5:
                wind_part = "Winds are calm."
            elif wind_speed < 20:
                wind_part = f"A light breeze at {wind_speed} kilometres per hour."
            elif wind_speed < 40:
                wind_part = f"It is a bit windy at {wind_speed} kilometres per hour."
            else:
                wind_part = f"Strong winds at {wind_speed} kilometres per hour, be careful outside."

            if humidity > 80:
                humidity_part = f"Humidity is high at {humidity} percent, it might feel sticky."
            elif humidity > 60:
                humidity_part = f"Humidity is moderate at {humidity} percent."
            elif humidity > 30:
                humidity_part = f"Humidity is comfortable at {humidity} percent."
            else:
                humidity_part = f"The air is quite dry at {humidity} percent humidity."

            if "thunderstorm" in main_weather:
                advice = "There is a thunderstorm, best to stay indoors."
            elif "rain" in main_weather or "drizzle" in main_weather:
                advice = "You might want to grab an umbrella before heading out."
            elif "snow" in main_weather:
                advice = "It is snowing! Bundle up warm."
            elif any(w in main_weather for w in ["fog", "mist", "haze"]):
                advice = "Visibility is low, drive carefully."
            elif temp >= 38:
                advice = "It is extremely hot. Stay hydrated!"
            elif temp >= 33:
                advice = "Quite hot outside, drink plenty of water."
            elif temp >= 28:
                advice = "Nice and warm, great weather to be outdoors."
            elif temp >= 20:
                advice = "Pleasant weather, enjoy the day!"
            elif temp >= 10:
                advice = "A bit cool, a light jacket would be a good idea."
            elif temp >= 0:
                advice = "It is cold, dress warmly!"
            else:
                advice = "It is freezing out there, bundle up well!"

            self.speak(
                f"It is currently {temp} degrees{feels_part}, with {condition}. "
                f"{wind_part} {humidity_part} {advice}"
            )
        except Exception as e:
            self.speak("Sorry, I could not get the weather right now!")
            print(f"[assistant] weather error: {e}")

    # ==================================================================
    #   OPEN APPS
    # ==================================================================

    def open_app(self, command):
        try:
            app = (command or "").lower().strip()

            if "notepad" in app:
                self.speak("Opening Notepad!")
                os.startfile("notepad.exe")
            elif "camera" in app:
                self.speak("Opening Camera!")
                subprocess.Popen("start microsoft.windows.camera:", shell=True)
            elif any(w in app for w in ["chrome", "browser"]):
                self.speak("Opening Chrome!")
                try:
                    os.startfile("C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe")
                except Exception:
                    webbrowser.open("https://www.google.com")
            elif any(w in app for w in ["explorer", "file manager", "files"]):
                self.speak("Opening File Explorer!")
                os.startfile("explorer.exe")
            elif any(w in app for w in ["calculator", "calc"]):
                self.speak("Opening Calculator!")
                os.startfile("calc.exe")
            elif any(w in app for w in ["media player", "music", "wmp"]):
                self.speak("Opening Media Player!")
                try:
                    os.startfile("wmplayer.exe")
                except Exception:
                    self.speak("Media player not found!")
            elif "excel" in app:
                self.speak("Opening Excel!")
                try:
                    os.startfile("excel.exe")
                except Exception:
                    self.speak("Excel not found!")
            elif "word" in app:
                self.speak("Opening Word!")
                try:
                    os.startfile("winword.exe")
                except Exception:
                    self.speak("Word not found!")
            elif any(w in app for w in ["task manager", "taskmgr"]):
                self.speak("Opening Task Manager!")
                os.startfile("taskmgr.exe")
            elif "spotify" in app:
                self.speak("Opening Spotify!")
                try:
                    os.startfile("spotify.exe")
                except Exception:
                    webbrowser.open("https://open.spotify.com")
            elif any(w in app for w in ["vs code", "vscode", "visual studio code"]):
                self.speak("Opening VS Code!")
                try:
                    subprocess.Popen(["code"], shell=True)
                except Exception:
                    self.speak("VS Code not found!")
            elif "paint" in app:
                self.speak("Opening Paint!")
                os.startfile("mspaint.exe")
            elif any(w in app for w in ["cmd", "command prompt", "terminal"]):
                self.speak("Opening Command Prompt!")
                os.startfile("cmd.exe")
            elif "settings" in app:
                self.speak("Opening Settings!")
                subprocess.Popen(["start", "ms-settings:"], shell=True)
            else:
                self.speak(f"Sorry, I do not know how to open {app} yet!")
        except Exception as e:
            self.speak("Sorry, I could not open that application!")
            print(f"[assistant] open_app error: {e}")

    # ==================================================================
    #   MAIN LOOP
    # ==================================================================

    def run(self):
        """Entry point for the background thread. Blocks until stop()."""
        threading.Thread(target=self._reminder_loop, daemon=True).start()
        threading.Thread(target=self._alert_monitor_loop, daemon=True).start()

        self._is_awake = False
        last_activity = time.time()

        self._set_state(AssistantState.IDLE)
        self.speak(f"{self.state.get_setting('ai_name')} is ready. "
                   f"Say hey {self.state.get_setting('ai_name').lower()} to wake me up!")

        while not self._stop_event.is_set():
            ai_name = self.state.get_setting("ai_name")
            user_name = self.state.get_setting("user_name")
            wake_words = self.state.get_setting("wake_words")
            sleep_timeout = self.state.get_setting("sleep_timeout")

            self.check_alerts()

            # ---- SLEEP MODE -----------
            if not self._is_awake:
                self._set_state(AssistantState.IDLE)
                command = self.listen()
                self.check_alerts()
                if not command:
                    continue

                woke_up = False
                remaining_command = ""
                for wake in wake_words:
                    if wake in command:
                        woke_up = True
                        remaining_command = command.replace(wake, "").strip()
                        break

                if not woke_up:
                    continue

                self._is_awake = True
                last_activity = time.time()
                self.wake_detected.emit()
                self._set_state(AssistantState.WAKE_ACK)
                self.speak(f"Yes {user_name}!")

                if remaining_command:
                    command = remaining_command
                else:
                    self._set_state(AssistantState.LISTENING)
                    command = self.listen(timeout=15)
                    self.check_alerts()
                    if not command:
                        continue
                    last_activity = time.time()

            # ---- AWAKE MODE ------------------------------------------
            else:
                self._set_state(AssistantState.LISTENING)
                command = self.listen(timeout=15)
                self.check_alerts()

                if not command:
                    if time.time() - last_activity > sleep_timeout:
                        self._is_awake = False
                        self._set_state(AssistantState.IDLE)
                        self.speak(f"Going to sleep. Say hey {ai_name.lower()} to wake me up again.")
                        self.sleep_requested.emit()
                    continue

                last_activity = time.time()

            # ---- PROCESS ------------------------------------------------
            self.user_text.emit(command)
            self._set_state(AssistantState.PROCESSING)

            understood = self.try_fast_local_intent(command) or self.understand_command(command)
            intent = understood.get("intent", "unknown")
            print(f"[assistant] intent: {intent}")

            self._dispatch(intent, understood, command)

            self.check_alerts()
            if not self._stop_event.is_set():
                self._set_state(AssistantState.IDLE if not self._is_awake else AssistantState.LISTENING)

    def _dispatch(self, intent, understood, command):
        user_name = self.state.get_setting("user_name")
        ai_name = self.state.get_setting("ai_name")

        if intent == "greeting":
            self.speak(f"Hello {user_name}! How can I help you?")
        elif intent == "how_are_you":
            self.speak(f"I am doing great {user_name}, thank you for asking!")
        elif intent == "name":
            self.speak(f"My name is {ai_name}, your personal AI voice assistant!")
        elif intent == "time_and_date":
            now = datetime.datetime.now()
            self.speak(f"Today is {now.strftime('%B %d %Y')} and the time is {now.strftime('%I:%M %p')}.")
        elif intent == "time":
            self.speak(f"The current time is {datetime.datetime.now().strftime('%I:%M %p')}.")
        elif intent == "date":
            self.speak(f"Today is {datetime.datetime.now().strftime('%B %d %Y')}.")
        elif intent == "reminder_set":
            self.set_reminder(understood.get("task"), understood.get("time"))
        elif intent == "reminder_show":
            self.show_reminders()
        elif intent == "timer":
            self.set_timer(understood.get("duration"))
        elif intent == "note_take":
            self.take_note(understood.get("task") or command)
        elif intent == "note_show":
            self.show_notes(command)
        elif intent == "send_email":
            self.send_email(understood.get("contact"))
        elif intent == "add_contact":
            self.add_contact(command)
        elif intent == "calculate":
            self.calculate(understood.get("expression") or command)
        elif intent == "weather":
            self.get_weather(understood.get("city"))
        elif intent == "ask":
            self.answer_question(understood.get("topic") or command)
        elif intent == "search":
            topic = understood.get("topic") or command
            reference_words = ["that", "this", "it", "same"]
            last_query = self.state.get_last_query()
            if any(w in (topic or "").lower() for w in reference_words) and last_query:
                topic = last_query
                self.speak(f"Searching for {last_query}.")
            else:
                self.state.set_last_query(topic)
                self.speak(f"Searching for {topic}.")
            self.open_chrome_search(topic)
        elif intent == "open_app":
            self.open_app(understood.get("app") or command)
        elif intent == "volume_control":
            self.control_volume(understood.get("task") or command, understood.get("action"), understood.get("value"))
        elif intent == "brightness_control":
            self.control_brightness(understood.get("task") or command, understood.get("action"), understood.get("value"))
        elif intent == "change":
            self.customize(understood.get("setting"), understood.get("new_value"), command)
        elif intent == "joke":
            jokes = [
                "Why do programmers prefer dark mode? Because light attracts bugs!",
                "Why did the computer go to the doctor? Because it had a virus!",
                "What do you call a computer that sings? A Dell!",
                "Why do Java developers wear glasses? Because they don't C sharp!",
                "How many programmers does it take to change a light bulb? None, that is a hardware problem!",
                "Why was the computer cold? It left its Windows open!",
                "Why did the programmer quit his job? Because he did not get arrays!",
                "What is a computer's favourite snack? Microchips!",
            ]
            self.speak(random.choice(jokes))
        elif intent == "small_talk":
            reply = understood.get("reply")
            self.speak(self.clean_ai_text(reply) if reply else "That is interesting! Tell me more.")
        elif intent == "sleep":
            self.speak(f"Okay, going to sleep. Goodbye {user_name}!")
            self._is_awake = False
            self.sleep_requested.emit()
        else:
            self.answer_question(command)

    # ------------------------------------------------------------------
    # called from the GUI thread only
    # ------------------------------------------------------------------
    def stop(self):
        self._stop_event.set()
        self.audio.stop()