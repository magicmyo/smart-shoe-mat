#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time
import subprocess  # for espeak-ng

# --- Pins (BOARD numbering) ---
BtnPin = 11     # button
R = 12          # red LED
G = 13          # green LED
B = 15          # blue LED
ACTIVE_BUZZER_PIN = 16  # active buzzer (digital, ACTIVE-LOW)

PIR_PIN = 18 #PIR sensor

# --- ADC Channels ---
CH_PRESSURE = 0   # A0 → pressure
CH_RAIN     = 1   # A1 → rain
CH_SOUND    = 2   # A2 → sound
CH_LIGHT    = 3   # A3 → LDR

# --- Thresholds (tune to your sensors) ---
PRESSURE_IDLE     = 15
PRESSURE_ACTIVE   = 50
RAIN_THRESHOLD    = 250   # < → rain detected
SOUND_THRESHOLD   = 50    # < → sound detected
LIGHT_DARK_THRESH = 10    # < → blocked/dark

# --- Timing ---
BLINK_INTERVAL       = 0.30   # LED blink cadence (rain alarm)
BEEP_PULSE_SEC       = 0.18   # short beep for sound/LDR detections in Stage 2
PRECHECK_WINDOW_SEC  = 5.0    # how long to run pre-check before falling back to pressure_only

# voice cooldown and phrase
COOLDOWN = 5.0

SYS_START_PHRASE = "Welcome to Smart Shoe Mat System. System is prechecking the sensors."
MOTION_PHRASE = "Motion Detected. Kindly place your shoes properly on the mat."
PRECHECK_CLEAR_PHRASE = "Pre-Check OK."
RAIN_CLEAN_PHRASE = "Please Clean Rain Sensor."
RAIN_MONITORING = "Sensing Shoe."
RAIN_DETECT = "Please Clean your shoes."

# --- Modes ---
# 'idle' -> wait for button
# 'precheck' -> check rain/sound/light (+ PIR welcome), blink/beep if any detected; else green
# 'pressure_only' -> original Stage 1 (wait for pressure)
# 'rain_monitoring' -> original Stage 2 (monitor rain/sound/light while pressed)
mode = "idle"

# --- Globals ---
_last_blink = 0.0
_red_on = False
_rain_wet = False
_sound_prev_below = False
_light_prev_dark = False
_beep_until = 0.0

# Precheck helpers
_precheck_end_time = 0.0
_pre_rain = False
_pre_sound = False
_pre_light = False

# PIR + voice helpers
_pir_prev = 0
_last_spoken = 0.0

def say(text: str):
    """Speak a short prompt via espeak-ng."""
    try:
        subprocess.run([
            "espeak-ng",
            "-s", "140",   # speed (wpm)
            "-v", "en+f3", # voice
            text
        ], check=False)
    except Exception as e:
        print(f"TTS error: {e}")

def setup():
    GPIO.setmode(GPIO.BOARD)
    GPIO.setwarnings(False)

    GPIO.setup(BtnPin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    for pin in (R, G, B):
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)

    GPIO.setup(ACTIVE_BUZZER_PIN, GPIO.OUT)
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.HIGH)  # ACTIVE-LOW → HIGH = OFF

    # PIR input
    GPIO.setup(PIR_PIN, GPIO.IN)

    ADC.setup(0x48)

    GPIO.add_event_detect(BtnPin, GPIO.FALLING, callback=button_pressed, bouncetime=300)

def set_led(color):
    GPIO.output(R, GPIO.LOW); GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
    if color == "red":
        GPIO.output(R, GPIO.HIGH)
    elif color == "green":
        GPIO.output(G, GPIO.HIGH)
    elif color == "blue":
        GPIO.output(B, GPIO.HIGH)
    # any other value leaves LEDs off (used by set_led("off"))

def set_active_buzzer(on: bool):
    """Active-LOW device: LOW=ON, HIGH=OFF."""
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.LOW if on else GPIO.HIGH)

def button_pressed(channel):
    global mode, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark
    global _beep_until, _precheck_end_time, _pre_rain, _pre_sound, _pre_light
    _red_on = False
    _rain_wet = False
    _sound_prev_below = False
    _light_prev_dark = False
    _beep_until = 0.0
    _pre_rain = _pre_sound = _pre_light = False
    set_active_buzzer(False)

    # Enter precheck first
    print("Button pressed → Stage 1: System Start PRE-CHECK (sensors first)")
    say(SYS_START_PHRASE)
    time.sleep(2)
    _precheck_end_time = time.time() + PRECHECK_WINDOW_SEC
    mode = "precheck"

def loop():
    global mode, _last_blink, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark, _beep_until
    global _precheck_end_time, _pre_rain, _pre_sound, _pre_light
    global _pir_prev, _last_spoken

    set_led("off")
    set_active_buzzer(False)

    while True:
        pressure_raw = ADC.read(CH_PRESSURE)

        # --- STAGE 0 : PRE-CHECK ---
        if mode == "precheck":
            # If user steps on pressure, go straight to Stage 2
            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 2: rain monitoring (Blue)")
                set_led("blue")
                _rain_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                _beep_until = 0.0
                mode = "rain_monitoring"
                time.sleep(0.05)
                continue

            # Read sensors (without requiring pressure)
            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            rain_hit  = (rain_raw  < RAIN_THRESHOLD)
            sound_hit = (sound_raw < SOUND_THRESHOLD)
            light_hit = (light_raw < LIGHT_DARK_THRESH)
            any_hit   = (rain_hit or sound_hit or light_hit)

            # Blink RED + buzzer in sync if any sensor detected
            if any_hit:
                if now - _last_blink >= BLINK_INTERVAL:
                    _red_on = not _red_on
                    _last_blink = now
                    GPIO.output(G, GPIO.LOW)
                    GPIO.output(B, GPIO.LOW)
                    GPIO.output(R, GPIO.HIGH if _red_on else GPIO.LOW)
                    set_active_buzzer(_red_on)

                # one-time messages on first detection
                if rain_hit and not _pre_rain:
                    print(f"PRE-CHECK: RAIN DETECTED (raw={rain_raw}). Please Clean it!")
                    say(RAIN_CLEAN_PHRASE)
                    _pir_prev=1
                else:
                    _pir_prev = 0

            else:
                # No detection → steady GREEN, buzzer off
                if _red_on:
                    GPIO.output(R, GPIO.LOW); _red_on = False
                set_active_buzzer(False)
                set_led("green")


                # After the precheck window, fall back to original Stage 1
                if time.time() >= _precheck_end_time:
                    print("Pre-check clear → Stage 3: pressure (Green)")
                    say(PRECHECK_CLEAR_PHRASE)
                    mode = "pressure"

            time.sleep(0.05)
            continue

        # --- ORIGINAL STAGE 1: PRESSURE ONLY ---
        if mode == "pressure":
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
                say(RAIN_MONITORING)

            else:
                # --- PIR + Sound → Friendly voice prompt with cooldown ---
                pir_state = GPIO.input(PIR_PIN)
                now = time.time()

                should_speak = False
                if pir_state == 1 and _pir_prev == 0:
                    should_speak = True  # PIR rising edge
                    print("motion capture... sound 1")

                if should_speak and (now - _last_spoken) > COOLDOWN:
                    print("PRE-CHECK: Motion/Sound detected → speaking welcome prompt...")
                    say(MOTION_PHRASE)
                    _last_spoken = now

                mode = "pressure"

            time.sleep(0.05)
            continue

        # --- ORIGINAL STAGE 2: RAIN MONITORING (while pressed) ---
        if mode == "rain_monitoring":
            # Release → back to Stage 1
            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released → back to Stage 1: pressure_only (Green)")
                _red_on = False; _rain_wet = False
                _sound_prev_below = False; _light_prev_dark = False
                _beep_until = 0.0
                set_active_buzzer(False)
                set_led("green")
                mode = "pressure"
                time.sleep(0.05)
                continue

            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            # Keep existing RGB blink behavior for rain
            if rain_raw < RAIN_THRESHOLD:
                if not _rain_wet:
                    print(f"RAIN DETECTED (raw={rain_raw})")
                    say(RAIN_DETECT)
                    _rain_wet = True
                now = time.time()
                if now - _last_blink >= BLINK_INTERVAL:
                    _red_on = not _red_on
                    _last_blink = now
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

            # Sound → short beep pulse (edge)
            sound_below = (sound_raw < SOUND_THRESHOLD)
            if sound_below and not _sound_prev_below:
                print(f"SOUND DETECTED (raw={sound_raw})")
                _beep_until = time.time() + BEEP_PULSE_SEC
            _sound_prev_below = sound_below

            # LDR → short beep pulse (edge)
            light_dark = (light_raw < LIGHT_DARK_THRESH)
            if light_dark and not _light_prev_dark:
                print(f"LIGHT BLOCKED / DARK (raw={light_raw})")
                _beep_until = time.time() + BEEP_PULSE_SEC
            elif (not light_dark) and _light_prev_dark:
                print(f"Light restored (raw={light_raw})")
            _light_prev_dark = light_dark

            # BUZZER: ON during rain (when RED is ON) OR during short pulses
            now = time.time()
            buzzer_on = False
            if (rain_raw < RAIN_THRESHOLD) and _red_on:
                buzzer_on = True
            if now < _beep_until:
                buzzer_on = True
            set_active_buzzer(buzzer_on)

            time.sleep(0.05)
            continue

        # --- idle ---
        time.sleep(0.05)

def destroy():
    try:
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

