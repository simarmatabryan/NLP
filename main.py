# ================== MATIKAN LOG VOSK ==================
import os
os.environ["VOSK_LOG_LEVEL"] = "-1"

# ================== IMPORT ==================
import sounddevice as sd
import queue
import json
import math
import random
import time
import tkinter as tk
from vosk import Model, KaldiRecognizer
from pythonosc import udp_client
import threading

# ================== CONFIG ==================
SAMPLE_RATE = 16000
BLOCK_SIZE = 1024

# Find and set device by name - look for "zerobandwidth" or use default

def find_device(device_name):
    devices = sd.query_devices()
    print(f"\n📋 All available devices:")
    for i, device in enumerate(devices):
        print(f"  [{i}] {device['name']} - Input Channels: {device['max_input_channels']}")

    for i, device in enumerate(devices):
        if device_name.lower() in device['name'].lower() and device['max_input_channels'] > 0:
            print(f"\n✓ Found device: {device['name']} (index: {i}, channels: {device['max_input_channels']})")
            return i, device['max_input_channels']

    print(f"\n⚠ Device '{device_name}' not found. Using default input device.")
    default_input = sd.default.device[0]
    default_channels = sd.query_devices(default_input)['max_input_channels']
    return default_input, default_channels


AUDIO_DEVICE, NUM_CHANNELS = find_device("zerobandwidth")

TARGET_WORDS = {
    "distance",
    "afraid",
    "silent",
    "overwhelm",
    "honestly",
    "realize",
    "sorry",
    "grateful",
    "message"
}

STATE = {
    "latest_keyword": "",
    "latest_text": "",
    "scrambled": "",
    "status": "idle",
    "keyword_expire": 0.0
}


def make_scramble():
    # Use a full A-Z scramble for a consistent visual
    letters = list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
    random.shuffle(letters)
    return ''.join(letters)


STATE["scrambled"] = make_scramble()


class VisualWindow:
    def __init__(self):
        self.root = tk.Tk()
        # no title text shown in the canvas, keep window title minimal
        self.root.title("")
        self.root.configure(bg="#071019")
        self.canvas = tk.Canvas(self.root, bg="#071019", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.width = 900
        self.height = 600
        self.root.geometry(f"{self.width}x{self.height}+100+100")
        self.root.lift()
        self.root.attributes('-topmost', True)
        self.root.after(2000, lambda: self.root.attributes('-topmost', False))
        self.root.bind("<Configure>", self.on_resize)
        self.letters = []
        self.last_scramble = ''
        self.last_time = time.time()
        self._build_letters()

    def on_resize(self, event):
        self.width = max(300, event.width)
        self.height = max(220, event.height)
        self.canvas.config(width=self.width, height=self.height)
        self._build_letters()

    def _build_letters(self):
        self.letters = []
        scramble = STATE["scrambled"].upper()
        # fill entire canvas edge to edge with no margins
        margin_x = 0
        margin_y = 0
        cluster_w = self.width - margin_x * 2
        cluster_h = self.height - margin_y * 2
        # duplicate alphabet to fill screen more densely
        full_scramble = scramble * 4
        for index, char in enumerate(full_scramble):
            x = margin_x + random.random() * cluster_w
            y = margin_y + random.random() * cluster_h
            size = random.choice((20, 24, 28, 32, 36))
            phase = random.random() * math.pi * 2
            self.letters.append({
                'char': char,
                'x': x,
                'y': y,
                'size': size,
                'phase': phase,
                'alpha': 0.5 + random.random() * 0.5
            })
        self.last_scramble = scramble

    def _draw_background(self):
        # full screen dark background, no border
        self.canvas.create_rectangle(0, 0, self.width, self.height, fill="#08101a", outline="")

    def draw_scrambled(self, dt):
        if STATE["scrambled"].upper() != self.last_scramble:
            self._build_letters()
        self._draw_background()
        t = time.time()
        for item in self.letters:
            jitter = math.sin(t * 1.1 + item['phase']) * 8
            y = item['y'] + jitter
            opacity = item['alpha'] * 0.9
            gray = int(230 - 80 * opacity)
            color = f"#{gray:02x}{gray:02x}{gray:02x}"
            self.canvas.create_text(item['x'], y, text=item['char'], fill=color,
                                    font=("Courier", item['size'], "bold"))
        pass

    def draw_keyword(self, dt):
        self._draw_background()
        t = time.time()
        for item in self.letters:
            y = item['y'] + math.sin(t * 0.4 + item['phase']) * 4
            self.canvas.create_text(item['x'], y, text=item['char'], fill='#5a6672',
                                    font=("Courier", int(item['size']*0.6), "bold"))
        kw = STATE.get('latest_keyword', '').upper()
        if kw:
            cx = self.width / 2
            cy = self.height / 2
            box_w = min(self.width - 200, 520)
            box_h = 120
            pulse = abs(math.sin(t * 2.5))
            
            # outer glow with pulse
            glow_color = f"#{int(100 + 55*pulse):02x}{int(120 + 55*pulse):02x}{int(140 + 50*pulse):02x}"
            self.canvas.create_rectangle(cx - box_w/2 - 12, cy - box_h/2 - 12, cx + box_w/2 + 12, cy + box_h/2 + 12,
                                         outline=glow_color, width=3)
            
            # main box with contrast border
            self.canvas.create_rectangle(cx - box_w/2, cy - box_h/2, cx + box_w/2, cy + box_h/2,
                                         outline='#e8eef4', width=2, fill='#0a111f')
            
            # keyword with shadow
            self.canvas.create_text(cx + 2, cy - 6, text=kw, fill='#2a3a4a', font=('Helvetica', 44, 'bold'))
            self.canvas.create_text(cx, cy - 8, text=kw, fill='#ffffff', font=('Helvetica', 44, 'bold'))
            
            if STATE.get('latest_text'):
                self.canvas.create_text(cx, cy + 40, text=f'"{STATE["latest_text"]}"', fill='#d4dce4', font=('Helvetica', 13, 'italic'))

    def draw_footer(self):
        pass

    def update_frame(self):
        now = time.time()
        dt = min(now - self.last_time, 0.05)
        self.last_time = now
        self.canvas.delete("all")
        active_keyword = STATE['latest_keyword'] and now < STATE.get('keyword_expire', 0)
        if active_keyword:
            self.draw_keyword(dt)
        else:
            self.draw_scrambled(dt)
        self.draw_footer()
        self.root.after(70, self.update_frame)

    def run(self):
        self.update_frame()
        self.root.mainloop()


def update_state(keyword, text):
    STATE["latest_keyword"] = keyword
    STATE["latest_text"] = text
    STATE["status"] = "keyword"
    STATE["keyword_expire"] = time.time() + 3.0
    STATE["scrambled"] = make_scramble()


model = Model("vosk-model-small-en-us-0.15")


def new_recognizer():
    rec = KaldiRecognizer(model, SAMPLE_RATE)
    rec.SetWords(True)
    return rec


rec = new_recognizer()


osc = udp_client.SimpleUDPClient("127.0.0.1", 8000)


q = queue.Queue()


def callback(indata, frames, time_info, status):
    if status:
        print(f"Audio status: {status}")
    import numpy as np
    audio_array = np.frombuffer(indata, dtype='int16')
    if NUM_CHANNELS > 1:
        audio_array = audio_array.reshape(-1, NUM_CHANNELS)
        audio_mono = audio_array.mean(axis=1).astype('int16')
    else:
        audio_mono = audio_array
    q.put(bytes(audio_mono))


print("🎤 Listening (INTERACTIVE MODE · FULL SENTENCE + KEYWORD)...")


# ================== AUDIO LOOP ==================
def audio_loop():
    global rec
    try:
        with sd.RawInputStream(
            device=AUDIO_DEVICE,
            channels=NUM_CHANNELS,
            samplerate=SAMPLE_RATE,
            blocksize=BLOCK_SIZE,
            dtype="int16",
            callback=callback
        ):

            print("🎤 Listening (INTERACTIVE MODE · FULL SENTENCE + KEYWORD)...")
            while True:
                audio = q.get()

                if rec.AcceptWaveform(audio):
                    result = json.loads(rec.Result())
                    text = result.get("text", "").lower().strip()
                    text = text.replace("overwhelmed", "overwhelm")
                    rec = new_recognizer()
                    if not text:
                        continue
                    print("📝 TEXT:", text)
                    import difflib
                    tokens = text.split()
                    sent = set()
                    for w in tokens:
                        if w not in TARGET_WORDS:
                            matches = difflib.get_close_matches(w, TARGET_WORDS, n=1, cutoff=0.7)
                            if matches:
                                w = matches[0]
                        if w in TARGET_WORDS and w not in sent:
                            print(f"🔥 KEYWORD: {w}")
                            osc.send_message("/speech/final", w)
                            update_state(w, text)
                            sent.add(w)

    except Exception as e:
        print("❌ Error:", e)


def start_visual():
    vis = VisualWindow()
    threading.Thread(target=audio_loop, daemon=True).start()
    vis.run()


# ================== START ==================
if __name__ == "__main__":
    start_visual()
