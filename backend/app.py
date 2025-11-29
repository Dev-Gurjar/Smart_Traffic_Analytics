# backend/app.py  -- REPLACE your file with this content
import os
import cv2
import time
import asyncio
import json
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from ultralytics import YOLO
from threading import Thread

app = FastAPI()

# Allow frontend dev server origins (adjust if needed)
origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost",
    "http://127.0.0.1",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# Config (env override)
VIDEO_SOURCE = os.environ.get("VIDEO_SOURCE", "sample_video.mp4")  # or "0"
MODEL_PATH = os.environ.get("MODEL_PATH", "models/best.pt")
CONF_THRESH = float(os.environ.get("CONF_THRESH", 0.4))
LANE_THRESHOLD = int(os.environ.get("LANE_THRESHOLD", 609))
HEAVY_TRAFFIC_THRESHOLD = int(os.environ.get("HEAVY_TRAFFIC_THRESHOLD", 10))

# polygons and crop params
vertices1 = np.array([(465, 350), (609, 350), (510, 630), (2, 630)], dtype=np.int32)
vertices2 = np.array([(678, 350), (815, 350), (1203, 630), (743, 630)], dtype=np.int32)
x1, x2 = 325, 635

print("Loading model:", MODEL_PATH)
model = YOLO(MODEL_PATH)

# latest annotated frame for MJPEG
_latest_frame = None

# WebSocket manager
class ConnectionManager:
    def __init__(self):
        self.active = set()
    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.add(ws)
    def disconnect(self, ws: WebSocket):
        self.active.discard(ws)
    async def broadcast(self, message: dict):
        to_remove = []
        for ws in list(self.active):
            try:
                await ws.send_text(json.dumps(message))
            except Exception:
                to_remove.append(ws)
        for ws in to_remove:
            self.disconnect(ws)

manager = ConnectionManager()

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        while True:
            # keep connection alive; server pushes updates
            await asyncio.sleep(10)
    except WebSocketDisconnect:
        manager.disconnect(ws)

def mjpeg_generator():
    """Yield latest annotated frame as MJPEG stream"""
    global _latest_frame
    while True:
        if _latest_frame is None:
            blank = np.zeros((480,640,3), dtype=np.uint8)
            _, jpg = cv2.imencode(".jpg", blank)
            frame_bytes = jpg.tobytes()
        else:
            try:
                _, jpg = cv2.imencode(".jpg", _latest_frame)
                frame_bytes = jpg.tobytes()
            except Exception as e:
                # if encoding failed, send blank
                blank = np.zeros((480,640,3), dtype=np.uint8)
                _, jpg = cv2.imencode(".jpg", blank)
                frame_bytes = jpg.tobytes()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        # small sleep to avoid tight loop
        time.sleep(0.03)

@app.get("/video_feed")
def video_feed():
    return StreamingResponse(mjpeg_generator(), media_type='multipart/x-mixed-replace; boundary=frame')

def processing_loop():
    """Main loop: read frames, run inference, annotate, update _latest_frame and broadcast counts"""
    global _latest_frame

    # prepare source: numeric webcam index or file path
    source_raw = VIDEO_SOURCE
    source = int(source_raw) if (isinstance(source_raw, str) and source_raw.isdigit()) else source_raw

    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print("Failed to open video source:", source_raw)
        return
    print("Video opened:", source_raw)

    frame_idx = 0
    def try_rewind(cap_obj):
        try:
            cap_obj.set(cv2.CAP_PROP_POS_FRAMES, 0)
            return True
        except Exception:
            return False

    while True:
        ret, frame = cap.read()
        if not ret:
            print("End of stream or can't read frame. Attempting rewind/reopen...")
            # webcam (int) can't be rewound; stop in that case
            if isinstance(source, int):
                print("Webcam source; stopping processing loop.")
                break
            # try to rewind to start
            if try_rewind(cap):
                print("Rewound video to start.")
                time.sleep(0.2)
                continue
            # else try re-open file
            cap.release()
            cap = cv2.VideoCapture(source)
            if not cap.isOpened():
                print("Failed to re-open video source; exiting processing loop.")
                break
            print("Re-opened video source; continuing.")
            time.sleep(0.2)
            continue

        frame_idx += 1
        t_frame = time.time()

        if frame is None:
            print(f"[{frame_idx}] Warning: read None frame")
            continue

        if frame_idx % 30 == 0:
            print(f"[{frame_idx}] processing frame at {time.strftime('%H:%M:%S', time.localtime())}")

        orig = frame.copy()

        # blackout (safe)
        try:
            frame[:x1, :] = 0
            frame[x2:, :] = 0
        except Exception:
            pass

        # inference (guarded)
        try:
            results = model.predict(frame, imgsz=640, conf=CONF_THRESH, verbose=False)
        except Exception as e:
            print("Inference exception:", e)
            time.sleep(0.01)
            continue

        try:
            processed = results[0].plot(line_width=1)
        except Exception as e:
            print("Plotting failed:", e)
            processed = orig.copy()

        # restore top/bottom
        try:
            processed[:x1, :] = orig[:x1, :].copy()
            processed[x2:, :] = orig[x2:, :].copy()
        except Exception:
            pass

        # draw polylines
        try:
            cv2.polylines(processed, [vertices1], isClosed=True, color=(0,255,0), thickness=2)
            cv2.polylines(processed, [vertices2], isClosed=True, color=(255,0,0), thickness=2)
        except Exception:
            pass

        # count vehicles by lane
        vehicles_left = 0
        vehicles_right = 0
        try:
            boxes = results[0].boxes
        except Exception:
            boxes = None

        if boxes is not None and len(boxes) > 0:
            try:
                xy = boxes.xyxy
                for b in xy:
                    x_left = float(b[0])
                    if x_left < LANE_THRESHOLD:
                        vehicles_left += 1
                    else:
                        vehicles_right += 1
            except Exception:
                try:
                    for b in boxes:
                        coords = b.xyxy.tolist()[0] if hasattr(b.xyxy, 'tolist') else list(b.xyxy)
                        if coords[0] < LANE_THRESHOLD:
                            vehicles_left += 1
                        else:
                            vehicles_right += 1
                except Exception:
                    pass

        intensity_left = "Heavy" if vehicles_left > HEAVY_TRAFFIC_THRESHOLD else "Smooth"
        intensity_right = "Heavy" if vehicles_right > HEAVY_TRAFFIC_THRESHOLD else "Smooth"

        # draw info rectangles + text
        try:
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = 0.9
            font_color = (255,255,255)
            bg_color = (0,0,255)

            tl = (10, 50)
            cv2.rectangle(processed, (tl[0]-10, tl[1]-30), (tl[0]+460, tl[1]+10), bg_color, -1)
            cv2.putText(processed, f'Vehicles in Left Lane: {vehicles_left}', tl, font, font_scale, font_color, 2, cv2.LINE_AA)
            tl2 = (10, 100)
            cv2.rectangle(processed, (tl2[0]-10, tl2[1]-30), (tl2[0]+460, tl2[1]+10), bg_color, -1)
            cv2.putText(processed, f'Traffic Intensity: {intensity_left}', tl2, font, font_scale, font_color, 2, cv2.LINE_AA)

            tr = (820, 50)
            cv2.rectangle(processed, (tr[0]-10, tr[1]-30), (tr[0]+460, tr[1]+10), bg_color, -1)
            cv2.putText(processed, f'Vehicles in Right Lane: {vehicles_right}', tr, font, font_scale, font_color, 2, cv2.LINE_AA)
            tr2 = (820, 100)
            cv2.rectangle(processed, (tr2[0]-10, tr2[1]-30), (tr2[0]+460, tr2[1]+10), bg_color, -1)
            cv2.putText(processed, f'Traffic Intensity: {intensity_right}', tr2, font, font_scale, font_color, 2, cv2.LINE_AA)
        except Exception:
            pass

        # update latest frame
        _latest_frame = processed

        # broadcast counts (best-effort)
        payload = {
            "vehicles_left": vehicles_left, "vehicles_right": vehicles_right,
            "intensity_left": intensity_left, "intensity_right": intensity_right,
            "frame_idx": frame_idx, "ts": t_frame
        }
        try:
            loop = asyncio.new_event_loop()
            loop.run_until_complete(manager.broadcast(payload))
            loop.close()
        except Exception:
            pass

        # small sleep
        time.sleep(0.01)

    cap.release()
    print("Processing loop exited.")

# start thread on startup
@app.on_event("startup")
def start_background():
    t = Thread(target=processing_loop, daemon=True)
    t.start()

@app.get("/")
def read_root():
    return {"status":"ok", "video": "/video_feed", "ws": "/ws"}

if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)
