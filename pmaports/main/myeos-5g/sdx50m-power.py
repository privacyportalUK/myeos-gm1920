#!/usr/bin/python3
"""Power the SDX50M 5G modem on or off with its control lines. Run as root on
the phone, on a kernel whose device tree leaves these lines unclaimed.

    sdx50m-power.py on
    sdx50m-power.py off
    sdx50m-power.py dump

"on" is the sequence of Android's esoc driver (mdm4x_do_first_power_on with
the sdx50m soft reset): both AP-to-modem lines low, the power-on line low for
150 ms and released, 150 ms later the status line high. The lines keep their
level after this program ends.

"dump" is what the same driver does to collect a crashed modem's memory
(ESOC_PREPARE_DEBUG, then ESOC_EXE_DEBUG): the phone's fatal-error line to
the modem goes high, and two seconds later the modem is restarted with the
power-on line, without losing power. Its loader then offers a memory dump
instead of asking for firmware. "off" or "on" puts the fatal-error line back.

    PM8150L GPIO 9   power-on / soft reset (low = held in reset)
    TLMM 135         AP to modem: status
    TLMM 141         AP to modem: fatal error
    TLMM 142         modem to AP: status (high once its firmware runs)
    TLMM 53          modem to AP: fatal error
"""
import os
import subprocess
import sys
import time


def chip(match):
    for name in sorted(os.listdir("/sys/bus/gpio/devices")):
        if match in os.path.realpath("/sys/bus/gpio/devices/" + name):
            return name
    sys.exit("no GPIO chip matching " + match)


def hold(chip_name, lines):
    return subprocess.Popen(["gpioset", "-i", "-c", chip_name] + lines, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, text=True)


def tell(proc, command):
    proc.stdin.write(command + "\n")
    proc.stdin.flush()


def main():
    pmic, tlmm = chip("pmic@4"), chip("3100000.pinctrl")
    if sys.argv[1] == "on":
        ap = hold(tlmm, ["135=0", "141=0"])
        time.sleep(0.05)
        pon = hold(pmic, ["8=0"])
        time.sleep(0.15)
        tell(pon, "set 8=1")
        time.sleep(0.15)
        tell(ap, "set 135=1")
        time.sleep(0.2)
        print("power-on sequence sent")
    elif sys.argv[1] == "dump":
        ap = hold(tlmm, ["135=1", "141=1"])
        time.sleep(2.0)
        pon = hold(pmic, ["8=0"])
        time.sleep(0.15)
        tell(pon, "set 8=1")
        time.sleep(0.3)
        print("fatal error signalled to the modem, modem restarted")
    else:
        ap = hold(tlmm, ["135=0", "141=0"])
        pon = hold(pmic, ["8=0"])
        time.sleep(0.5)
        print("status low, modem held in reset")
    for proc in (ap, pon):
        tell(proc, "exit")
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
