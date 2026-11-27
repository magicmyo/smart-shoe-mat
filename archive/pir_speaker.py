#!/usr/bin/env python3
import RPi.GPIO as GPIO
import time, subprocess

PIR_GPIO = 18  # BCM numbering (Pin 11)
COOLDOWN = 5.0  # seconds to avoid repeats
PHRASE = "Welcome to Smart Shoe Mat System. Kindly place your shoes properly on the mat."

GPIO.setmode(GPIO.BCM)
GPIO.setup(PIR_GPIO, GPIO.IN)

print("PIR + Voice ready. Warming up sensor...")
time.sleep(2)  # PIR warm-up

last_spoken = 0.0
last_state = 0

def say(text):
    subprocess.run([
        "espeak-ng",
        "-s", "140",          # speed (words/min)
        "-v", "en+f3",        # voice (try en+m3, en+f3, etc.)
        text
    ], check=False)

try:
    while True:
        state = GPIO.input(PIR_GPIO)
        now = time.time()

        # Trigger on rising edge (0 -> 1)
        if state == 1 and last_state == 0 and (now - last_spoken) > COOLDOWN:
            print("Motion detected → speaking...")
            say(PHRASE)
            last_spoken = now

        last_state = state
        time.sleep(0.05)

except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()