

# 🎙️  AI Voice Assistant

### A cyberpunk-styled desktop voice assistant built with Python & PySide6

[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/GUI-PySide6-41CD52?style=for-the-badge&logo=qt&logoColor=white)](https://pypi.org/project/PySide6/)
[![Groq](https://img.shields.io/badge/AI-Groq%20%2B%20NVIDIA-F06529?style=for-the-badge)](https://groq.com/)
[![Edge TTS](https://img.shields.io/badge/TTS-Edge--TTS-0078D4?style=for-the-badge&logo=microsoft&logoColor=white)](https://pypi.org/project/edge-tts/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

---

> Wake-word activated · LLM-powered intent understanding · Audio-reactive waveform · Real-time TTS with word-synced chat bubbles

</div>

---

## 📸 Screenshots

### Idle — Waveform & Chat Bubble
![Sky Voice Assistant — Idle State with Chat Bubble](S1.png)

### Listening & Timer Alert
![Sky Voice Assistant — Listening State with Timer](S2.png)

### Answering a Knowledge Question
![Sky Voice Assistant — Answering a Question](S3.png)

---

## ✨ Features

**🗣️ Voice Interaction**
- Wake-word activation — say *"Hey Sky"* (or any custom wake word) to bring the assistant to the foreground
- Continuous listening with automatic speech-to-text via **Groq Whisper** (fallback to Google Speech Recognition)
- Natural text-to-speech using **Microsoft Edge TTS** with 100+ voices, adjustable speed, and real-time word boundaries
- Word-boundary-synced chat bubbles that fade each word as it's spoken

**🧠 LLM-Powered Intelligence**
- Intent classification via **Groq (Llama 3.3 70B)** → **NVIDIA NIM** → keyword fallback — a three-tier graceful degradation chain
- Fast local intent matching for common phrases (time, date, greetings) that skip the network entirely
- General Q&A powered by Groq/NVIDIA — ask *"Who is..."*, *"What is..."*, *"Explain..."* and get a concise spoken answer
- Falls back to a Chrome Google search when AI answers aren't sufficient

**⏰ Productivity**
- **Reminders** — set reminders with natural date parsing (*"tomorrow"*, *"next Monday"*, *"July 20"*), with smart time-past detection
- **Timers** — set countdown timers in seconds, minutes, or hours
- **Notes** — take, browse (latest/oldest/next/previous), and persist notes to disk
- **Calculator** — spoken math including trig, logarithms, factorials, square/cube roots, percentages, and modular arithmetic
- **Email** — compose and send emails via Gmail SMTP with contact lookup and voice confirmation

**🖥️ System Control (Windows)**
- **Volume** — increase, decrease, set, mute, unmute, check, or blast to max
- **Brightness** — increase, decrease, set to a specific level, or check current brightness
- **Open Apps** — launch Notepad, Chrome, Calculator, File Explorer, VS Code, Spotify, Settings, Task Manager, and more

**🌦️ Weather**
- Live weather from **OpenWeatherMap** with natural-language summaries
- Temperature, feels-like, wind speed with phrasing, humidity commentary, and condition-based advice
- Configurable default city

**⚙️ Customization**
- Change the assistant's name, your name, voice, speech speed, default city, and wake words — all by voice
- Persistent settings saved to JSON
- Contacts management for quick email addressing

**🎨 Cyberpunk GUI**
- Frameless, resizable window with a custom title bar
- Deep-space circuit-board background with procedurally generated traces and nodes
- **16-line audio-reactive waveform** with a cyan → magenta gradient that pulses with the assistant's voice
- Gradient-bordered chat bubbles with word-by-word fade animation synced to TTS playback
- System tray integration — minimize to tray, restore with wake word or tray click
- Smooth pop-in animation (opacity + geometry) when waking from tray

---

## 📁 Project Structure

```
voice-assistant/
│
├── main.py                ← Entry point — launches Qt app + assistant thread
├── assistant_core.py      ← Brain — state machine, intent detection, all commands
├── app_window.py          ← GUI — frameless window, waveform, bubble layout, tray
├── chat_bubble.py         ← Gradient-bordered bubbles with word-fade animation
├── audio_engine.py        ← Edge TTS synthesis + audio playback with word-sync
├── waveform_widget.py     ← 16-line audio-reactive waveform widget
│
├── get_settings.json      ← User-editable settings (name, voice, wake words, etc.)
├── requirements.txt       ← Python dependencies
├── .env                   ← API keys (gitignored)
├── .gitignore
│
├── S1.png                 ← Screenshot: Idle state
├── S2.png                 ← Screenshot: Listening + Timer
├── S3.png                 ← Screenshot: Answering a question
├── T3_Demo.mp4            ← Full demo video
│
└── README.md
```

---

## ⚙️ Requirements

- **Python 3.8+**
- **Windows 10/11** (volume/brightness control and app launching use Windows-specific APIs)
- A working **microphone** for voice input
- **Internet connection** for TTS (Edge TTS) and AI features (Groq/NVIDIA)

### Python Dependencies

```
PySide6          — GUI framework
speech_recognition — Microphone capture + Google STT fallback
pyaudio          — Microphone hardware access
edge-tts         — Microsoft Edge text-to-speech
soundfile        — Decode Edge TTS MP3 output
sounddevice      — Real-time audio playback with callbacks
numpy            — Audio waveform analysis
requests         — HTTP calls to AI + weather APIs
python-dotenv    — Load .env file
screen-brightness-control — Monitor brightness adjustment
```

---

## 🚀 Installation & Running

**1. Clone the repository**
```bash
git clone <your-repo-url>
cd voice-assistant
```

**2. Install dependencies**
```bash
pip install -r requirements.txt
```

**3. Set up your API keys**

Create a `.env` file in the project root (or edit the existing one):
```env
GROQ_API_KEY=your_groq_api_key_here
NVIDIA_API_KEY=your_nvidia_api_key_here
WEATHER_API_KEY=your_openweathermap_key_here
SENDER_EMAIL=youremail@gmail.com
SENDER_PASSWORD=your_gmail_app_password_here
```

> **Where to get keys:**
> - **Groq** — Free at [console.groq.com](https://console.groq.com/) (powers intent detection + Q&A)
> - **NVIDIA NIM** — Free tier at [build.nvidia.com](https://build.nvidia.com/) (fallback AI)
> - **OpenWeatherMap** — Free at [openweathermap.org/api](https://openweathermap.org/api) (weather data)
> - **Gmail App Password** — [Google Account → Security → App Passwords](https://myaccount.google.com/apppasswords) (for email sending)

**4. Launch the app**
```bash
python main.py
```

---

## 🖥️ How to Use

1. **Wake it up** — Say *"Hey Sky"* (or your custom wake word). The window pops to the foreground with a smooth animation.
2. **Give a command** — Speak naturally. Sky understands:
   - *"What time is it?"* · *"What's today's date?"*
   - *"What's the weather in London?"*
   - *"Set a reminder to call mum tomorrow at 3 PM"*
   - *"Set a timer for 30 seconds"*
   - *"Take a note: buy groceries"*
   - *"Calculate 15 percent of 200"*
   - *"Send an email to David"*
   - *"Open VS Code"* · *"Volume up"* · *"Brightness 50"*
   - *"Who was Nikola Tesla?"* · *"Explain quantum computing"*
   - *"Tell me a joke"*
3. **Watch the waveform** react in real-time as Sky speaks
4. **Chat bubbles** appear with a gradient border — words fade out one by one in sync with the TTS audio
5. **Say goodbye** — *"Bye"* or *"Go to sleep"* minimizes Sky to the system tray
6. **Customize** — *"Change your name to Eva"* · *"Change my name to Basil"* · *"Change voice"*

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────┐
│                   main.py                       │
│         QApplication + threading setup          │
└──────────┬────────────────────┬─────────────────┘
           │                    │
    ┌──────▼──────┐     ┌──────▼──────────────────┐
    │ app_window  │◄────│   assistant_core.py      │
    │  (GUI)      │ Qt  │   (Background Thread)    │
    │             │Sigs │                          │
    │ • Waveform  │     │ listen → understand →    │
    │ • Bubbles   │     │ dispatch → speak         │
    │ • Tray      │     │                          │
    └──────┬──────┘     │ Groq → NVIDIA → Keyword  │
           │            │ (3-tier intent fallback)  │
    ┌──────▼──────┐     └──────┬───────────────────┘
    │ chat_bubble │            │
    │ waveform_   │     ┌──────▼──────┐
    │   widget    │     │ audio_engine│
    └─────────────┘     │ (Edge TTS)  │
                        └─────────────┘
```

- **Qt Signals** bridge the background assistant thread and the GUI thread — no direct cross-thread calls
- **SharedState** with an `RLock` guards all mutable state (settings, reminders, notes)
- The assistant runs a state machine: `IDLE → WAKE_ACK → LISTENING → PROCESSING → SPEAKING → IDLE`

---

## 🔌 Data Sources & APIs

| Service | Purpose | Required? |
|---------|---------|-----------|
| [Groq](https://groq.com/) | Intent classification (Llama 3.3 70B) + Q&A + Whisper STT | Recommended |
| [NVIDIA NIM](https://build.nvidia.com/) | Fallback intent + Q&A | Optional |
| [OpenWeatherMap](https://openweathermap.org/) | Live weather data | For weather feature |
| [Microsoft Edge TTS](https://pypi.org/project/edge-tts/) | Text-to-speech (online, no API key needed) | Yes (internet) |
| [Google Speech Recognition](https://cloud.google.com/speech-to-text) | Fallback STT (free, undocumented endpoint) | Automatic fallback |
| Gmail SMTP | Send emails | For email feature |

---

## 🎬 Demo

[![Watch the Demo](https://img.shields.io/badge/▶%20Watch%20Demo-T3__Demo.mp4-00B4FF?style=for-the-badge)](T3_Demo.mp4)

> Download or view `T3_Demo.mp4` from the repository for a full walkthrough.

---

## 👨‍💻 Author

**Basil Shaju**

---
