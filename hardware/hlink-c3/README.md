# hlink-c3: an ESP32-C3 board for the Hitachi CN7 (H-Link) port

A small 2-layer, 0.8 mm board that plugs into the CN7 H-Link connector of a Hitachi
indoor unit and runs ESPHome with the `hlink_ac` component. It replaces the dev board,
step-down module and level shifter of the wiring diagram in the main README with one board
that JLCPCB can build and assemble.

**Status: v0.1, not built or tested yet.** Treat it as a design to review, not a proven board.

## What is on the board

| Block | Parts | Notes |
|---|---|---|
| MCU | ESP32-C3-MINI-1-N4 (U1) | 4 MB flash, PCB antenna at the board end, no copper under it |
| Power in | CN7 pin 1 (12 V) or USB-C (5 V), diode-OR through two B5819W (D1, D2) | Either source alone runs the board; both at once is fine |
| 3.3 V | TPS62933 buck (U2) | Runs from 3.8 V up, so 5 V on CN7 pin 1 is enough while flashing |
| 5 V | 78L05 (U3) | Only feeds the 5 V side of the level shifters |
| Level shifting | 2 × BSS138 (Q1, Q2) with 10 kΩ pull-ups | Non-inverting, so the ROM bootloader can flash through CN7 |
| Connectors | JST PA 6-pin SMT right-angle SM06B-PASS-TBT (J1); USB-C formed by the board edge (J2), no part fitted | J1 faces out of the board edge, so the CN7 cable leaves flat. J2 is copper pads on a tongue cut into the board edge: a USB-C cable plugs straight onto it |
| Controls | BOOT (SW1, GPIO9), RST (SW2, EN), red LED (D3, GPIO10) | |

ESP32-C3 pins used:

| GPIO | Use |
|---|---|
| GPIO21 (U0TXD) | H-Link TX, to CN7 pin 2 through Q1 |
| GPIO20 (U0RXD) | H-Link RX, from CN7 pin 4 through Q2 |
| GPIO18 / GPIO19 | USB D- / D+ (native USB Serial/JTAG) |
| GPIO9 | BOOT button, 10 kΩ pull-up |
| GPIO10 | Status LED, active high |
| GPIO2, GPIO8 | Strapping pins, 10 kΩ pull-ups, otherwise free |

## CN7 pinout and cable

The board's J1 has the same pin order as CN7, so the cable is a straight 1:1 JST PA 6-pin
cable: two PAP-06V-S housings with SPHD crimp contacts.

| Pin | CN7 (aircon) | hlink-c3 |
|---|---|---|
| 1 | 12 V out | Power in |
| 2 | AC RX | Our TX (GPIO21, `HL_TX_5V`) |
| 3 | not used | Not connected |
| 4 | AC TX | Our RX (GPIO20, `HL_RX_5V`) |
| 5 | GND | GND |
| 6 | Control line | GND through JP1 |

Signal names on the board are from the ESP's side: `HL_TX` is what the ESP sends, which
the aircon receives on its RX pin.

The back of the board carries the CN7 pin legend.

**JP1** (back side) is a solder jumper, bridged at the factory, that ties CN7 pin 6 to GND.
The main README notes that this pin must be grounded. Cut the bridge only if your unit needs
pin 6 left open.

**Disconnect the aircon from the mains before plugging or unplugging anything on CN7.**

## Flashing

Flash once by cable. After that, ESPHome updates over Wi-Fi.

### Over USB-C (easiest on the bench)

J2 has no connector: the board itself is the tongue of a USB-C socket. Push the cable's
USB-C plug straight onto the slotted tab at the board edge, either way up. A C-to-C cable
from a laptop works (5.1 kΩ on CC1 and CC2), as does an A-to-C cable.

1. Hold BOOT, plug in the USB-C cable (or keep BOOT held and tap RST), release BOOT.
2. The ESP32-C3 shows up as a USB Serial/JTAG device. Flash with the ESPHome dashboard,
   web.esphome.io, or `esptool`.

The tongue is 0.8 mm FR-4 and has no latch notches: plug and unplug in a straight line,
don't lever the cable sideways, and don't hang the board from it. It is meant for the first
flash and for recovery, not for everyday use.

### Over CN7 (no USB needed)

Use a **5 V** USB-serial adapter and a JST PA plug:

| Adapter | CN7 pin |
|---|---|
| 5 V | 1 |
| TX | 4 (our RX) |
| RX | 2 (our TX) |
| GND | 5 |

Hold BOOT, tap RST, release BOOT, then flash at 115200 baud. The adapter powers the board
through pin 1. From 5 V the 78L05 cannot make a full 5 V rail (it gives about 3 V), but
the level shifters still work: the adapter's own TX line drives pin 4 to 5 V.

## ESPHome configuration

The main README's example, with this board's pins:

```yml
esp32:
  board: esp32-c3-devkitm-1
  framework:
    type: esp-idf

logger:
  hardware_uart: USB_SERIAL_JTAG # keep UART0 for H-Link

uart:
  id: hitachi_bus
  tx_pin: GPIO21
  rx_pin: GPIO20
  baud_rate: 9600
  parity: ODD

status_led:
  pin: GPIO10
```

Then add `external_components` and the `climate` / `sensor` / `switch` entries as shown in
the main README.

### Boot messages on UART0

At every reset the ESP32-C3's ROM prints a few lines on UART0, which is the H-Link line.
H-Link frames carry a checksum, so the aircon will most likely ignore them. If it does not,
the ROM output can be switched off with the `UART_PRINT_CONTROL` eFuse. GPIO8 is pulled
high on this board, so a value of 1 (print only when GPIO8 is low at reset) silences it in
normal use. **eFuses can only be burned once.** Check `espefuse.py summary` first.

## Making the board

Built for JLCPCB: 2 layers, **0.8 mm**, top-side SMT assembly only: there is no through-hole
part. Every part has an LCSC number in the schematic (`LCSC` field). JP1 and J2 are excluded
from the BOM and placement files.

J2 sets two of the order options:

- **Thickness 0.8 mm.** The plug's contacts are made for the 0.7 mm tongue of a real socket.
  JLCPCB's 0.8 mm is ±0.1 mm, a snug fit; 0.6 mm boards lose contact when the cable tilts.
  A 1.6 mm board does not fit at all.
- **Surface finish HASL, not OSP.** J2's pads never get solder, so under OSP they would be
  bare copper that oxidises. HASL leaves solder on them. Lead-free HASL keeps the board RoHS;
  leaded HASL is the cheapest option and fine for your own boards. ENIG would be best for the
  contacts but costs more.

J2's footprint (`hlink:USB_C_PCB_Edge_USB2_0.8mm`) draws its own cut-out on Edge.Cuts: two
1.0 mm slots (JLCPCB's minimum non-plated slot) and a tongue whose tip sits 1.75 mm inside
the board edge. Its origin is on the board edge at the centre of the opening, and the board
outline must meet the footprint's Edge.Cuts at (0, ±4.745 mm). The contact layout follows
[AnasMalas/pcb-edge-usb-c](https://github.com/AnasMalas/pcb-edge-usb-c) (CC0-1.0), with
wider slots and no latch notches so that JLCPCB's 1.0 mm cutter can make it. Keep vias and
copper pour off the tongue; only the tracks to its pads cross it. A rule area keeps the pour
off it.

`hlink-c3.kicad_dru` holds two DRC rules that apply to J2 only. The tongue's solder mask is
open across the contacts, so mask bridges are allowed there. Its corner GND pads are allowed
0.3 mm to the milled edge instead of the board's 0.5 mm; JLCPCB's routed-edge minimum is
0.2 mm.

The fab files (Gerbers, drill, BOM, CPL) are produced from the KiCad project with
Copperpour's `export_manufacturing_package` for `jlcpcb`, with BOM columns
`Comment,Designator,Footprint,LCSC Part #`.

Before ordering:

- In JLCPCB's Component Placements preview, check the orientation of J1, U1–U3, Q1, Q2,
  D1–D3, SW1 and SW2. The CPL keeps KiCad's rotations, and JLCPCB's part models do not always
  agree with them (SOT-23 and SOT-23-6 parts often need 180°). For J1, the opening must face
  the board edge.

## Files

| File | What |
|---|---|
| `hlink-c3.kicad_pro`, `.kicad_sch`, `.kicad_pcb` | KiCad 10 project |
| `hlink-c3.kicad_dru` | Custom DRC rules for the USB-C tongue (J2) |
| `hlink.kicad_sym`, `hlink.pretty/` | Project symbols and footprints (ESP32-C3-MINI-1, JST PA from EasyEDA/LCSC) |
| `3dmodels/` | STEP models for the project footprints and the switches |
