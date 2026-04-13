TELEGRAM_TOKEN = "8712262638:AAF6FSl2A0AD6KiWahGzDTf1JP0oG8DhLSk"   # ⚠️ Replace with your new token after revoking old one
TELEGRAM_CHAT_ID = "5511528477"   
ALERT_COOLDOWN = 60  

FIRE_CLASS_ID = 0            
CONFIRMATION_FRAMES = 8      # reduced from 10 → faster confirmation, less stutter
GROWTH_FRAMES = 25           # reduced from 30 → marginal improvement
FLICKER_THRESHOLD = 3.5      # unchanged
ZONE_RADIUS = 150            # unchanged
MAX_LOST_FRAMES = 20         # increased from 15 → zones survive brief detection drops

CSV_FILE = "incident_logs.csv"