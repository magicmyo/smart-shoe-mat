#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time

# --- Pins (BOARD numbering) ---
BtnPin = 11     # button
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

    # Button (pull-up)
    GPIO.setup(BtnPin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    # RGB LED
    for pin in (R, G, B):
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)

    # Active buzzer (active-LOW: LOW=ON, HIGH=OFF)
    GPIO.setup(ACTIVE_BUZZER_PIN, GPIO.OUT)
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.HIGH)  # ensure OFF at start

    # ADC
    ADC.setup(0x48)

    # Button interrupt
    GPIO.add_event_detect(BtnPin, GPIO.FALLING, callback=button_pressed, bouncetime=300)

def set_led(color):
    GPIO.output(R, GPIO.LOW); GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
    if color == "red":   GPIO.output(R, GPIO.HIGH)
    elif color == "green": GPIO.output(G, GPIO.HIGH)
    elif color == "blue":  GPIO.output(B, GPIO.HIGH)

def set_active_buzzer(on: bool):
    """Active-LOW device: LOW=ON, HIGH=OFF."""
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.LOW if on else GPIO.HIGH)

def button_pressed(channel):
    global mode, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark, _beep_until
    _red_on = False
    _rain_wet = False
    _sound_prev_below = False
    _light_prev_dark = False
    _beep_until = 0.0
    set_active_buzzer(False)
    set_led("green")
    mode = "pressure_only"
    print("Button pressed → Stage 1: pressure_only (Green)")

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
                    # LED blink only; DON'T drive buzzer here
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
