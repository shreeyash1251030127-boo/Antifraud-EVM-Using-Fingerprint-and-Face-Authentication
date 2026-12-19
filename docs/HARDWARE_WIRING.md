# Hardware wiring and safety

**Unplug the USB cable before changing any wire.** Everything below was read from your photos and from supplier documentation. Items marked **CHECK** must be confirmed by you before power is applied. No wiring has been tested on real hardware by the author of this package.

## What the photos show

| Item | What is visible | Conclusion |
|---|---|---|
| R307S sensor | Board silkscreen reads **R307S**. A 6-pin white connector has **"1"** printed at the left end and **"6"** at the right end. A separate 4-pad "3.3V USB" area is also present. | 6-pin UART connector. The 4-pad USB area is **not used**. |
| Sensor cable | 6 thin wires (blue, green, red, yellow, white and one dark wire are visible) ending in a plug. | **Do not trust wire colours.** Colours differ between suppliers. |

## Sensor connector (R307S, 6 pins) — CHECK before power

Pin numbering follows the "1 … 6" marking on the sensor board. Supplier documents for the R307S list this order:

| Pin | Name | Connect to | Voltage / note |
|---|---|---|---|
| 1 | VCC | Arduino **5 V** | R307S is usually specified for roughly 3.6–6 V. **CHECK your supplier's datasheet.** If it says 3.3 V only, use the Uno's 3.3 V pin instead. |
| 2 | GND | Arduino **GND** | |
| 3 | TXD (sensor output) | Arduino **D2** | 3.3 V logic; a 5 V Uno reads it correctly. |
| 4 | RXD (sensor input) | Arduino **D3** through a divider | 3.3 V logic. Use 1 kΩ from D3 to the sensor RXD pin and 2 kΩ from that pin to GND. |
| 5 | Touch signal | leave unconnected | not used |
| 6 | Touch power (3.3 V) | leave unconnected | not used |

### How to verify without guessing (5 minutes, multimeter on continuity)
1. Hold the sensor so you can read the "1" and "6" marks. Pin 1 is on the "1" side.
2. Touch one probe to the metal of connector pin 1 (or the plug contact) and the other to each wire end until the meter beeps. Write down which wire colour reaches pin 1, 2, 3, 4.
3. If the cable plug is a different orientation from the board socket, trust the **board marking**, not the colours.
4. Re-check against the datasheet your seller provided. If anything disagrees with the table above, follow the datasheet and tell your guide.
5. Wrong power polarity can destroy the sensor. Double-check VCC and GND twice before plugging in USB.

## Complete pin summary

| Uno pin | Goes to |
|---|---|
| 5 V | Sensor VCC (pin 1) (see CHECK above) |
| GND | Sensor GND (pin 2) |
| D2 | Sensor TXD (pin 3) |
| D3 | divider → Sensor RXD (pin 4) |
| D0, D1 | **nothing** (used by the USB serial link) |
| USB | Laptop |

## Why the serial port needs care
The Uno has **one hardware serial port** (D0/D1), and it is shared with the USB cable. The firmware therefore talks to the PC on the hardware port and to the sensor on **SoftwareSerial D2/D3**. Rules:
* Never wire anything to D0/D1, and unplug it while uploading a sketch.
* Only **one program** may open the COM port. Close the Arduino IDE **Serial Monitor** (and Serial Plotter) before starting Smart EVM. Close Smart EVM before uploading a new sketch.
* SoftwareSerial at 57600 baud is usually reliable on the Uno but is the most likely place for flaky behaviour. If `STATUS` keeps reporting the sensor missing while wiring is right, keep wires short (< 20 cm) and re-check the divider.

## Power budget
USB provides about 500 mA. The sensor draws roughly 100–150 mA while scanning, so USB power is enough. Use a good USB cable and a laptop port, not an unpowered hub.
