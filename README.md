X10 Shack Timer
================

A Windows replacement for the X10 MT14A mini timer. The schedule stays on
the shack PC, where it can be read, changed, and logged. On and Off are two
separate events. The program does not beep like the MT14A alarm clock.

The PC clock is the timer. Set Windows time, or turn on Windows internet
time. Closing the timer window stops the schedule.


Where each part runs
--------------------

The radio stick and the schedule stay on the mini PC. This laptop is only
the status window.

  Mini PC     Start X10 Timer.bat. Leave that window open. It sends the
              schedule, the manual buttons, the status-window commands, and
              the phone commands. Check "Start the timer when Windows logs
              on" if it should come back after a reboot. The PC is asked not
              to sleep while the window is open. The monitor can still turn
              off.

  This laptop X10 Timer Status.bat. Open it when you want the lamp and the
              On and Off buttons. It reads the mini PC schedule over the
              home network and writes commands into that timer's queue.
              This laptop can be off the rest of the time.

  Phone       The timer window also starts the phone page. The page asks
              for the code stored in
              %APPDATA%\X10ShackTimer\phone-token.txt on the mini PC.
              A public https address is printed in the timer log and saved
              in phone-link.txt in that same folder. That address changes
              every time the timer window starts. A short name has to be
              pointed at the new address or the phone will not answer.


The stick and the RR501
-----------------------

This shack uses a CM19A USB radio stick. It does not put a signal on the
power line. An RR501 on the same house code hears the radio and repeats the
command onto the wiring.

  Plug the CM19A into a USB 2 port, on a short extension away from the PC.
  Set the RR501 house wheel to the same letter as the modules. Here that
  letter is A, and the Christmas lights are A1.
  Keep the RR501 close enough to the stick that both On and Off work.
  Use one RR501 for house A. A second RR501 on A sends a second copy of
  every command, and the two copies collide.
  The RR501 outlet itself answers unit 1 and unit 9.

Windows needs the WinUSB driver for USB id 0BC7 / 0002. The driver folder
has that installer. Do not install UsbDk.

An HR12A PalmPad is a separate radio. Its house wheel is under the battery
cover and must be on A. It takes one 12-volt A23 battery. Press 1 ON next
to the RR501 and listen for the relay. If the timer works and the remote
does not click there, the remote's wheel, battery, or transmitter is the
problem.


Schedule
--------

Daily runs on the days you check. Once sends the next time it is due, then
turns itself off. Security picks a minute inside the window you set and
keeps that minute if the program is restarted the same day.

Sunrise and sunset need the shack latitude and longitude on Setup. North
and east are positive. A US longitude is negative.

If the PC is busy or rebooting, an event still goes out inside the late
window (3 minutes unless you change it). It will not fire an hour late
because the PC was off.

The lamp on the timer, the status window, and the phone is the last command
this timer successfully sent. The modules do not report their state.

The schedule file is %APPDATA%\X10ShackTimer\schedule.json. The log is
schedule.log beside it.


Other interfaces
----------------

Setup can also use a CM12U or CM11A on a COM port, or a CM17A Firecracker.
A CM11A needs an FTDI USB-to-serial adapter if the PC has no serial jack.
Skip cheap Prolific clones. A CM17A, like the CM19A, needs an RR501 or
TM751. 310 MHz is a rough neighbor for a ham transmitter.


House wiring
------------

X10 rides a 120 kHz signal on the AC line. A linear amplifier on the same
circuit can drown it, and the amplifier's power supply can absorb it.

  Plug the RR501 on a different outlet from the rig if modules miss commands.
  Put an X10 filter toward the transmitter.
  Modules on the other leg of the 240 V panel need a phase coupler.
  Extra sends on Setup repeats each command. Start with 1. The CM19A path
  waits between repeats so a second copy does not cancel Off.


Run it
------

Install Python 3 from https://www.python.org/downloads/ and check
"Add python.exe to PATH". Copy this whole folder, including vendor.
No internet install is required after that.

  Mini PC      Double-click Start X10 Timer.bat.
               On Setup choose CM19A and click Apply and connect.
  This laptop  Double-click X10 Timer Status.bat.
               The status window looks for the mini PC schedule folder.
  Phone        Leave the mini PC timer window open. Use the https address
               from that session's log.

A second start while the timer is already open does nothing. Close the
first window before starting it again.
