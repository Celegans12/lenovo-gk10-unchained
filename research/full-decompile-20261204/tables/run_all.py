"""Regenerate every table file in this directory from firmware/GK10-Lite-98-app.bin.
Offline only: nothing here talks to the keyboard. Usage: python run_all.py"""
import extract_keyboard
import extract_usb
import extract_ble
import extract_power
import extract_lighting
import extract_system

if __name__ == '__main__':
    for mod in (extract_keyboard, extract_usb, extract_ble, extract_power, extract_lighting, extract_system):
        print(mod.__name__)
        mod.main()
