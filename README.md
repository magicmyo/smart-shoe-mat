# Smart Shoe Mat System

Smart Shoe Mat System is a Raspberry Pi–based IoT prototype that checks for wet footwear at an entrance. It uses pressure to detect when shoes are on the mat, then checks the rain and moisture sensors. An RGB LED, buzzer, and spoken prompts give immediate feedback, while AWS records events for monitoring.

## Prototype photos

| Assembled prototype | Open enclosure | Side view |
| --- | --- | --- |
| <img src="docs/images/prototype-enclosure.jpg" alt="Closed prototype enclosure with a speaker and shoes on the mat" width="240"> | <img src="docs/images/prototype-electronics.jpg" alt="Overhead view of the open enclosure with a Raspberry Pi, breadboard, wiring, and sensors" width="240"> | <img src="docs/images/prototype-side-view.jpg" alt="Side view showing the open enclosure, sensor placement, and speaker beside the shoes" width="240"> |

## System architecture

![Smart Shoe Mat architecture showing the Raspberry Pi, AWS cloud services, Grafana, and desktop and mobile clients](docs/images/system-architecture.png)

The Raspberry Pi publishes sensor readings and status events over MQTT to AWS IoT Core. An IoT rule forwards the events to AWS Lambda, which writes them to MySQL. The diagram shows Grafana as the dashboard for viewing the stored events.

## How it works

1. Press the button to start a pre-check of the rain and moisture sensors.
2. Place footwear on the mat. The pressure sensor triggers monitoring, and a PIR sensor detects nearby movement.
3. The Raspberry Pi signals the result through the LED, buzzer, and voice prompts. It also publishes events such as pressure detected, moisture detected, and pressure released.

## Project files

| File | Purpose |
| --- | --- |
| [36_SmarShoeMat_aws.py](36_SmarShoeMat_aws.py) | Raspberry Pi application with sensor monitoring, alerts, and AWS event publishing |
| [PCF8591.py](PCF8591.py) | I²C driver for the analog-to-digital converter used by the pressure, rain, and moisture sensors |
| [aws_conn.py](aws_conn.py) | MQTT connection and event publishing for AWS IoT Core |
| [lambda_function.py](lambda_function.py) | AWS Lambda handler that retrieves the database secret and inserts events into MySQL |
| [archive/](archive/) | Earlier experiments and sensor test scripts |

The [research report](SensorVerseTeam_ResearchProject_V2.docx) and [project presentation](Smart%20Shoe%20Mat%20System_V1_final.pptx) cover the design and prototype.

## Run on a Raspberry Pi

1. Enable I²C and connect the hardware using the BOARD pin numbers and ADC channels in `36_SmarShoeMat_aws.py`. The driver uses I²C bus 1 and the application sets the ADC address to `0x48`.
2. Install the Python packages `RPi.GPIO`, `smbus2`, and `awsiotsdk` in your project environment. Install `espeak-ng` on the Pi for spoken prompts.
3. Set your AWS IoT endpoint, client ID, and MQTT topic in `aws_conn.py`. Set the paths to your device certificate, private key, and Amazon root CA. Keep the private key outside version control.
4. Start the application and press the mat’s button to begin the sensor pre-check.

   ```bash
   python3 36_SmarShoeMat_aws.py
   ```

For cloud event storage, configure an AWS IoT rule to invoke the Lambda handler and make `pymysql` available in the Lambda deployment. Set `DB_HOST`, `DB_USER`, and `DB_NAME` for MySQL, and set `DB_PASS` to the AWS Secrets Manager secret ARN. The handler writes to the `iot_events` table.
