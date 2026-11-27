#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time
import subprocess
from aws_conn import publish_event   # import AWS publisher

# --- Pins (BOARD numbering) ---
BtnPin = 11
R = 12
G = 13
B = 15
ACTIVE_BUZZER_PIN = 16
PIR_PIN = 18

# --- ADC Channels ---
CH_PRESSURE = 0
CH_RAIN     = 1
CH_SOUND    = 2
CH_LIGHT    = 3

# --- Thresholds ---
PRESSURE_IDLE     = 15
PRESSURE_ACTIVE   = 20
RAIN_THRESHOLD    = 250
SOUND_THRESHOLD   = 50
LIGHT_DARK_THRESH = 35

# --- Timing ---
BLINK_INTERVAL       = 0.30
BEEP_PULSE_SEC       = 0.18
PRECHECK_WINDOW_SEC  = 2.0

COOLDOWN = 5.0
PHRASE = "Welcome to Smart Shoe Mat System. Kindly place your shoes properly on the mat."

mode = "idle"

# --- Globals ---
_last_blink = 0.0
_red_on = False
_rain_wet = False
_sound_prev_below = False
_light_prev_dark = False
_beep_until = 0.0

_precheck_end_time = 0.0
_pre_rain = False
_pre_sound = False
_pre_light = False

_pir_prev = 0
_last_spoken = 0.0


def say(text: str):
    try:
        subprocess.run([
            "espeak-ng",
            "-s", "140",
            "-v", "en+f3",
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
    GPIO.output(ACTIVE_BUZZER_PIN, GPIO.HIGH)

    GPIO.setup(PIR_PIN, GPIO.IN)
    ADC.setup(0x48)

    GPIO.add_event_detect(BtnPin, GPIO.FALLING, callback=button_pressed, bouncetime=300)


def set_led(color):
    GPIO.output(R, GPIO.LOW); GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
    if color == "red": GPIO.output(R, GPIO.HIGH)
    elif color == "green": GPIO.output(G, GPIO.HIGH)
    elif color == "blue": GPIO.output(B, GPIO.HIGH)


def set_active_buzzer(on: bool):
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

    _precheck_end_time = time.time() + PRECHECK_WINDOW_SEC
    mode = "precheck"

    print("Button pressed → PRE-CHECK stage")
    publish_event("button_pressed")   # send to AWS


def loop():
    global mode, _last_blink, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark, _beep_until
    global _precheck_end_time, _pre_rain, _pre_sound, _pre_light
    global _pir_prev, _last_spoken

    set_led("off")
    set_active_buzzer(False)

    while True:
        pressure_raw = ADC.read(CH_PRESSURE)

        # --- PRECHECK ---
        if mode == "precheck":
            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            rain_hit  = (rain_raw  < RAIN_THRESHOLD)
            sound_hit = (sound_raw < SOUND_THRESHOLD)
            light_hit = (light_raw < LIGHT_DARK_THRESH)
            any_hit   = (rain_hit or sound_hit or light_hit)

            pir_state = GPIO.input(PIR_PIN)
            now = time.time()

            # PIR / motion
            if pir_state == 1 and _pir_prev == 0:
                print("Motion detected")
                publish_event("motion", pressureRaw=pressure_raw, pir=1)   # push motion
            _pir_prev = pir_state

            # Individual sensor pushes
            if rain_hit and not _pre_rain:
                print(f"PRE-CHECK: RAIN DETECTED (raw={rain_raw})")
                publish_event("rain", pressureRaw=pressure_raw, rainRaw=rain_raw)
            if sound_hit and not _pre_sound:
                print(f"PRE-CHECK: SOUND DETECTED (raw={sound_raw})")
                publish_event("sound", pressureRaw=pressure_raw, soundRaw=sound_raw)
            if light_hit and not _pre_light:
                print(f"PRE-CHECK: LIGHT BLOCKED (raw={light_raw})")
                publish_event("light", pressureRaw=pressure_raw, lightRaw=light_raw)

            _pre_rain, _pre_sound, _pre_light = rain_hit, sound_hit, light_hit

            # After precheck window, report OK or FAIL
            if time.time() >= _precheck_end_time:
                if any_hit:
                    failed = []
                    if rain_hit: failed.append("rain")
                    if sound_hit: failed.append("sound")
                    if light_hit: failed.append("light")
                    publish_event("precheck_fail", pressureRaw=pressure_raw,
                                  rainRaw=rain_raw, soundRaw=sound_raw, lightRaw=light_raw)
                    print("Pre-check FAIL sensors:", failed)
                else:
                    publish_event("precheck_ok", pressureRaw=pressure_raw)
                    print("Pre-check OK → no issues")

                mode = "pressure_only"

            time.sleep(0.05)
            continue

        # --- PRESSURE ONLY ---
        if mode == "pressure_only":
            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected")
                publish_event("pressure", pressureRaw=pressure_raw)   # push pressure
                set_led("blue")
                mode = "rain_monitoring"
            time.sleep(0.05)
            continue

        # --- RAIN MONITORING ---
        if mode == "rain_monitoring":
            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            if rain_raw < RAIN_THRESHOLD and not _rain_wet:
                print(f"RAIN DETECTED (raw={rain_raw})")
                publish_event("rain", pressureRaw=pressure_raw, rainRaw=rain_raw)
                _rain_wet = True

            sound_below = (sound_raw < SOUND_THRESHOLD)
            if sound_below and not _sound_prev_below:
                print(f"SOUND DETECTED (raw={sound_raw})")
                publish_event("sound", pressureRaw=pressure_raw, soundRaw=sound_raw)
            _sound_prev_below = sound_below

            light_dark = (light_raw < LIGHT_DARK_THRESH)
            if light_dark and not _light_prev_dark:
                print(f"LIGHT BLOCKED (raw={light_raw})")
                publish_event("light", pressureRaw=pressure_raw, lightRaw=light_raw)
            _light_prev_dark = light_dark

            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released")
                publish_event("pressure_released", pressureRaw=pressure_raw)
                mode = "pressure_only"

            time.sleep(0.05)
            continue

        time.sleep(0.05)


def destroy():
    try:
        set_active_buzzer(False)
        ADC.write(0)
    finally:
        GPIO.cleanup()


if __name__ == "__main__":
    try:
        setup()
        loop()
    except KeyboardInterrupt:
        destroy()
