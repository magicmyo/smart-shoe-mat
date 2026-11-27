import json, os, pymysql, boto3, datetime

# RDS connection info
DB_HOST = os.environ["DB_HOST"]
DB_USER = os.environ["DB_USER"]
DB_NAME = os.environ["DB_NAME"]
SECRET_ARN = os.environ["DB_PASS"]

def lambda_handler(event, context):
    msg = event.get("message") if isinstance(event, dict) and "message" in event else event
    if isinstance(msg, str):
        msg = json.loads(msg)

    conn = pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME
    )

    sql = """
    INSERT INTO iot_events
    (device_id, event_type, event_value, sensor_type, sensor_value, ts_utc)
    VALUES (%s, %s, %s, %s, %s, %s)
    """

    data = (
        msg.get("deviceId","unknown"),
        msg.get("eventType","unknown"),
        msg.get("eventValue",""),
        msg.get("sensorType",""),
        msg.get("sensorValue"),
        msg.get("timestamp", datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"))
    )

    with conn.cursor() as cur:
        cur.execute(sql, data)
        conn.commit()
    conn.close()

    return {"status": "OK", "inserted": 1, "data": data}
