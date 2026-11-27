# aws_conn.py
import os
import inspect

import json
from datetime import datetime, timezone
from awscrt import mqtt
from awsiot import mqtt_connection_builder

script_dir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))

ENDPOINT = "a1uyz0s3mqqq26-ats.iot.ap-southeast-2.amazonaws.com"
CLIENT_ID = "SmartShoeMat"
PATH_CERT = os.path.join(script_dir, 'certs', '2b9c264c7f7c29671cc4824d16bd7095dff2fe5994bdf2e8a513a80a85c49ce2-certificate.pem.crt')
PATH_KEY  = os.path.join(script_dir, 'certs', '2b9c264c7f7c29671cc4824d16bd7095dff2fe5994bdf2e8a513a80a85c49ce2-private.pem.key')
PATH_ROOT = os.path.join(script_dir, 'certs', 'AmazonRootCA1.pem')

TOPIC_PUB = "smartmat/pi/events"

mqtt_connection = mqtt_connection_builder.mtls_from_path(
    endpoint=ENDPOINT,
    cert_filepath=PATH_CERT,
    pri_key_filepath=PATH_KEY,
    ca_filepath=PATH_ROOT,
    client_id=CLIENT_ID,
    clean_session=True,
    keep_alive_secs=30
)

print("Connecting to AWS IoT...")
mqtt_connection.connect().result()
print("Connected to AWS IoT Core")

def publish_event(eventType, pressureRaw=None, rainRaw=None, moistureRaw=None, pir=None):
    payload = {
        "deviceId": CLIENT_ID,
        "eventType": eventType,
        "pressureRaw": pressureRaw,
        "rainRaw": rainRaw,
        "moistureRaw": moistureRaw,
        "pir": pir,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    mqtt_connection.publish(
        topic=TOPIC_PUB,
        payload=json.dumps(payload),
        qos=mqtt.QoS.AT_LEAST_ONCE
    )
    print("Published to AWS:", payload)

