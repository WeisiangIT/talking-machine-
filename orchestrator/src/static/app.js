const WAKE_WORD = "hello daisey";
const SHUTDOWN_WORD = "turnoff daisey";
const IDLE_TIMEOUT_MS = 60000;
const SPEECH_END_MS = 2000;
const MIN_RECORDING_MS = 900;

const stateEl = document.querySelector("#state");
const conversationButton = document.querySelector("#conversationButton");
const stopButton = document.querySelector("#stopButton");
const muteButton = document.querySelector("#muteButton");
const clearButton = document.querySelector("#clearButton");
const connectionDot = document.querySelector("#connectionDot");
const scrollHint = document.querySelector("#scrollHint");
const meterBar = document.querySelector("#meterBar");
const conversationEl = document.querySelector("#conversation");

let socket, stream, audioContext, analyser, meterData, mediaRecorder, recognition;
let currentAiAudio = null;
let sessionId = null;
let micStarted = false;
let conversationActive = false;
let recording = false;
let startedRecordingAt = 0;
let lastAudioAt = Date.now();
let lastSpeechAt = 0;
let aiFinishedAt = 0;
let isMuted = false;
let isUserScrolledUp = false;

function setState(text, variant = "") {
  stateEl.textContent = text;
  stateEl.className = `state ${variant}`.trim();
}

function updateConnection(status) {
  connectionDot.className = `connection-dot ${status}`;
}

function addMessage(role, text) {
  if (!text) return;

  const message = document.createElement("div");
  message.className = `message ${role}`;

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;

  message.appendChild(bubble);
  conversationEl.appendChild(message);

  if (!isUserScrolledUp) {
    conversationEl.scrollTop = conversationEl.scrollHeight;
  } else {
    scrollHint.classList.add("visible");
  }
}

function normalize(text) {
  return text.toLowerCase().replace(/[^\w\s]/g, "").replace(/\s+/g, " ").trim();
}

function wsUrl() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws/voice`;
}

function connectSocket() {
  if (socket && socket.readyState <= WebSocket.OPEN) return;

  updateConnection("connecting");
  socket = new WebSocket(wsUrl());
  socket.binaryType = "arraybuffer";

  socket.onopen = () => {
    updateConnection("connected");
    setState(conversationActive ? "Listening" : "Waiting", conversationActive ? "active" : "");
  };

  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);

    if (message.type === "started") sessionId = message.session_id;

    if (message.type === "result") {
      sessionId = message.session_id;
      addMessage("user", message.transcription);
      addMessage("assistant", message.response);

      if (message.audio_url && !isMuted) {
        if (currentAiAudio) {
          currentAiAudio.onended = null;
          currentAiAudio.pause();
          currentAiAudio.currentTime = 0;
        }
        currentAiAudio = new Audio(message.audio_url);
        currentAiAudio.play().catch(() => {});
        currentAiAudio.onended = () => {
          aiFinishedAt = Date.now();
          currentAiAudio = null;
        };
      } else if (message.audio_url) {
        aiFinishedAt = Date.now();
      }

      setState(conversationActive ? "Listening" : "Waiting", conversationActive ? "active" : "");
    }

    if (message.type === "error") {
      setState("Error", "error");
      addMessage("system", message.message);
    }
  };

  socket.onclose = () => {
    updateConnection("disconnected");
    if (micStarted) setTimeout(connectSocket, 1200);
  };
}

async function startMic() {
  if (micStarted) return;

  stream = await navigator.mediaDevices.getUserMedia({ audio: true });

  audioContext = new AudioContext();
  const source = audioContext.createMediaStreamSource(stream);
  analyser = audioContext.createAnalyser();
  analyser.fftSize = 2048;
  meterData = new Uint8Array(analyser.fftSize);
  source.connect(analyser);

  mediaRecorder = new MediaRecorder(stream, { mimeType: pickMimeType() });
  mediaRecorder.ondataavailable = async (event) => {
    if (!event.data.size || !socket || socket.readyState !== WebSocket.OPEN) return;
    socket.send(await event.data.arrayBuffer());
  };

  micStarted = true;
  stopButton.disabled = false;

  connectSocket();
  startWakeWordRecognition();
  requestAnimationFrame(updateMeter);

  addMessage("system", `Say "${WAKE_WORD}" to start. Say "${SHUTDOWN_WORD}" to stop.`);
}

function pickMimeType() {
  const types = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
  return types.find(type => MediaRecorder.isTypeSupported(type)) || "";
}

function startWakeWordRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (!SpeechRecognition) {
    addMessage("system", "Wake word detection needs Chrome or Edge for this test page.");
    return;
  }

  recognition = new SpeechRecognition();
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.lang = "en-US";

  recognition.onresult = (event) => {
    const transcript = Array.from(event.results)
      .slice(event.resultIndex)
      .map(result => result[0].transcript)
      .join(" ");

    const clean = normalize(transcript);

    if (clean.includes(WAKE_WORD)) activateConversation("Wake word heard");
    if (clean.includes(SHUTDOWN_WORD)) deactivateConversation("Turned off by voice");
  };

  recognition.onend = () => {
    if (micStarted) recognition.start();
  };

  recognition.start();
}

function activateConversation(reason) {
  if (conversationActive) return;

  conversationActive = true;
  lastAudioAt = Date.now();
  lastSpeechAt = 0;
  aiFinishedAt = 0;

  setState("Listening", "active");
  addMessage("system", reason);

  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "start", session_id: sessionId }));
  }
}

function deactivateConversation(reason) {
  if (!conversationActive) return;

  conversationActive = false;
  stopRecording(true);

  if (currentAiAudio) {
    currentAiAudio.onended = null;
    currentAiAudio.pause();
    currentAiAudio.currentTime = 0;
    currentAiAudio = null;
  }

  aiFinishedAt = 0;

  setState("Waiting");
  addMessage("system", reason);

  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "shutdown", session_id: sessionId }));
  }
}

function startRecording() {
  if (!conversationActive || recording || mediaRecorder.state !== "inactive") return;

  recording = true;
  startedRecordingAt = Date.now();

  socket?.send(JSON.stringify({ type: "start", session_id: sessionId }));
  mediaRecorder.start(500);
  setState("Recording", "active");
}

function stopRecording(cancel = false) {
  if (!recording || mediaRecorder.state === "inactive") return;

  recording = false;
  mediaRecorder.stop();

  const duration = Date.now() - startedRecordingAt;
  const type = cancel || duration < MIN_RECORDING_MS ? "cancel" : "commit";

  if (type === "commit") {
    setState("Processing…", "processing");
  } else if (!cancel && conversationActive) {
    setState("Listening", "active");
  }

  setTimeout(() => {
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({
        type,
        session_id: sessionId,
        mime_type: mediaRecorder.mimeType
      }));
    }
  }, 160);
}

function updateMeter() {
  analyser.getByteTimeDomainData(meterData);

  let sum = 0;
  for (const value of meterData) {
    const centered = value - 128;
    sum += centered * centered;
  }

  const rms = Math.sqrt(sum / meterData.length) / 128;
  meterBar.style.width = `${Math.min(100, Math.round(rms * 280))}%`;

  const now = Date.now();
  const speaking = rms > 0.035;

  if (conversationActive && speaking) {
    lastAudioAt = now;
    lastSpeechAt = now;
    aiFinishedAt = 0;

    if (currentAiAudio) {
      currentAiAudio.onended = null;
      currentAiAudio.pause();
      currentAiAudio.currentTime = 0;
      currentAiAudio = null;
    }

    startRecording();
  }

  if (conversationActive && recording && lastSpeechAt && now - lastSpeechAt > SPEECH_END_MS) {
    stopRecording();
  }

  if (conversationActive && !recording && !currentAiAudio) {
    const idleSince = aiFinishedAt > 0 ? aiFinishedAt : lastAudioAt;
    if (now - idleSince > IDLE_TIMEOUT_MS) {
      deactivateConversation("No audio for 1 minute");
    }
  }

  requestAnimationFrame(updateMeter);
}

// Keyboard shortcuts
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !e.repeat && e.target === document.body) {
    e.preventDefault();
    conversationButton.click();
  }
  if (e.code === "Escape") {
    stopButton.click();
  }
});

// Smart scroll
conversationEl.addEventListener("scroll", () => {
  const threshold = 50;
  const atBottom = conversationEl.scrollHeight - conversationEl.scrollTop - conversationEl.clientHeight <= threshold;
  isUserScrolledUp = !atBottom;
  if (atBottom) scrollHint.classList.remove("visible");
});

scrollHint.onclick = () => {
  conversationEl.scrollTop = conversationEl.scrollHeight;
  scrollHint.classList.remove("visible");
  isUserScrolledUp = false;
};

// Button handlers
conversationButton.onclick = () => {
  if (!micStarted) {
    startMic().then(() => {
      activateConversation("Started manually");
    }).catch(error => {
      setState("Mic blocked", "error");
      addMessage("system", error.message);
    });
  } else {
    activateConversation("Started manually");
  }
};

stopButton.onclick = () => deactivateConversation("Turned off manually");

muteButton.onclick = () => {
  isMuted = !isMuted;
  muteButton.textContent = isMuted ? "🔇 Unmute AI" : "🔊 Mute AI";
  muteButton.classList.toggle("muted", isMuted);
  if (isMuted && currentAiAudio) {
    currentAiAudio.onended = null;
    currentAiAudio.pause();
    currentAiAudio.currentTime = 0;
    currentAiAudio = null;
  }
};

clearButton.onclick = () => {
  conversationEl.innerHTML = "";
  addMessage("system", "Chat cleared.");
};