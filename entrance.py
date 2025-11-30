import time
import re
import cv2
from easyocr import Reader
from datetime import datetime
from pymongo import MongoClient
import base64
import pyrebase

# ======================= MONGODB CONNECT ============================
client = MongoClient("mongodb://localhost:27017/")
db_mongo = client["parking_system"]
collection = db_mongo["parking_logs"]

# ======================= FIREBASE CONFIG ============================
firebaseConfig = {
    "apiKey": "AIzaSyBmDrZ2jzSGE7uuvFKtlVqu4SJ5GQbGfW8",
    "authDomain": "parking2611-ef0c0.firebaseapp.com",
    "databaseURL": "https://parking2611-ef0c0-default-rtdb.asia-southeast1.firebasedatabase.app",
    "storageBucket": "parking2611-ef0c0.firebasestorage.app"
}

firebase = pyrebase.initialize_app(firebaseConfig)
db = firebase.database()

# ======================= OCR ===============================
reader = Reader(['en'], gpu=False)  # GPU=False để ổn định

# Thời gian OCR tối đa
OCR_TIMEOUT = 12

def validate_plate(plate: str) -> bool:
    if not (8 <= len(plate) <= 9): return False
    if len(plate) >= 2 and (not plate[0].isdigit() or not plate[1].isdigit()): return False
    if len(plate) >= 3 and not plate[2].isalpha(): return False
    for x in plate[3:]:
        if not x.isdigit(): return False
    if 'O' in plate.upper() or 'I' in plate.upper(): return False
    return True

def save_to_db(plate, image):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _, buffer = cv2.imencode('.jpg', image)
    encoded_image = base64.b64encode(buffer).decode('utf-8')
    document = {
        "plate": plate,
        "time_in": now,
        "image_in": encoded_image,
        "time_out": None,
        "image_out": None,
        "fee": 0
    }
    collection.insert_one(document)
    print("=== Đã lưu vào MongoDB ===", plate)

# Biến local không lệ thuộc Firebase
last_trigger = 0

while True:
    try:
        # ĐỌC TRIGGER
        gate_trigger = db.child("gate_in_trigger").get().val()
        if gate_trigger is None:
            gate_trigger = 0

        # KHI ESP32 GỬI 1 → BẮT ĐẦU OCR
        if gate_trigger == 1 and last_trigger != 1:
            print(">>> ESP32 gửi trigger = 1 → Bắt đầu mở camera")

            cap = cv2.VideoCapture(0)
            start_time = time.time()
            detected_plate = None
            last_ocr_time = 0

            while True:
                success, frame = cap.read()
                if not success:
                    print("Không mở được camera")
                    break

                cv2.imshow("Camera - Plate Detection", frame)

                # ================== TIMEOUT ==================
                if time.time() - start_time > OCR_TIMEOUT:
                    print(">>> OCR TIMEOUT → Reset trigger về 0")
                    db.child("gate_in_trigger").set(0)
                    break

                # ================== CHẠY OCR MỖI 0.4S 1 LẦN ==================
                if time.time() - last_ocr_time > 0.4:
                    last_ocr_time = time.time()

                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    detections = reader.readtext(gray)

                    if detections:
                        text = "".join([d[1] for d in detections])
                        plate = re.sub(r"[^A-Za-z0-9]", "", text)

                        print("OCR:", plate)

                        if validate_plate(plate):
                            detected_plate = plate
                            print(">>> HỢP LỆ:", plate)

                            save_to_db(plate, frame)

                            # Gửi tín hiệu mở cửa
                            db.child("gate_in_trigger").set(2)

                            break

                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            cap.release()
            cv2.destroyAllWindows()
            print(">>> Camera tắt, quay lại chờ trigger")

        last_trigger = gate_trigger
        time.sleep(0.1)

    except Exception as e:
        print("Lỗi:", e)
        time.sleep(0.3)
