#!/usr/bin/env python3
import RPi.GPIO as GPIO
import PCF8591 as ADC
import time

# --- Pins (BOARD numbering) ---
BtnPin = 11    # button
R = 12         # red LED
G = 13         # green LED
B = 15         # blue LED
BUZZER_PIN = 16  # passive buzzer (PWM)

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

# --- Alarm blink & song settings ---
BLINK_INTERVAL = 0.30   # seconds; also the song "beat"
BUZZER_DUTY    = 50     # %

# --- Simple note table (Hz) & melody (Twinkle intro, 1 note per blink) ---
NOTES = {
    "REST": 0,
    "C4": 262, "D4": 294, "E4": 330, "F4": 349,
    "G4": 392, "A4": 440, "B4": 494,
    "C5": 523, "D5": 587, "E5": 659, "F5": 698, "G5": 784,
}
MELODY = [
    "C4","C4","G4","G4","A4","A4","G4",
    "F4","F4","E4","E4","D4","D4","C4"
]

# --- Globals ---
mode = "idle"            # 'idle', 'pressure_only', 'rain_monitoring'
_last_blink = 0.0
_red_on = False
_rain_wet = False
_sound_prev_below = False
_light_prev_dark = False

Buzz = None
_melody_idx = 0

def setup():
    global Buzz
    GPIO.setmode(GPIO.BOARD)
    GPIO.setwarnings(False)

    GPIO.setup(BtnPin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    for pin in (R, G, B):
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)

    GPIO.setup(BUZZER_PIN, GPIO.OUT)
    Buzz = GPIO.PWM(BUZZER_PIN, 440)  # initial freq (overridden by notes)
    Buzz.start(0)  # silent

    ADC.setup(0x48)
    GPIO.add_event_detect(BtnPin, GPIO.FALLING, callback=button_pressed, bouncetime=300)

def set_led(color):
    GPIO.output(R, GPIO.LOW); GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
    if color == "red":   GPIO.output(R, GPIO.HIGH)
    elif color == "green": GPIO.output(G, GPIO.HIGH)
    elif color == "blue":  GPIO.output(B, GPIO.HIGH)

def set_buzzer(on: bool):
    """Plain on/off tone (not used during song)."""
    if Buzz is None: return
    if on:
        Buzz.ChangeDutyCycle(BUZZER_DUTY)
    else:
        Buzz.ChangeDutyCycle(0)

def set_buzzer_tone(freq_hz: int):
    """Play a specific frequency; 0 = silent."""
    if Buzz is None: return
    if freq_hz <= 0:
        Buzz.ChangeDutyCycle(0)
    else:
        Buzz.ChangeFrequency(freq_hz)
        Buzz.ChangeDutyCycle(BUZZER_DUTY)

def play_melody_step():
    """Advance one note of the melody (called when RED turns ON)."""
    global _melody_idx
    note = MELODY[_melody_idx % len(MELODY)]
    freq = NOTES.get(note, 0)
    set_buzzer_tone(freq)
    _melody_idx += 1

def reset_melody():
    global _melody_idx
    _melody_idx = 0
    set_buzzer(False)

def button_pressed(channel):
    global mode, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark
    _red_on = False
    _rain_wet = False
    _sound_prev_below = False
    _light_prev_dark = False
    reset_melody()
    set_led("green")
    mode = "pressure_only"
    print("Button pressed → Stage 1: pressure_only (Green)")

def loop():
    global mode, _last_blink, _red_on, _rain_wet, _sound_prev_below, _light_prev_dark

    set_led("off"); reset_melody()

    while True:
        pressure_raw = ADC.read(CH_PRESSURE)

        if mode == "pressure_only":
            if _red_on:
                GPIO.output(R, GPIO.LOW); _red_on = False
            reset_melody()
            GPIO.output(B, GPIO.LOW); GPIO.output(G, GPIO.HIGH)

            if pressure_raw > PRESSURE_ACTIVE:
                print("Pressure detected → Stage 2: rain+sound+light monitoring (Blue)")
                set_led("blue")
                reset_melody()
                _rain_wet = False; _sound_prev_below = False; _light_prev_dark = False
                mode = "rain_monitoring"
            time.sleep(0.05)

        elif mode == "rain_monitoring":
            if pressure_raw <= PRESSURE_IDLE:
                print("Pressure released → back to Stage 1: pressure_only (Green)")
                _red_on = False; _rain_wet = False
                _sound_prev_below = False; _light_prev_dark = False
                set_led("green"); reset_melody()
                mode = "pressure_only"
                time.sleep(0.05)
                continue

            rain_raw  = ADC.read(CH_RAIN)
            sound_raw = ADC.read(CH_SOUND)
            light_raw = ADC.read(CH_LIGHT)

            # --- Rain → RED blink + SONG (note per blink) ---
            if rain_raw < RAIN_THRESHOLD:
                if not _rain_wet:
                    print(f"RAIN DETECTED (raw={rain_raw})")
                    _rain_wet = True

                now = time.time()
                if now - _last_blink >= BLINK_INTERVAL:
                    _red_on = not _red_on
                    _last_blink = now
                    GPIO.output(G, GPIO.LOW); GPIO.output(B, GPIO.LOW)
                    GPIO.output(R, GPIO.HIGH if _red_on else GPIO.LOW)

                    if _red_on:
                        # play next note of the melody
                        play_melody_step()
                    else:
                        # silence between notes
                        set_buzzer(False)
            else:
                if _rain_wet:
                    print(f"Rain cleared (raw={rain_raw})")
                    _rain_wet = False
                if _red_on:
                    GPIO.output(R, GPIO.LOW); _red_on = False
                set_led("blue")
                reset_melody()

            # --- Sound detection print (edge) ---
            sound_below = (sound_raw < SOUND_THRESHOLD)
            if sound_below and not _sound_prev_below:
                print(f"SOUND DETECTED (raw={sound_raw})")
            _sound_prev_below = sound_below

            # --- Light (LDR) detection print (edge) ---
            light_dark = (light_raw < LIGHT_DARK_THRESH)
            if light_dark and not _light_prev_dark:
                print(f"LIGHT BLOCKED / DARK (raw={light_raw})")
            elif (not light_dark) and _light_prev_dark:
                print(f"Light restored (raw={light_raw})")
            _light_prev_dark = light_dark

            time.sleep(0.05)

        else:
            time.sleep(0.05)

def destroy():
    try:
        if Buzz is not None:
            Buzz.stop()
        ADC.write(0)
    finally:
        GPIO.cleanup()

if __name__ == "__main__":
    try:
        setup()
        loop()
    except KeyboardInterrupt:
        destroy()
