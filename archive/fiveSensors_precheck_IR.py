#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time, threading, subprocess, sys, os, signal

# --- Pins (BOARD numbering) ---
R = 12          # red LED
G = 13          # green LED
B = 15          # blue LED
ACTIVE_BUZZER_PIN = 16  # active buzzer (digital, ACTIVE-LOW)

# --- ADC Channels ---
CH_PRESSURE = 0   # A0 → pressure
CH_RAIN     = 1   # A1 → rain
CH_SOUND    = 2   # A2 → sound
CH_LIGHT    = 3   # A3 → LDR

# --- Thresholds (tune to your sensors) ---
PRESSURE_IDLE     = 15
PRESSURE_ACTIVE   = 20
RAIN_THRESHOLD    = 250   # < → rain detected
SOUND_THRESHOLD   = 100   # < → sound detected
LIGHT_DARK_THRESH = 60    # < → blocked/dark

# --- Alarm/blink settings ---
BLINK_INTERVAL   = 0.30   # LED blink cadence (rain alarm)
BEEP_PULSE_SEC   = 0.18   # short beep for sound/LDR detections

# --- IR settings ---
IR_KEY_NAME = "KEY_POWER"   # trigger key from remote
_ir_thread = None
_ir_proc = None
_last_ir_ts = 0.0
IR_DEBOUNCE_SEC = 0.5

# --- Globals ---
mode = "idle"            # 'idle', 'pressure_only', 'rain_monitoring'
_last_blink = 0.0
_red_on = False
_rain_wet = False
_sound_prev_below = False
_light_prev_dark = False
_beep_until = 0.0        # non-blocking beep window end time (for sound/LDR)

def setup():
    GPIO.setmode(GPIO.BOARD)
    GPIO.setwarnings(False)

    # RGB LED
    for pin in (R, G, B):
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)

    # Active buzzer (active-LOW: LOW=ON, HIGH=OFF)
    GPIO.setup(ACTIVE_BUZZER_PIN, GPIO.OUT)
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.HIGH)  # ensure OFF at start

    # ADC
    ADC.setup(0x48)

    # Start IR listener (replaces button)
    start_ir_listener()

def set_led(color):
    GPIO.output(R, GPIO.LOW); GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
    if color == "red":   GPIO.output(R, GPIO.HIGH)
    elif color == "green": GPIO.output(G, GPIO.HIGH)
    elif color == "blue":  GPIO.output(B, GPIO.HIGH)

def set_active_buzzer(on: bool):
    """Active-LOW device: LOW=ON, HIGH=OFF."""
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.LOW if on else GPIO.HIGH)

def button_pressed(_channel=None):
    """Triggered by IR KEY_POWER (replaces physical button)."""
    global mode, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark, _beep_until
    _red_on = False
    _rain_wet = False
    _sound_prev_below = False
    _light_prev_dark = False
    _beep_until = 0.0
    set_active_buzzer(False)
    set_led("green")
    mode = "pressure_only"
    print("IR: KEY_POWER → Stage 1: pressure_only (Green)")

def start_ir_listener():
    """Spawn a background thread that watches `irw` for KEY_POWER."""
    global _ir_thread
    _ir_thread = threading.Thread(target=_ir_loop, daemon=True)
    _ir_thread.start()

def _ir_loop():
    """Read `irw` lines and call button_pressed() when KEY_POWER appears."""
    global _ir_proc, _last_ir_ts
    try:
        # Launch irw (LIRC). Ensure `sudo apt-get install lirc` and LIRC is configured.
        _ir_proc = subprocess.Popen(
            ["irw"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1
        )
        print("IR: listening (irw)… press POWER on your remote.")
        for line in _ir_proc.stdout:
            # Example line: "000000037ff07be 00 KEY_POWER devinput"
            if IR_KEY_NAME in line:
                now = time.time()
                if now - _last_ir_ts >= IR_DEBOUNCE_SEC:
                    _last_ir_ts = now
                    button_pressed(None)
    except FileNotFoundError:
        print("ERROR: `irw` not found. Install/enable LIRC (sudo apt install lirc) and try again.")
    except Exception as e:
        print(f"IR listener error: {e}")

def loop():
    global mode, _last_blink, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark, _beep_until

    set_led("off")
    set_active_buzzer(False)

    while True:
        pressure_raw = ADC.read(CH_PRESSURE)

        if mode == "pressure_only":
            # LEDs: solid green, buzzer off
            if _red_on:
                GPIO.output(R, GPIO.LOW); _red_on = False
            set_active_buzzer(False)
            GPIO.output(B, GPIO.LOW); GPIO.output(G, GPIO.HIGH)

            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 2: rain+sound+light monitoring (Blue)")
                set_led("blue")
                _rain_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                _beep_until = 0.0
                mode = "rain_monitoring"
            time.sleep(0.05)

        elif mode == "rain_monitoring":
            # Release → back to Stage 1
            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released → back to Stage 1: pressure_only (Green)")
                _red_on = False; _rain_wet = False
                _sound_prev_below = False; _light_prev_dark = False
                _beep_until = 0.0
                set_active_buzzer(False)
                set_led("green")
                mode = "pressure_only"
                time.sleep(0.05)
                continue

            # Read sensors
            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            # ----- RAIN handling (keep existing LED behavior) -----
            if rain_raw < RAIN_THRESHOLD:
                if not _rain_wet:
                    print(f"RAIN DETECTED (raw={rain_raw})")
                    _rain_wet = True

                now = time.time()
                if now - _last_blink >= BLINK_INTERVAL:
                    _red_on = not _red_on
                    _last_blink = now
                    # LED blink only; buzzer toggled below
                    GPIO.output(G, GPIO.LOW)
                    GPIO.output(B, GPIO.LOW)
                    GPIO.output(R, GPIO.HIGH if _red_on else GPIO.LOW)
            else:
                if _rain_wet:
                    print(f"Rain cleared (raw={rain_raw})")
                    _rain_wet = False
                if _red_on:
                    GPIO.output(R, GPIO.LOW); _red_on = False
                set_led("blue")

            # ----- SOUND handling (edge: short beep + print) -----
            sound_below = (sound_raw < SOUND_THRESHOLD)
            if sound_below and not _sound_prev_below:
                print(f"SOUND DETECTED (raw={sound_raw})")
                _beep_until = time.time() + BEEP_PULSE_SEC
            _sound_prev_below = sound_below

            # ----- LDR handling (edge: short beep + print) -----
            light_dark = (light_raw < LIGHT_DARK_THRESH)
            if light_dark and not _light_prev_dark:
                print(f"LIGHT BLOCKED / DARK (raw={light_raw})")
                _beep_until = time.time() + BEEP_PULSE_SEC
            elif (not light_dark) and _light_prev_dark:
                print(f"Light restored (raw={light_raw})")
            _light_prev_dark = light_dark

            # ----- BUZZER logic (only ON when any detection is active) -----
            now = time.time()
            buzzer_on = False

            # Rain → beep in sync with RED blink
            if (rain_raw < RAIN_THRESHOLD) and _red_on:
                buzzer_on = True

            # Sound/LDR → short pulse window (doesn't change LEDs)
            if now < _beep_until:
                buzzer_on = True

            set_active_buzzer(buzzer_on)
            time.sleep(0.05)

        else:
            time.sleep(0.05)

def destroy():
    try:
        # stop IR process
        global _ir_proc
        if _ir_proc and _ir_proc.poll() is None:
            try:
                _ir_proc.terminate()
                _ir_proc.wait(timeout=1.0)
            except Exception:
                try:
                    os.kill(_ir_proc.pid, signal.SIGKILL)
                except Exception:
                    pass
        set_active_buzzer(False)  # ensure OFF
        ADC.write(0)
    finally:
        GPIO.cleanup()

if __name__ == "__main__":
    try:
        setup()
        loop()
    except KeyboardInterrupt:
        destroy()
