"""Opt-in, per-session settling delays. No frame data, titles, paths or command text."""
from __future__ import annotations

import threading
import time
from .windows_app_profiles import resolve_profile


class SessionTiming:
    """Adjust only the earliest next requested capture, never relax click guard thresholds."""
    def __init__(self, record):
        self.profiles = record['apps']
        self.lock = threading.Lock()
        self.rows = {}
        self.history = []
        self.version = 1
        self.until = 0.
        self.last_click = None
        self.enabled = True

    def observe(self, app, *, sent, changed=False, now=None):
        profile = resolve_profile(app, self.profiles)
        now = time.monotonic() if now is None else now
        with self.lock:
            if not self.enabled:
                return
            row = self.rows.setdefault(profile['id'], dict(name=profile['name'], delay=profile['settle_ms'],
                sent=0, blocked=0, changed=0, confirmed_miss=0, window=0, unstable=0, captures=0, total_ms=0.))
            row['sent' if sent else 'blocked'] += 1
            row['changed'] += int(changed)
            if sent:
                self.last_click = (profile['id'], now)
                self.until = now + row['delay']/1000
            if sent or changed:
                row['window'] += 1
                row['unstable'] += int(changed)
            if row['window'] >= 10:
                if row['unstable'] >= 3 and row['delay'] < 450:
                    self.history.append((profile['id'], row['delay']))
                    self.history = self.history[-8:]
                    row['delay'] = min(450, row['delay']+50)
                    self.version += 1
                row['window'] = row['unstable'] = 0

    def confirm_miss(self):
        with self.lock:
            if not self.enabled or not self.last_click or time.monotonic()-self.last_click[1] > 120:
                return False
            self.rows[self.last_click[0]]['confirmed_miss'] += 1
            self.last_click = None
            return True

    def remaining(self):
        with self.lock:
            return max(0., min(.45, self.until-time.monotonic())) if self.enabled else 0.

    def capture(self, elapsed_ms):
        with self.lock:
            if self.enabled and self.last_click and time.monotonic()-self.last_click[1] < 2:
                row = self.rows[self.last_click[0]]
                row['captures'] += 1
                row['total_ms'] += elapsed_ms

    def rollback(self):
        with self.lock:
            if not self.history:
                return False
            key, delay = self.history.pop()
            self.rows[key].update(delay=delay, window=0, unstable=0)
            self.version -= 1
            self.until = 0.
            return True

    def disable(self):
        with self.lock:
            self.enabled = False
            self.rows.clear()
            self.history.clear()
            self.last_click = None
            self.until = 0.

    def details(self):
        with self.lock:
            if not self.enabled:
                return ['Đã tắt thời gian chờ thích nghi trong phiên này.']
            lines = [f'Thời gian chờ trong phiên · v{self.version} · xóa khi thoát Mini.',
                     'Lệnh đã gửi không đồng nghĩa bấm đúng. Chỉ tăng chờ khi vùng đích biến động ≥3/10 lần, tối đa 450 ms. Có thể chậm hơn do dừng nhầm.']
            for row in self.rows.values():
                lines.append('{name}: đã gửi {sent} · chặn {blocked} · vùng đổi {changed} · xác nhận sai {confirmed_miss} · chờ ≥ {delay} ms'.format(**row))
                if row['captures']:
                    lines.append(f"Ảnh mới trong 2 giây sau thao tác: {row['captures']} · chụp TB {row['total_ms']/row['captures']:.1f} ms")
            return lines


def from_record(record):
    if (isinstance(record, dict) and record.get('adaptive') is True
            and record.get('level') in ('standard','advanced') and isinstance(record.get('apps'), dict)):
        return SessionTiming(record)
    return None
