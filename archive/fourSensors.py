#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time

# --- Pins (BOARD numbering) ---
BtnPin = 11    # button
R = 12         # red LED pin
G = 13         # green LED pin
B = 15         # blue LED pin

# --- ADC Channels ---
CH_PRESSURE = 0   # A0 → small pressure sensor
CH_RAIN     = 1   # A1 → rain sensor
CH_SOUND    = 2   # A2 → sound sensor
CH_LIGHT    = 3   # A3 → photoresistor (LDR)  <-- NEW

# --- Thresholds (tune for your sensors) ---
PRESSURE_IDLE     = 15   # <= this → "released"
PRESSURE_ACTIVE   = 20   # >  this → "pressed"
RAIN_THRESHOLD    = 250  # < this → rain detected
SOUND_THRESHOLD   = 100  # < this → sound detected (matches 19_sound_sensor.py idea)
LIGHT_DARK_THRESH = 60  # < this → "blocked/dark" (foot over LDR)

# --- Blink settings for alarm ---
BLINK_INTERVAL = 0.3   # seconds between red toggles

# --- Globals ---
mode = "idle"            # 'idle', 'pressure_only', 'rain_monitoring'
_last_blink = 0.0
_red_on = False
_rain_wet = False        # track wet/dry transitions for one-time messages
_sound_prev_below = False
_light_prev_dark = False

def setup():
    GPIO.setmode(GPIO.BOARD)
    GPIO.setwarnings(False)

    # Button with pull-up (pressed = LOW)
    GPIO.setup(BtnPin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    # RGB LED
    for pin in (R, G, B):
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)

    # Init ADC (PCF8591 @ 0x48)
    ADC.setup(0x48)

    # Button detection
    GPIO.add_event_detect(BtnPin, GPIO.FALLING, callback=button_pressed, bouncetime=300)

def set_led(color):
    """color in {'off','red','green','blue'}"""
    GPIO.output(R, GPIO.LOW)
    GPIO.output(G, GPIO.LOW)
    GPIO.output(B, GPIO.LOW)
    if color == "red":
        GPIO.output(R, GPIO.HIGH)
    elif color == "green":
        GPIO.output(G, GPIO.HIGH)
    elif color == "blue":
        GPIO.output(B, GPIO.HIGH)

def button_pressed(channel):
    global mode, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark
    _red_on = False
    _rain_wet = False
    _sound_prev_below = False
    _light_prev_dark = False
    set_led("green")
    mode = "pressure_only"
    print("Button pressed → Stage 1: pressure_only (Green)")

def loop():
    global mode, _last_blink, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark

    # Start idle until button press
    set_led("off")

    while True:
        # ALWAYS read pressure so we can jump back to Stage 1 when released
        pressure_raw = ADC.read(CH_PRESSURE)

        if mode == "pressure_only":
            # Show Green while waiting for a valid press; ensure any alarm is off
            if _red_on:
                GPIO.output(R, GPIO.LOW)
                _red_on = False
            GPIO.output(B, GPIO.LOW)
            GPIO.output(G, GPIO.HIGH)

            # Transition to Stage 2 when pressed hard enough
            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 2: rain+sound+light monitoring (Blue)")
                set_led("blue")
                _rain_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                mode = "rain_monitoring"

            time.sleep(0.05)

        elif mode == "rain_monitoring":
            # If pressure released, go back to Stage 1 immediately
            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released → back to Stage 1: pressure_only (Green)")
                _red_on = False
                _rain_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                set_led("green")
                mode = "pressure_only"
                time.sleep(0.05)
                continue

            # Still pressed → check rain, sound, and light
            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            # ----- Rain handling (as before) -----
            if rain_raw < RAIN_THRESHOLD:
                if not _rain_wet:
                    print(f"RAIN DETECTED (raw={rain_raw})")
                    _rain_wet = True
                # Blink RED alarm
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
                    GPIO.output(R, GPIO.LOW)
                    _red_on = False
                set_led("blue")

            # ----- Sound handling (print when crossing below threshold) -----
            sound_below = (sound_raw < SOUND_THRESHOLD)
            if sound_below and not _sound_prev_below:
                print(f"SOUND DETECTED (raw={sound_raw})")
            _sound_prev_below = sound_below

            # ----- Light (photoresistor) handling -----
            # Treat "dark/blocked" (e.g., foot over sensor) as light_raw < threshold
            light_dark = (light_raw < LIGHT_DARK_THRESH)
            if light_dark and not _light_prev_dark:
                print(f"LIGHT BLOCKED / DARK (raw={light_raw})")
            elif (not light_dark) and _light_prev_dark:
                print(f"Light restored (raw={light_raw})")
            _light_prev_dark = light_dark

            time.sleep(0.05)

        else:
            # idle: wait for button press
            time.sleep(0.05)

def destroy():
    try:
        ADC.write(0)  # optional: put DAC output low if used
    finally:
        GPIO.cleanup()

if __name__ == "__main__":
    try:
        setup()
        loop()
    except KeyboardInterrupt:
        destroy()
