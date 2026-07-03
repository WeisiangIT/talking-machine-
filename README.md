# 🎙️ Daisey

> A privacy-first, real-time voice AI assistant that runs entirely on your local hardware.

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9+-blue.svg)](https://python.org)
[![Platform](https://img.shields.io/badge/platform-Raspberry%20Pi%20%7C%20Linux%20%7C%20macOS%20%7C%20Windows-lightgrey.svg)]()

---

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Demo](#demo)
- [Architecture](#architecture)
- [Quick Start](#quick-start)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Running Daisey](#running-daisey)
- [Configuration](#configuration)
- [Hardware Targets](#hardware-targets)
- [Project Structure](#project-structure)
- [API Reference](#api-reference)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Acknowledgements](#acknowledgements)

---

## 🔭 Overview

Daisey is a **fully local voice conversation system**. It combines a browser-based interface with a local large language model (via LM Studio) and on-device text-to-speech synthesis — enabling natural spoken dialogue without cloud dependencies, subscription fees, or data leaving your network.

**Why Daisey?**

| Cloud Assistants | Daisey |
|-----------------|--------|
| Requires internet | ✅ Works offline |
| Monthly fees | ✅ Free forever |
| Sends data to third parties | ✅ 100% private |
| Limited customization | ✅ Fully open source |

---

## ✨ Features

### Core
- 🎤 **Wake Word Activation** — Start hands-free with "hello daisey" or click to begin
- 🧠 **Local LLM Integration** — Connects to LM Studio for text generation
- 🔊 **On-Device TTS** — Piper or Kokoro voices, no cloud APIs
- ⏱️ **Smart Silence Detection** — Auto-submits after 2 seconds of silence
- 🛑 **Interruptible Responses** — Speak anytime to cut off AI audio instantly

### UX
- 📊 **Real-time Audio Meter** — Visual feedback while speaking
- 🔵 **Connection Status Dot** — Green (connected) / Yellow (connecting) / Red (disconnected)
- 💬 **Smart Chat Scroll** — Auto-scrolls unless you manually scroll up to read history
- ⌨️ **Keyboard Shortcuts** — `Space` to start, `Escape` to stop

### Privacy
- 🔒 Zero network calls to external APIs
- 🏠 All inference runs on your hardware
- 📂 No audio or conversation data stored

---

## 🎬 Demo

*[Add GIF or screenshot here]*
