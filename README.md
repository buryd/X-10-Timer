X10 Shack Timer
================

A Windows replacement for the X10 MT14A mini timer. The MT14A is hard to
program and the units fail. This program keeps the schedule on the shack PC,
where you can read it, change it, and see a log of what was sent. It does
the X10 on/off schedule and the manual buttons. It does not beep like the
MT14A alarm clock.

The PC does not put an X10 signal on the power line by itself. The MT14A had
that transmitter built in. You need one interface:

  CM12U   USB. Shows up as a COM port. Easiest on a mini PC with no serial jack.
  CM11A   Same protocol on a serial plug. Use an FTDI USB-to-serial adapter.
          Skip the cheapest Prolific clones; they drop RTS or the port.
  CM17A   Firecracker radio dongle. Also needs a TM751 or RR501 transceiver
          plugged into the house. 310 MHz is a rough neighbor for a ham
          transmitter. Use this only if you already own the kit.
  CM19A   USB radio stick. Choose CM19A on Setup. No COM port. It also needs
          a TM751 or RR501 on the house wiring. Windows needs the WinUSB
          driver for USB id 0BC7 / 0002.

Your existing lamp and appliance modules stay as they are. Set each module's
house and unit dials, then enter that same address here.


Run it on the mini PC
----------------------

1. Install Python 3 from https://www.python.org/downloads/
   On the first screen, check "Add python.exe to PATH".
   Use the 64-bit installer on a 64-bit PC, or the 32-bit one on an old
   Atom netbook. The installer matches the PC if you take the default.

2. Copy this whole folder to the mini PC, including the "vendor" folder.
   No internet is required on the shack machine after that.

3. Double-click "Start X10 Timer.bat".

4. Open Setup. Choose CM11A / CM12U, pick the COM port, click
   "Apply and connect". The status line should show the port.

5. Open Control and turn one known module ON. If it switches, the path
   is good. Then build the schedule.

Check "Start the timer when Windows logs on" if this PC should run the
schedule by itself after a reboot. Leave the program open. Closing it
stops the timers. It asks Windows not to sleep while it is open; the
monitor can still turn off.

Windows time is the clock. Set it, or turn on Windows internet time.
The MT14A clock drifted. This one does not, as long as Windows is right.


How an event works
------------------

An On and an Off are two events, the same as the mini timer.

  Daily      Repeats on the days you check. Weekdays and weekends are separate.
  Once       Sends the next time it comes due, then turns itself off.
  Security   Picks a different minute each day, inside plus or minus the
             window you set. The MT14A called this Security and kept the
             event inside the programmed hour; 30 minutes is that behavior.
             Restarting the program the same day does not roll a new minute.

Sunrise and sunset need the shack latitude and longitude on the Setup tab.
North and east are positive. A US longitude is negative. The time is good
to about a minute.

If the PC is busy or rebooting, an event still goes out up to the late
window (3 minutes unless you change it). It will not turn a light on an
hour late because the PC was off.

The schedule file is in %APPDATA%\X10ShackTimer\schedule.json. The log is
next to it.


Shack wiring
------------

X10 rides a 120 kHz signal on the AC line. A linear amplifier on the same
circuit can drown it, and the amplifier's power supply can absorb it.

  Plug the CM11A on a different outlet from the rig if modules miss commands.
  Put an X10 filter (XPPF or similar) toward the transmitter.
  If some modules are on the other leg of the 240 V panel, you need a
  phase coupler at the panel or a plug-in coupler.
  Extra sends on the Setup tab repeats each command. Start with 1.

The program clears old timer memory inside a CM11A when it sets the clock.
That stops an ActiveHome schedule left in the interface from firing as well
as this one. The PC is the timer. If the PC is shut down, nothing is sent.
