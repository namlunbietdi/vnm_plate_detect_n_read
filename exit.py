import time
import re
import cv2
from easyocr import Reader
from datetime import datetime
from pymongo import MongoClient
import pyrebase
import base64
import math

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
db_fb = firebase.database()

# ======================= CAMERA + OCR ===============================
reader = Reader(['en'], gpu=False)
OCR_TIMEOUT = 12
MAX_RETRY = 3  # số lần quét tối đa nếu biển số sai


# ======================= PHÍ ========================================
def calculate_fee(time_in_str, time_out):
    fmt = "%Y-%m-%d %H:%M:%S"
    time_in = datetime.strptime(time_in_str, fmt)
    delta = time_out - time_in
    total_hours = delta.total_seconds() / 3600
    total_days = int(total_hours // 24)
    remaining_hours = total_hours % 24
    fee = 15000 * (total_days + 1)
    if remaining_hours > 0:
        fee += math.ceil(remaining_hours) * 15000 / 24
    return int(fee)


# ======================= HÀM HỖ TRỢ =================================
def validate_plate(plate: str) -> bool:
    if not (8 <= len(plate) <= 9): return False
    if len(plate) >= 2 and (not plate[0].isdigit() or not plate[1].isdigit()): return False
    if len(plate) >= 3 and not plate[2].isalpha(): return False
    for x in plate[3:]:
        if not x.isdigit(): return False
    if 'O' in plate.upper() or 'I' in plate.upper(): return False
    return True


print(">>> Chương trình exit.py đang chạy...")

last_trigger = 0

while True:
    try:
        trigger = db_fb.child("gate_out_trigger").get().val() or 0

        # Khi ESP gửi trigger = 1 → mở camera đọc biển số
        if trigger == 1 and last_trigger != 1:
            print(">>> Trigger OUT = 1 → Bật camera")
            cap = cv2.VideoCapture(0)
            start_time = time.time()
            retry_count = 0
            plate_validated = False

            while retry_count < MAX_RETRY and not plate_validated:
                detected_plate = None
                last_ocr_time = 0
                print(f"--- Lần thử thứ {retry_count + 1} ---")

                while True:
                    success, img = cap.read()
                    if not success:
                        print("Không thể mở camera!")
                        break

                    cv2.imshow("Exit Plate Detection", img)

                    if time.time() - start_time > OCR_TIMEOUT:
                        print(">>> OCR TIMEOUT")
                        break

                    # OCR mỗi 0.4s
                    if time.time() - last_ocr_time > 0.4:
                        last_ocr_time = time.time()
                        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                        detections = reader.readtext(gray)

                        if detections:
                            text = "".join([d[1] for d in detections])
                            plate = re.sub(r"[^A-Za-z0-9]", "", text)
                            print("OCR:", plate)

                            if validate_plate(plate):
                                record = collection.find_one({"plate": plate, "time_out": None})
                                if record:
                                    detected_plate = plate
                                    plate_validated = True

                                    # =================== TÍNH PHÍ VÀ CẬP NHẬT MONGO ===================
                                    now = datetime.now()
                                    _, buffer = cv2.imencode('.jpg', img)
                                    encoded_image = base64.b64encode(buffer).decode('utf-8')
                                    fee = calculate_fee(record["time_in"], now)

                                    collection.update_one(
                                        {"_id": record["_id"]},
                                        {"$set": {
                                            "time_out": now.strftime("%Y-%m-%d %H:%M:%S"),
                                            "image_out": encoded_image,
                                            "fee": fee
                                        }}
                                    )
                                    print(f"✅ Xe ra: {plate}, Phí: {fee} VND")

                                    # Gửi trigger = 2 để ESP mở servo
                                    db_fb.child("gate_out_trigger").set(2)
                                    print(">>> Trigger OUT = 2, chờ ESP mở servo")
                                    break
                                else:
                                    print(f"❌ Xe {plate} chưa vào bãi hoặc đã ra trước đó.")
                                    break

                    if cv2.waitKey(1) & 0xFF == ord('q'):
                        break

                if not plate_validated:
                    retry_count += 1
                    if retry_count < MAX_RETRY:
                        print(">>> Quét lại lần nữa...")
                    else:
                        print(">>> Sai quá 3 lần, gửi trigger = 0 để ESP báo lỗi")
                        db_fb.child("gate_out_trigger").set(0)

            cap.release()
            cv2.destroyAllWindows()
            print(">>> Camera tắt, quay lại chờ trigger mới")

        last_trigger = trigger
        time.sleep(0.1)

    except Exception as e:
        print("Lỗi:", e)
        time.sleep(0.3)
