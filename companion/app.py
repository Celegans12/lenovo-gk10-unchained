"""GK10 Companion — native, explicit-action desktop utility."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import traceback


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Use simulated devices only")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--smoke-test", action="store_true", help="Construct the UI withdrawn, with demo service only")
    parser.add_argument("--read-once", action="store_true", help="One read-only live Bluetooth integration check, without GUI")
    parser.add_argument("--bt-mode-confirmed", action="store_true")
    parser.add_argument("--usb-unplugged-confirmed", action="store_true")
    args = parser.parse_args(argv)

    from service import CompanionService
    if args.read_once:
        if args.demo or args.smoke_test:
            parser.error("--read-once is a live read and cannot be combined with demo/smoke mode")
        if not (args.bt_mode_confirmed and args.usb_unplugged_confirmed):
            parser.error("--read-once requires both physical-state confirmations")
        service = CompanionService(data_dir=args.data_dir)
        record = service.read_bluetooth(True, True)
        print(json.dumps(record, indent=2))
        return 0 if record.get("ok") is True else 2

    import tkinter as tk
    from gui import CompanionApp
    root = tk.Tk()
    if args.smoke_test:
        root.withdraw()
    service = CompanionService(demo=args.demo or args.smoke_test, data_dir=args.data_dir)
    app = CompanionApp(root, service)
    if args.smoke_test:
        root.update_idletasks()
        root.update()
        def count(widget):
            return 1 + sum(count(child) for child in widget.winfo_children())
        print(json.dumps(dict(result="gui_constructed", demo=True, widgets=count(root),
                              window_title=root.title(), device_commands=0)))
        if hasattr(app, "shutdown"):
            app.shutdown()
        try:
            root.destroy()
        except tk.TclError:
            pass
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        report = traceback.format_exc()
        log_path = Path(__file__).resolve().parent / "startup-error.log"
        log_path.write_text(report, encoding="utf-8")
        if sys.stderr is not None:
            print(report, file=sys.stderr)
        try:
            from tkinter import messagebox
            messagebox.showerror("GK10 Companion", f"The app could not start. Details saved to:\n{log_path}\n\n{report.splitlines()[-1]}")
        except Exception:
            pass
        raise SystemExit(1)
