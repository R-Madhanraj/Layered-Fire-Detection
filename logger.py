
import cv2
import requests
import csv
import os
from datetime import datetime
from config import *

def setup_csv():
    """Creates the CSV file if it doesn't exist."""
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Zone_ID", "Status", "Threat_Score", "Pixel_Area"])
            print("[INFO] Created new incident_logs.csv audit file.")

def send_telegram_alert(frame_image, message):
    """Sends the image and message payload to Telegram."""
    try:
        temp_image_path = "emergency_alert.jpg"
        cv2.imwrite(temp_image_path, frame_image)
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
        files = {'photo': open(temp_image_path, 'rb')}
        data = {'chat_id': TELEGRAM_CHAT_ID, 'caption': message}
        requests.post(url, files=files, data=data)
        print("[SUCCESS] 📱 Image and Data delivered to phone!")
    except Exception as e:
        print(f"[ERROR] Could not connect to Telegram: {e}")


def log_incident_to_csv(zone_id, status, threat_score, flicker, area):
    """Writes the event data to a permanent CSV audit trail."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(CSV_FILE, mode='a', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([timestamp, zone_id, status, f"{threat_score}%", area])