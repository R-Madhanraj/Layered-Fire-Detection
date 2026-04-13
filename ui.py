import sys
import cv2
import numpy as np
import math
import time
import threading
from collections import deque
from datetime import datetime

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QVBoxLayout,
    QHBoxLayout, QGridLayout, QFrame, QScrollArea, QSizePolicy
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import (
    QImage, QPixmap, QColor, QPainter, QPen, QBrush,
    QFont, QPainterPath, QLinearGradient
)

from ultralytics import YOLO
from config import *
from logger import setup_csv, send_telegram_alert, log_incident_to_csv

C_BG     = "#0a0c0f"
C_PANEL  = "#0f1318"
C_PANEL2 = "#141920"
C_BORDER = "#1e2530"
C_TEXT   = "#c8d0dc"
C_MUTED  = "#3d4a5c"
C_ACCENT = "#e85d3a"
C_AMBER  = "#f0a04a"
C_SAFE   = "#2dcc89"
C_WHITE  = "#ffffff"


def qs(widget, css):
    widget.setStyleSheet(css)


class HSep(QFrame):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.HLine)
        self.setFixedHeight(1)
        qs(self, f"background:{C_BORDER}; border:none;")


class VSep(QFrame):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.VLine)
        self.setFixedWidth(1)
        qs(self, f"background:{C_BORDER}; border:none;")


def make_label(text, size=11, color=C_TEXT, bold=False, mono=False):
    lbl = QLabel(text)
    font = QFont("Courier New" if mono else "Arial", size)
    font.setBold(bold)
    lbl.setFont(font)
    qs(lbl, f"color:{color}; background:transparent;")
    return lbl


def make_tag(text, color=C_ACCENT):
    lbl = QLabel(text)
    lbl.setFont(QFont("Courier New", 8))
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    bg = color + "22"; border = color + "55"
    qs(lbl, f"color:{color}; background:{bg}; border:1px solid {border};"
             f"border-radius:3px; padding:2px 8px; letter-spacing:1px;")
    return lbl


class ThreatGauge(QWidget):
    def __init__(self):
        super().__init__()
        self._value = 0
        self._target = 0
        self._anim = QTimer()
        self._anim.timeout.connect(self._step)
        self._anim.start(16)
        self.setMinimumSize(160, 160)

    def set_value(self, v):
        self._target = max(0, min(100, v))

    def _step(self):
        if abs(self._value - self._target) > 0.5:
            self._value += (self._target - self._value) * 0.12
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w // 2, h // 2
        r = min(w, h) // 2 - 18
        pen = QPen(QColor(C_BORDER), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(cx-r, cy-r, r*2, r*2, 225*16, -270*16)
        v = self._value
        arc_color = QColor(C_ACCENT) if v > 70 else (QColor(C_AMBER) if v > 40 else QColor(C_SAFE))
        pen2 = QPen(arc_color, 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.drawArc(cx-r, cy-r, r*2, r*2, 225*16, int(-270*16*v/100))
        p.setFont(QFont("Arial", 28, QFont.Weight.Bold))
        p.setPen(QPen(arc_color))
        p.drawText(cx-36, cy-16, 72, 32, Qt.AlignmentFlag.AlignCenter, f"{int(v)}")
        p.setFont(QFont("Courier New", 9))
        p.setPen(QPen(QColor(C_MUTED)))
        p.drawText(cx-28, cy+10, 56, 18, Qt.AlignmentFlag.AlignCenter, "THREAT %")


class FlickerSparkline(QWidget):
    def __init__(self):
        super().__init__()
        self._data = deque(maxlen=30)
        self.setMinimumHeight(60)

    def push(self, val):
        self._data.append(val)
        self.update()

    def paintEvent(self, e):
        if len(self._data) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        data = list(self._data)
        mx = max(data) if max(data) > 0 else 1
        pts = [(i * w / (len(data)-1), h - 4 - (v/mx)*(h-8)) for i, v in enumerate(data)]
        path = QPainterPath()
        path.moveTo(pts[0][0], h)
        path.lineTo(pts[0][0], pts[0][1])
        for x, y in pts[1:]:
            path.lineTo(x, y)
        path.lineTo(pts[-1][0], h)
        path.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor(C_AMBER + "55"))
        grad.setColorAt(1, QColor(C_AMBER + "00"))
        p.fillPath(path, QBrush(grad))
        lp = QPainterPath()
        lp.moveTo(pts[0][0], pts[0][1])
        for x, y in pts[1:]:
            lp.lineTo(x, y)
        p.setPen(QPen(QColor(C_AMBER), 1.5, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(lp)


class ZoneRow(QWidget):
    def __init__(self, zone_id):
        super().__init__()
        self.zone_id = zone_id
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(10)
        self.id_lbl    = make_label(f"Z{zone_id}", 9, C_MUTED, mono=True)
        self.id_lbl.setFixedWidth(24)
        self.bar_bg    = QFrame()
        self.bar_bg.setFixedHeight(5)
        qs(self.bar_bg, f"background:{C_BORDER}; border-radius:2px;")
        self.bar_fill  = QFrame(self.bar_bg)
        self.bar_fill.setFixedHeight(5)
        qs(self.bar_fill, f"background:{C_SAFE}; border-radius:2px;")
        self.bar_fill.setFixedWidth(0)
        self.pct_lbl   = make_label("0%",  9, C_SAFE,  mono=True)
        self.pct_lbl.setFixedWidth(34)
        self.sigma_lbl = make_label("σ=—", 9, C_MUTED, mono=True)
        self.sigma_lbl.setFixedWidth(52)
        self.status_lbl = make_tag("SAFE", C_SAFE)
        self.status_lbl.setFixedWidth(72)
        lay.addWidget(self.id_lbl)
        lay.addWidget(self.bar_bg, 1)
        lay.addWidget(self.pct_lbl)
        lay.addWidget(self.sigma_lbl)
        lay.addWidget(self.status_lbl)
        qs(self, f"background:{C_PANEL2}; border:0.5px solid {C_BORDER}; border-radius:5px;")

    def update_zone(self, threat, sigma, status):
        is_alarm = "ALARM" in status
        color = C_ACCENT if is_alarm else (C_AMBER if threat > 40 else C_SAFE)
        self.pct_lbl.setText(f"{int(threat)}%")
        qs(self.pct_lbl, f"color:{color}; background:transparent;")
        self.sigma_lbl.setText(f"σ={sigma:.1f}")
        bg = color+"22"; border = color+"44"
        short = ("ALARM" if is_alarm else
                 "WAIT"  if status == "Checking..." else
                 "IVA"   if status == "Measuring IVA..." else "SAFE")
        self.status_lbl.setText(short)
        qs(self.status_lbl,
           f"color:{color}; background:{bg}; border:1px solid {border};"
           f"border-radius:3px; padding:2px 8px; letter-spacing:1px;")
        bar_w = int(self.bar_bg.width() * threat / 100)
        self.bar_fill.setFixedWidth(max(0, bar_w))
        qs(self.bar_fill, f"background:{color}; border-radius:2px;")


# ── Inference thread — mirrors main.py logic exactly ─────────────────────────
class InferenceThread(QThread):
    frame_ready  = pyqtSignal(object, object)
    stats_update = pyqtSignal(int, int, int, int)

    def __init__(self):
        super().__init__()
        self._running = True
        self._total   = 0
        self._alarms  = 0
        self._spoofs  = 0
        self._fps_buf = deque(maxlen=30)

    def run(self):
        setup_csv()
        model = YOLO('best.pt')                  # matches main.py
        cap   = cv2.VideoCapture('test_fire.mp4')   # swap to 0 for webcam
        cap.set(cv2.CAP_PROP_POS_FRAMES, 420)       # skip first 14 seconds (14 × 30fps)

        active_zones    = {}
        next_zone_id    = 1
        # per-zone cooldown — two fires in different zones both get alerted

        while self._running:
            success, frame = cap.read()
            if not success:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue

            t0 = time.time()

            # Engine 1 — YOLO
            results = model.predict(frame, conf=0.42, verbose=False, device=0)
            current_frame_boxes = []
            if results[0].boxes is not None:
                boxes     = results[0].boxes.xyxy.cpu().numpy()
                class_ids = results[0].boxes.cls.int().cpu().tolist()
                for box, cls_id in zip(boxes, class_ids):
                    if cls_id == FIRE_CLASS_ID:
                        current_frame_boxes.append(box)

            # Engine 2 — Zone tracker (exact match to main.py)
            matched_zone_ids = set()
            for box in current_frame_boxes:
                x1, y1, x2, y2 = map(int, box)
                cx, cy = (x1+x2)/2, (y1+y2)/2
                best_match_id = None
                best_dist     = ZONE_RADIUS
                for z_id, zone in active_zones.items():
                    if z_id in matched_zone_ids:
                        continue
                    zx1, zy1, zx2, zy2 = zone['box']
                    zcx, zcy = (zx1+zx2)/2, (zy1+zy2)/2
                    dist = math.hypot(cx-zcx, cy-zcy)
                    if dist < best_dist:
                        best_dist     = dist
                        best_match_id = z_id
                if best_match_id is not None:
                    matched_zone_ids.add(best_match_id)
                    active_zones[best_match_id]['box']           = (x1, y1, x2, y2)
                    active_zones[best_match_id]['frames_active'] += 1
                    active_zones[best_match_id]['lost_frames']   = 0
                else:
                    active_zones[next_zone_id] = {
                        'box':             (x1, y1, x2, y2),
                        'frames_active':   1,
                        'lost_frames':     0,
                        'intensities':     [],
                        'baseline':        0,
                        'status':          'Checking...',
                        'threat_score':    0,
                        'last_alert_time': 0.0,   # Fix 1: per-zone cooldown
                    }
                    matched_zone_ids.add(next_zone_id)
                    next_zone_id += 1

            for z_id in list(active_zones.keys()):
                if z_id not in matched_zone_ids:
                    active_zones[z_id]['lost_frames'] += 1
                    if active_zones[z_id]['lost_frames'] > MAX_LOST_FRAMES:
                        del active_zones[z_id]

            # Engine 3 — IVA / Flicker (exact match)
            for z_id, zone in active_zones.items():
                x1, y1, x2, y2 = zone['box']
                if zone['lost_frames'] == 0:
                    h_f, w_f = frame.shape[:2]
                    cx1, cy1 = max(0, x1), max(0, y1)
                    cx2, cy2 = min(w_f, x2), min(h_f, y2)
                    if cx2 > cx1 and cy2 > cy1:
                        box_w, box_h = cx2-cx1, cy2-cy1
                        core_x1 = int(cx1 + box_w*0.25)
                        core_y1 = int(cy1 + box_h*0.25)
                        core_x2 = int(cx2 - box_w*0.25)
                        core_y2 = int(cy2 - box_h*0.25)
                        if core_x2 > core_x1 and core_y2 > core_y1:
                            roi = frame[core_y1:core_y2, core_x1:core_x2]
                        else:
                            roi = frame[cy1:cy2, cx1:cx2]
                        gray_roi        = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                        mean_brightness = cv2.mean(gray_roi)[0]
                        zone['intensities'].append(mean_brightness)
                        if len(zone['intensities']) > 30:
                            zone['intensities'].pop(0)

                # Engine 4 — State machine (exact match)
                current_area = (x2-x1) * (y2-y1)
                frames_alive = zone['frames_active']
                flicker_std  = (np.std(zone['intensities'])
                                if len(zone['intensities']) > 10 else 0)

                if frames_alive < CONFIRMATION_FRAMES:
                    cv2.rectangle(frame, (x1,y1), (x2,y2), (0,0,255), 2)
                    cv2.putText(frame, f"Wait: {frames_alive}/{CONFIRMATION_FRAMES}",
                                (x1, y1-10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0,0,255), 2)

                elif frames_alive == CONFIRMATION_FRAMES:
                    zone['baseline'] = current_area
                    cv2.rectangle(frame, (x1,y1), (x2,y2), (0,255,255), 2)

                elif CONFIRMATION_FRAMES < frames_alive < (CONFIRMATION_FRAMES + GROWTH_FRAMES):
                    cv2.rectangle(frame, (x1,y1), (x2,y2), (0,255,255), 2)
                    cv2.putText(frame, "Measuring IVA...",
                                (x1, y1-10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0,255,255), 2)

                else:
                    # Fix 2: state machine decay — re-evaluate every frame so
                    # a suppressed fire can de-escalate instead of staying ALARM forever
                    is_growing    = current_area >= zone['baseline'] * 1.02
                    is_flickering = flicker_std >= FLICKER_THRESHOLD

                    if is_flickering and is_growing:
                        zone['status'] = "ALARM: REAL FIRE (GROWING)"
                    elif is_flickering:
                        zone['status'] = "ALARM: REAL FIRE (FLICKERING)"
                    elif is_growing and not is_flickering:
                        zone['status'] = "SAFE: MOVING PHOTO / SPOOF"
                    else:
                        zone['status'] = "SAFE: STATIC WARNING"

                    # Threat score
                    frame_area   = frame.shape[0] * frame.shape[1]
                    threat_score = 0
                    if "ALARM" in zone['status']:
                        base_score    = 40
                        growth_bonus  = min(20, ((current_area - zone['baseline']) /
                                                  max(1, zone['baseline'])) * 20)
                        flicker_bonus = min(20, ((flicker_std - FLICKER_THRESHOLD) /
                                                  FLICKER_THRESHOLD) * 20)
                        area_ratio    = current_area / frame_area
                        size_bonus    = min(20, (area_ratio / 0.15) * 20)
                        threat_score  = int(min(100,
                                            base_score +
                                            max(0, growth_bonus) +
                                            max(0, flicker_bonus) +
                                            size_bonus))
                    elif "SAFE" in zone['status']:
                        threat_score = int(min(30, (flicker_std / FLICKER_THRESHOLD) * 30))

                    zone['threat_score'] = threat_score

                    # Fix 1: per-zone alert cooldown
                    if "ALARM" in zone['status']:
                        current_time = time.time()
                        if current_time - zone['last_alert_time'] > ALERT_COOLDOWN:
                            zone['last_alert_time'] = current_time
                            self._alarms += 1
                            self._total  += 1
                            log_incident_to_csv(z_id, zone['status'],
                                                threat_score, flicker_std, current_area)
                            alert_msg = (f"🔥 URGENT FIRE DETECTED 🔥\n\n"
                                         f"Threat Score: {threat_score}%\n"
                                         f"Status: {zone['status']}\n\n"
                                         f"Immediate Action Required.")
                            snap = frame.copy()
                            threading.Thread(target=send_telegram_alert,
                                             args=(snap, alert_msg), daemon=True).start()

                    if ("SPOOF" in zone['status'] or
                            ("SAFE" in zone['status'] and
                             zone['status'] not in ('Checking...', 'Measuring IVA...'))):
                        self._spoofs += 1

                    # Fix 3: green box for confirmed fire, orange for safe
                    # Pill-style label above box with zone, status, threat score
                    box_color = (0, 220, 80) if "ALARM" in zone['status'] else (0, 140, 255)
                    thickness = 3 if "ALARM" in zone['status'] else 2
                    cv2.rectangle(frame, (x1,y1), (x2,y2), box_color, thickness)

                    label = f"Z{z_id} | {zone['status'][:22]} | {threat_score}%"
                    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
                    cv2.rectangle(frame, (x1, y1-th-10), (x1+tw+10, y1), box_color, -1)
                    cv2.putText(frame, label, (x1+5, y1-5),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0,0,0), 1)

                    sigma_label = f"sigma={flicker_std:.2f}"
                    cv2.putText(frame, sigma_label, (x1, y2+18),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.42, box_color, 1)

                    if zone['lost_frames'] > 0:
                        cv2.putText(frame,
                                    f"COASTING... ({MAX_LOST_FRAMES - zone['lost_frames']})",
                                    (x1, y2+34), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0,165,255), 1)

            self._fps_buf.append(1.0 / max(time.time()-t0, 0.001))
            fps = int(np.mean(self._fps_buf))
            cv2.putText(frame, f"{fps} FPS", (8,22),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (60,70,80), 1)

            self.frame_ready.emit(frame, dict(active_zones))
            self.stats_update.emit(self._total, self._alarms, self._spoofs, fps)

            # Cap at 30 FPS
            elapsed = time.time() - t0
            sleep_ms = max(1, int((0.0333 - elapsed) * 1000))
            cv2.waitKey(sleep_ms)

        cap.release()

    def stop(self):
        self._running = False
        self.wait()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FireSentinel — Edge IoT Detection Pipeline v2.0")
        self.setMinimumSize(1200, 700)
        qs(self, f"background:{C_BG};")
        self._start_time = time.time()
        self._zone_rows  = {}
        self._build_ui()
        self._start_clock()
        self._start_inference()

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0,0,0,0)
        rl.setSpacing(0)
        rl.addWidget(self._make_header())
        rl.addWidget(HSep())

        self._alarm_banner = QLabel("  ⚠  ALARM — CONFIRMED FIRE DETECTED")
        self._alarm_banner.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        self._alarm_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._alarm_banner.setFixedHeight(36)
        qs(self._alarm_banner,
           f"background:{C_ACCENT}22; color:{C_ACCENT};"
           f"border-bottom:1px solid {C_ACCENT}55; letter-spacing:2px;")
        self._alarm_banner.hide()
        rl.addWidget(self._alarm_banner)

        content = QWidget()
        cl = QHBoxLayout(content)
        cl.setContentsMargins(0,0,0,0); cl.setSpacing(0)
        cl.addWidget(self._make_video_panel(), stretch=3)
        cl.addWidget(VSep())
        cl.addWidget(self._make_sidebar(), stretch=0)
        rl.addWidget(content, stretch=1)
        rl.addWidget(HSep())
        rl.addWidget(self._make_statusbar())

    def _make_header(self):
        w = QWidget(); w.setFixedHeight(52)
        qs(w, f"background:{C_PANEL};")
        lay = QHBoxLayout(w); lay.setContentsMargins(20,0,20,0)
        icon = make_label("▲", 16, C_ACCENT)
        name = make_label("FireSentinel", 14, C_WHITE, bold=True)
        sub  = make_label("EDGE IOT OPERATIONS", 8, C_MUTED, mono=True)
        col  = QVBoxLayout(); col.setSpacing(0)
        col.addWidget(name); col.addWidget(sub)
        lay.addWidget(icon); lay.addSpacing(8); lay.addLayout(col)
        lay.addStretch()
        self._status_dot  = make_label("●", 10, C_SAFE)
        self._status_text = make_label("SYSTEM ARMED", 9, C_SAFE, mono=True)
        lay.addWidget(self._status_dot); lay.addSpacing(4)
        lay.addWidget(self._status_text); lay.addSpacing(28)
        self._clock_lbl  = make_label("--:--:--", 11, C_TEXT, mono=True)
        self._uptime_lbl = make_label("UPTIME 00:00:00", 8, C_MUTED, mono=True)
        ccol = QVBoxLayout(); ccol.setSpacing(2)
        ccol.addWidget(self._clock_lbl); ccol.addWidget(self._uptime_lbl)
        lay.addLayout(ccol)
        return w

    def _make_video_panel(self):
        w = QWidget(); qs(w, "background:#010409;")
        lay = QVBoxLayout(w); lay.setContentsMargins(0,0,0,0)
        self._video_label = QLabel("Initialising pipeline...")
        self._video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._video_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        qs(self._video_label, "color:#1e2530; background:#010409; font-size:13px;")
        lay.addWidget(self._video_label)
        return w

    def _make_sidebar(self):
        w = QWidget(); w.setFixedWidth(280)
        qs(w, f"background:{C_PANEL};")
        lay = QVBoxLayout(w); lay.setContentsMargins(16,16,16,16); lay.setSpacing(16)

        lay.addWidget(make_label("THREAT LEVEL", 8, C_MUTED, mono=True))
        self._gauge = ThreatGauge(); self._gauge.setFixedHeight(160)
        lay.addWidget(self._gauge, alignment=Qt.AlignmentFlag.AlignCenter)
        self._status_badge = make_tag("MONITORING", C_MUTED)
        lay.addWidget(self._status_badge, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(HSep())

        lay.addWidget(make_label("FLICKER VARIANCE (σ)", 8, C_MUTED, mono=True))
        self._sparkline = FlickerSparkline(); self._sparkline.setFixedHeight(64)
        qs(self._sparkline,
           f"background:{C_PANEL2}; border:0.5px solid {C_BORDER}; border-radius:5px;")
        lay.addWidget(self._sparkline)
        self._sigma_lbl = make_label("σ = —", 9, C_AMBER, mono=True)
        lay.addWidget(self._sigma_lbl)
        lay.addWidget(HSep())

        lay.addWidget(make_label("SESSION STATS", 8, C_MUTED, mono=True))
        sg_w = QWidget(); sg = QGridLayout(sg_w)
        sg.setContentsMargins(0,0,0,0); sg.setSpacing(6)

        def stat_box(val, lbl, color=C_WHITE):
            box = QWidget()
            qs(box, f"background:{C_PANEL2}; border:0.5px solid {C_BORDER}; border-radius:6px;")
            bl = QVBoxLayout(box); bl.setContentsMargins(10,8,10,8); bl.setSpacing(2)
            v = make_label(val, 18, color, bold=True)
            l = make_label(lbl, 8, C_MUTED, mono=True)
            bl.addWidget(v); bl.addWidget(l)
            return box, v

        b1, self._stat_total  = stat_box("0", "TOTAL EVENTS")
        b2, self._stat_alarms = stat_box("0", "ALARMS",         C_ACCENT)
        b3, self._stat_zones  = stat_box("0", "ZONES")
        b4, self._stat_spoofs = stat_box("0", "SPOOFS BLOCKED",  C_SAFE)
        sg.addWidget(b1,0,0); sg.addWidget(b2,0,1)
        sg.addWidget(b3,1,0); sg.addWidget(b4,1,1)
        lay.addWidget(sg_w)
        lay.addWidget(HSep())

        lay.addWidget(make_label("ACTIVE ZONES", 8, C_MUTED, mono=True))
        self._zone_scroll = QWidget()
        self._zone_layout = QVBoxLayout(self._zone_scroll)
        self._zone_layout.setContentsMargins(0,0,0,0); self._zone_layout.setSpacing(5)
        self._zone_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(self._zone_scroll); scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        qs(scroll, "background:transparent; border:none;")
        lay.addWidget(scroll, stretch=1)
        return w

    def _make_statusbar(self):
        w = QWidget(); w.setFixedHeight(28)
        qs(w, f"background:{C_PANEL}; border-top:0.5px solid {C_BORDER};")
        lay = QHBoxLayout(w); lay.setContentsMargins(16,0,16,0)
        self._fps_lbl = make_label("-- FPS", 8, C_MUTED, mono=True)
        info = make_label(
            "model: best14k.pt  ·  conf=0.42  ·  YOLOv8m  ·  edge-local  ·  no cloud",
            8, C_MUTED, mono=True)
        edge = make_label("● EDGE-LOCAL", 8, C_SAFE, mono=True)
        lay.addWidget(self._fps_lbl); lay.addStretch()
        lay.addWidget(info); lay.addStretch(); lay.addWidget(edge)
        return w

    def _start_clock(self):
        t = QTimer(); t.timeout.connect(self._tick); t.start(1000)
        self._clock_timer = t

    def _tick(self):
        self._clock_lbl.setText(datetime.now().strftime("%H:%M:%S"))
        e = int(time.time() - self._start_time)
        self._uptime_lbl.setText(
            f"UPTIME {e//3600:02d}:{(e%3600)//60:02d}:{e%60:02d}")

    def _start_inference(self):
        self._thread = InferenceThread()
        self._thread.frame_ready.connect(self._on_frame)
        self._thread.stats_update.connect(self._on_stats)
        self._thread.start()

    def _on_frame(self, frame, zones):
        h, w, ch = frame.shape
        img    = QImage(frame.data, w, h, ch*w, QImage.Format.Format_BGR888)
        pix    = QPixmap.fromImage(img)
        scaled = pix.scaled(self._video_label.size(),
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self._video_label.setPixmap(scaled)

        max_threat, max_status, max_sigma = 0, "", 0.0
        for z in zones.values():
            if z['threat_score'] > max_threat:
                max_threat = z['threat_score']
                max_status = z['status']
                max_sigma  = (float(np.std(z['intensities']))
                              if len(z['intensities']) > 1 else 0.0)

        self._gauge.set_value(max_threat)
        self._sparkline.push(max_sigma)
        self._sigma_lbl.setText(f"σ = {max_sigma:.2f}")

        is_alarm = "ALARM" in max_status
        if is_alarm:
            color, short = C_ACCENT, "FIRE CONFIRMED"
        elif "SPOOF" in max_status:
            color, short = C_SAFE, "SPOOF REJECTED"
        elif max_status in ("Checking...", "Measuring IVA..."):
            color, short = C_AMBER, "ANALYSING..."
        else:
            color, short = C_MUTED, "MONITORING"

        self._status_badge.setText(short)
        qs(self._status_badge,
           f"color:{color}; background:{color}22; border:1px solid {color}44;"
           f"border-radius:3px; padding:2px 12px; letter-spacing:1px;")
        qs(self._status_dot,  f"color:{color}; background:transparent;")
        qs(self._status_text, f"color:{color}; background:transparent;")

        if is_alarm:
            self._status_text.setText("ALARM ACTIVE")
            self._alarm_banner.show()
        else:
            self._status_text.setText("SYSTEM ARMED")
            self._alarm_banner.hide()

        for zid in list(self._zone_rows):
            if zid not in zones:
                row = self._zone_rows.pop(zid)
                self._zone_layout.removeWidget(row)
                row.deleteLater()

        for zid, z in zones.items():
            if zid not in self._zone_rows:
                row = ZoneRow(zid)
                self._zone_rows[zid] = row
                self._zone_layout.insertWidget(self._zone_layout.count()-1, row)
            sigma = float(np.std(z['intensities'])) if len(z['intensities']) > 1 else 0.0
            self._zone_rows[zid].update_zone(z['threat_score'], sigma, z['status'])

    def _on_stats(self, total, alarms, spoofs, fps):
        self._stat_total.setText(str(total))
        self._stat_alarms.setText(str(alarms))
        self._stat_zones.setText(str(len(self._zone_rows)))
        self._stat_spoofs.setText(str(spoofs))
        self._fps_lbl.setText(f"{fps} FPS")

    def closeEvent(self, e):
        self._thread.stop()
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.showMaximized()
    sys.exit(app.exec())