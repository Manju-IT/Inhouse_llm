"""PersonalOS Desktop Companion.

A small local UI for approved foreground handoffs. No general command
execution, simulated keyboard shortcuts, privilege escalation, or background
focus stealing. A native button click is required for each focus request.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BUILD = "phase12-composed-mail-20261218"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalClient:
    def __init__(self, base: str):
        parsed = urllib.parse.urlsplit(base)
        if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or parsed.port is None):
            raise ValueError("Use http://127.0.0.1:<backend-port> only.")
        self.base = base.rstrip("/") + "/api/v1"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.token = None

    def get(self, path, auth=False):
        headers = {"Accept": "application/json", "Cache-Control": "no-cache"}
        if auth:
            headers["X-PersonalOS-Token"] = self.token or ""
        req = urllib.request.Request(self.base + path, headers=headers)
        with self.opener.open(req, timeout=2.0) as response:
            return json.loads(response.read(65536))

    def status(self):
        if self.token is None:
            health = self.get("/health")
            if health.get("agent_build") != BUILD:
                raise ValueError("Wrong backend version. Start the Phase 12 backend.")
            self.token = self.get("/session")["token"]
        try:
            value = self.get("/desktop/focus", auth=True)
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                self.token = None
            raise
        if value.get("protocol") != 1:
            raise ValueError("Incompatible desktop companion protocol.")
        return value


def native_activate(request):
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    for name in ("IsWindow", "IsWindowVisible", "IsIconic", "SetForegroundWindow"):
        fn = getattr(user, name)
        fn.argtypes = (wintypes.HWND,)
        fn.restype = wintypes.BOOL
    user.ShowWindowAsync.argtypes = (wintypes.HWND, ctypes.c_int)
    user.ShowWindowAsync.restype = wintypes.BOOL
    user.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user.GetWindowTextLengthW.restype = ctypes.c_int
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowTextW.restype = ctypes.c_int

    def pid(hwnd):
        result = wintypes.DWORD()
        if hwnd:
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(result))
        return result.value

    hwnd = int(request["handle"])
    if pid(user.GetForegroundWindow()) != os.getpid():
        return "Click the companion in the foreground, then try again."
    if not user.IsWindow(hwnd) or not user.IsWindowVisible(hwnd) or pid(hwnd) != request["process_id"]:
        return "The requested window changed. Select it manually if appropriate."
    length = user.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(min(32768, length + 1))
    user.GetWindowTextW(hwnd, buffer, len(buffer))
    if buffer.value != request["title"]:
        return "Window title changed. No activation sent."
    if user.IsIconic(hwnd):
        user.ShowWindowAsync(hwnd, 9)  # normal SW_RESTORE; nonblocking
    user.SetForegroundWindow(hwnd)
    return "Focus requested. The backend will verify it. If refused, select the app on the taskbar."


def run(base):
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title("PersonalOS Desktop Companion")
    root.geometry("470x260")
    root.minsize(420, 240)
    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Desktop Companion", font=("Segoe UI", 15, "bold")).pack(anchor="w")
    status = tk.StringVar(value="Connecting to PersonalOS...")
    target = tk.StringVar(value="")
    message = tk.StringVar(value="Keep this window available while using Agent mode.")
    ttk.Label(frame, textvariable=status, wraplength=430).pack(anchor="w", pady=(10, 4))
    ttk.Label(frame, textvariable=target, wraplength=430, font=("Segoe UI", 11, "bold")).pack(anchor="w")
    updates = queue.Queue(maxsize=1)
    jobs = queue.Queue(maxsize=1)
    checked = queue.Queue(maxsize=1)
    stop = threading.Event()
    client = LocalClient(base)
    latest = None
    verifying = False

    def replace(q, value):
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(value)
        except queue.Full:
            pass

    def worker():
        while not stop.is_set():
            try:
                wanted = jobs.get(timeout=.5)
            except queue.Empty:
                wanted = None
            try:
                value = client.status()
                stamp = time.monotonic()
                replace(updates, (value, stamp))
                if wanted:
                    req = value.get("request")
                    replace(checked, (wanted, req, stamp))
            except Exception as exc:
                replace(updates, (str(exc), time.monotonic()))
                if wanted:
                    replace(checked, (wanted, None, time.monotonic()))

    def click():
        nonlocal verifying
        if latest is None or verifying:
            return
        request, stamp = latest
        if time.monotonic() - stamp > 1.5 or request["remaining_seconds"] <= time.monotonic()-stamp:
            message.set("Request expired or stale; wait for an updated status.")
            return
        verifying = True
        button.configure(state="disabled")
        message.set("Rechecking the same request before activating...")
        replace(jobs, request["request_id"])

    button = ttk.Button(frame, text="Activate requested window", command=click, state="disabled")
    button.pack(anchor="w", pady=(14, 8))
    ttk.Label(frame, textvariable=message, wraplength=430).pack(anchor="w")

    def pump():
        nonlocal latest, verifying
        try:
            value, stamp = updates.get_nowait()
            if isinstance(value, str):
                status.set("Backend unavailable: " + value[:150])
                target.set("")
                latest = None
            elif value.get("emergency_stop"):
                status.set("Emergency stop active — actions blocked")
                target.set("")
                latest = None
            elif not value.get("available"):
                status.set("Desktop handoff disabled")
                target.set("")
                latest = None
            elif not value.get("request"):
                status.set("Connected • No foreground handoff waiting")
                target.set("")
                latest = None
            else:
                req = value["request"]
                latest = (req, stamp)
                status.set(f"Waiting for foreground • {int(req['remaining_seconds'])}s remaining")
                target.set(req["title"][:240])
        except queue.Empty:
            pass
        try:
            wanted, req, stamp = checked.get_nowait()
            verifying = False
            if (req and latest and req["request_id"] == wanted == latest[0]["request_id"]
                    and time.monotonic()-stamp < 1.0
                    and req["remaining_seconds"] > time.monotonic()-stamp):
                try:
                    message.set(native_activate(req))
                except Exception as exc:
                    message.set("Native focus request failed: " + str(exc)[:140])
            else:
                message.set("The original request ended or changed. No activation sent.")
        except queue.Empty:
            pass
        fresh = bool(latest and time.monotonic()-latest[1] < 1.5
                     and latest[0]["remaining_seconds"] > time.monotonic()-latest[1])
        button.configure(state="normal" if fresh and not verifying else "disabled")
        root.after(100, pump)

    def close():
        stop.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    threading.Thread(target=worker, daemon=True).start()
    root.after(100, pump)
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The native companion is for Windows.")
    run(args.base_url)
