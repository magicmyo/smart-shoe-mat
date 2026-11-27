#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time
import subprocess  # for espeak-ng
from aws_conn import publish_event   # import AWS publisher

# --- Pins (BOARD numbering) ---
BtnPin = 11  # button
R = 12  # red LED
G = 13  # green LED
B = 15  # blue LED
ACTIVE_BUZZER_PIN = 16  # active buzzer (digital, ACTIVE-LOW)

PIR_PIN = 18  # PIR sensor

# --- ADC Channels ---
CH_PRESSURE = 0  # A0 → pressure
CH_RAIN = 1  # A1 → rain
CH_MOISTURE = 2  # A2 → capacitive moisture

# --- Thresholds (tune to your sensors) ---
PRESSURE_IDLE = 15
PRESSURE_ACTIVE = 30
RAIN_THRESHOLD = 250  # rain detected when raw < threshold
MOISTURE_THRESHOLD = 144  # moisture detected when raw < threshold

# --- Timing ---
BLINK_INTERVAL = 0.30  # LED blink cadence (alarm)
PRECHECK_WINDOW_SEC = 1.0  # how long to run pre-check before falling back to pressure_only

# voice cooldown and phrase
COOLDOWN = 5.0

SYS_START_PHRASE = "Welcome to Smart Shoe Mat System. System is prechecking the sensors."
MOTION_PHRASE = "Motion Detected. Kindly place your shoes properly on the mat."
PRECHECK_CLEAR_PHRASE = "Pre-Check OK."
RAIN_CLEAN_PHRASE = "Please Clean Rain Sensor."
RAIN_MONITORING = "Sensing Shoe."
RAIN_DETECT = "Please Clean your shoes."
WELCOME_HOME = "Your Shoe is Clean. Welcome from HOME."
MOISTURE_DETECT = "Moisture, pls clean your shoes"
BOTH_WET_PHRASE = "Wet and moisture . pl clean your shoes "  # combined message (as requested)

# --- Modes ---
# 'idle' -> wait for button
# 'precheck' -> check rain/moisture (+ PIR welcome), blink/beep if any detected; else green
# 'pressure' -> wait for pressure
# 'rain_monitoring' -> monitor rain/moisture while pressed
mode = "idle"

# --- Globals ---
_last_blink = 0.0
_red_on = False
_rain_wet = False
_moist_wet = False
_welcomed_home = False

# Precheck helpers
_precheck_end_time = 0.0
_pre_rain = False
_pre_moist = False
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
            "-s", "140",  # speed (wpm)
            "-v", "en+f3",  # voice
            text
        ], check=False)
        print(text)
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
    GPIO.output(R, GPIO.LOW);
    GPIO.output(G, GPIO.LOW);
    GPIO.output(B, GPIO.LOW)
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
    global mode, _red_on, _rain_wet, _moist_wet, _sound_prev_below, _light_prev_dark
    global _beep_until, _precheck_end_time, _pre_rain, _pre_moist, _pre_sound, _pre_light
    global _welcomed_home
    _red_on = False
    _rain_wet = False
    _moist_wet = False
    _welcomed_home = False
    _sound_prev_below = False
    _light_prev_dark = False
    _beep_until = 0.0
    _pre_rain = _pre_moist = _pre_sound = _pre_light = False
    set_active_buzzer(False)

    # Enter precheck first
    print("Button pressed → Stage 1: System Start PRE-CHECK (sensors first)")
    publish_event(eventType="button_pressed")  # send to AWS
    say(SYS_START_PHRASE)
    time.sleep(2)
    _precheck_end_time = time.time() + PRECHECK_WINDOW_SEC
    mode = "precheck"


def loop():
    global mode, _last_blink, _red_on, _rain_wet, _moist_wet, _sound_prev_below, _light_prev_dark, _beep_until
    global _precheck_end_time, _pre_rain, _pre_moist, _pre_sound, _pre_light
    global _pir_prev, _last_spoken, _welcomed_home

    set_led("off")
    set_active_buzzer(False)

    while True:
        pressure_raw = ADC.read(CH_PRESSURE)

        # --- STAGE 0 : PRE-CHECK ---
        if mode == "precheck":
            # If user steps on pressure, go straight to Stage 2
            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 2: rain/moisture monitoring (Blue)")
                set_led("blue")
                _rain_wet = False
                _moist_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                _welcomed_home = False
                _beep_until = 0.0
                mode = "rain_monitoring"
                time.sleep(0.05)
                continue

            # Read sensors (without requiring pressure)
            rain_raw = ADC.read(CH_RAIN)
            moisture_raw = ADC.read(CH_MOISTURE)

            rain_hit = (rain_raw < RAIN_THRESHOLD)
            moist_hit = (moisture_raw < MOISTURE_THRESHOLD)
            any_hit = (rain_hit or moist_hit)
            now = time.time()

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
                if (rain_hit and moist_hit) and (not _pre_rain or not _pre_moist):
                    print(
                        f"PRE-CHECK: RAIN & MOISTURE DETECTED (rain={rain_raw}, moisture={moisture_raw}). Please Clean!")
                    publish_event(eventType="precheck_fail", sensorType="rain",sensorValue=rain_raw)
                    publish_event(eventType="precheck_fail", sensorType="moisture", sensorValue=moisture_raw)
                    say(BOTH_WET_PHRASE)
                    _pre_rain = True
                    _pre_moist = True
                    _pir_prev = 1

                elif rain_hit and not _pre_rain:
                    print(f"PRE-CHECK: RAIN DETECTED (raw={rain_raw}). Please Clean it!")
                    publish_event(eventType="precheck_fail", sensorType="rain",sensorValue=rain_raw)
                    say(RAIN_CLEAN_PHRASE)
                    _pre_rain = True
                    _pir_prev = 1

                elif moist_hit and not _pre_moist:
                    print(f"PRE-CHECK: MOISTURE DETECTED (raw={moisture_raw}). Please Clean it!")
                    publish_event(eventType="precheck_fail", sensorType="moisture", sensorValue=moisture_raw)
                    say(MOISTURE_DETECT)
                    _pre_moist = True
                    _pir_prev = 1

            else:
                # No detection → steady GREEN, buzzer off
                if _red_on:
                    GPIO.output(R, GPIO.LOW);
                    _red_on = False
                set_active_buzzer(False)
                set_led("green")

                # After the precheck window, fall back to original Stage 1
                if time.time() >= _precheck_end_time:
                    print("Pre-check clear → Stage 3: pressure (Green)")
                    publish_event(eventType="precheck_ok")
                    say(PRECHECK_CLEAR_PHRASE)
                    _pir_prev = 0
                    mode = "pressure"

            time.sleep(0.05)
            continue

        # --- STAGE 1: PRESSURE ONLY ---
        if mode == "pressure":
            if _red_on:
                GPIO.output(R, GPIO.LOW);
                _red_on = False
            set_active_buzzer(False)
            GPIO.output(B, GPIO.LOW);
            GPIO.output(G, GPIO.HIGH)

            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 4a: rain/moisture monitoring (Blue)")
                publish_event(eventType="sensor", sensorType="pressure", sensorValue=pressure_raw)
                set_led("blue")
                _rain_wet = False
                _moist_wet = False
                _sound_prev_below = False
                _light_prev_dark = False
                _welcomed_home = False
                _beep_until = 0.0
                mode = "rain_monitoring"
                publish_event(eventType="sensing_shoe")
                say(RAIN_MONITORING)

            else:
                # PIR → Friendly voice prompt with cooldown
                pir_state = GPIO.input(PIR_PIN)
                now = time.time()

                should_speak = False
                if pir_state == 1 and _pir_prev == 0:
                    should_speak = True  # PIR rising edge
                    print("motion capture... sound 1")

                if should_speak and (now - _last_spoken) > COOLDOWN:
                    print("PRE-CHECK: Motion detected → speaking welcome prompt...")
                    publish_event(eventType="sensor", sensorType="motion")
                    say(MOTION_PHRASE)
                    _last_spoken = now

                mode = "pressure"

            time.sleep(0.05)
            continue

        # --- STAGE 2: RAIN/MOISTURE MONITORING (while pressed) ---
        if mode == "rain_monitoring":
            # Release → back to Stage 1
            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released → back to Stage 4b: pressure_only (Green)")
                publish_event(eventType="pressure_released")
                _red_on = False;
                _rain_wet = False;
                _moist_wet = False
                _sound_prev_below = False;
                _light_prev_dark = False
                _welcomed_home = False
                _beep_until = 0.0
                set_active_buzzer(False)
                set_led("green")
                mode = "pressure"
                time.sleep(0.05)
                continue

            rain_raw = ADC.read(CH_RAIN)
            moisture_raw = ADC.read(CH_MOISTURE)
            #print(moisture_raw)
            rain_hit = (rain_raw < RAIN_THRESHOLD)
            moist_hit = (moisture_raw < MOISTURE_THRESHOLD)
            any_hit = (rain_hit or moist_hit)

            # Messages on first detection (combined first)
            if (rain_hit and moist_hit) and (not _rain_wet or not _moist_wet):
                print(f"WET & MOISTURE DETECTED → Stage 5: (rain_raw={rain_raw}, moisture_raw={moisture_raw})")
                publish_event(eventType="sensor", sensorType="rain", sensorValue=rain_raw)
                publish_event(eventType="sensor", sensorType="moisture", sensorValue=moisture_raw)
                say(BOTH_WET_PHRASE)
                _rain_wet = True
                _moist_wet = True
                _welcomed_home = False

            elif rain_hit and not _rain_wet:
                print(f"RAIN DETECTED → Stage 5: (raw={rain_raw})")
                publish_event(eventType="sensor", sensorType="rain", sensorValue=rain_raw)
                say(RAIN_DETECT)
                _rain_wet = True
                _welcomed_home = False

            elif moist_hit and not _moist_wet:
                print(f"MOISTURE DETECTED → Stage 5: (raw={moisture_raw})")
                publish_event(eventType="sensor", sensorType="moisture", sensorValue=moisture_raw)
                say(MOISTURE_DETECT)
                _moist_wet = True
                _welcomed_home = False

            # RGB blink behavior while any wet
            now = time.time()
            if any_hit:
                if now - _last_blink >= BLINK_INTERVAL:
                    _red_on = not _red_on
                    _last_blink = now
                    GPIO.output(G, GPIO.LOW)
                    GPIO.output(B, GPIO.LOW)
                    GPIO.output(R, GPIO.HIGH if _red_on else GPIO.LOW)
            else:
                # both sensors dry
                if _rain_wet or _moist_wet:
                    print(f"WET CLEARED (rain_raw={rain_raw}, moisture_raw={moisture_raw})")
                _rain_wet = False
                _moist_wet = False

                # Say welcome once when dry
                if not _welcomed_home:
                    publish_event(eventType="welcome")
                    say(WELCOME_HOME)
                    _welcomed_home = True

                if _red_on:
                    GPIO.output(R, GPIO.LOW);
                    _red_on = False
                set_led("blue")

            # BUZZER: ON during any wet (when RED is ON) OR during short pulses
            buzzer_on = False
            if any_hit and _red_on:
                buzzer_on = True
            if now < globals().get("_beep_until", 0.0):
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


