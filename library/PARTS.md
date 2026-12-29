# Parts that worked

Status (2026-12-29): first collection on 2026-10-11, from the candle, rgb-spotlight, siebenuhr, the esphome dimmer
switch, the ESP32 HA protoboard, motion-sound and dodeca; the ESP32-S3 modules added on 2026-12-28; the parts proven by
the boards of December 2026, and the stock watch's levels, on 2026-12-29.

A part goes in the first section once it has been on a board that was built and worked. Parts that are in a design
but not built yet go in the second section, with the project that will prove them. The third holds parts that are only
watched. The stock resistors and capacitors live in `pcbkit/parts.py`.

**Alert below** is for the parts that are hard to replace, or whose stock runs out: `1000 / 20` means low under 1000
in stock at JLC, and out under 20, about what a small order takes. `–` means the part isn't watched: its stock is deep
or another part does its job. The daily stock watch takes its list from this column on the main branch (`pcbkit parts
--watch`), so a merged change here changes the watch. The tables hold no stock figures: `pcbkit parts` prints the ones
in konnect's parts cache, with the cache's date. Check with bomi before an order.

## Built and working

### Level shifting and LED data

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| SN74LVC1T45DBVR | C7843 | SOT-23-6 | – | one LED data line, 3.3 V to 5 V |
| SN74LVC1T45DCKR | C9382 | SC-70-6 | – | same part, smaller package |
| SN74AHCT1G125DBVR | C7484 | SOT-23-5 | – | buffer and repeater for long WS2812 chains |
| SN74AHCT1G125DCKR | C350557 | SC-70-5 | 1000 / 20 | LED data buffer in the smaller package (rgb-spotlight, clock digits) |
| 74HCT125D,653 | C5962 | SOIC-14 | – | four channels: SPI to 5 V devices, several LED lines |

- **SN74LVC1T45** (siebenuhr v2, dodeca v1.2 ×4, the dimmer switch, the HA protoboard): VCCA on 3.3 V, VCCB on the
  LED's 5 V, DIR tied to VCCA for A to B. Both ports go high-impedance when either supply is at 0 V, so an unpowered
  LED rail doesn't get fed through the data line. siebenuhr v3 adds 100 Ω in series and a 7 V ESD diode at the
  connector. The SOT-23-6 version costs a third of the SC-70-6 and has ten times the stock.
- **SN74AHCT1G125** (rgb-spotlight driver; dodeca v1.3's top pick, one per connector): runs on 5 V only, and its TTL
  input threshold (2.0 V) takes 3.3 V logic directly. The inputs tolerate 5.5 V and have no clamp to VCC, so nothing
  back-powers when the buffer's rail is off. Used as a repeater in panels with many WS2812s in series.
- **74HCT125** (HA protoboard SPI buffer with a 3.3/5 V jumper; the 74HCT125N in DIP on esp32-cyberclock): four
  buffers for the price of one package. HCT inputs clamp to VCC, so if the buffer's supply is off while the ESP32
  drives the inputs, the chip and its rail get powered through them. Use it with an always-on VCC, or use AHCT parts.

### LED drivers and switches

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| BCR421UFD-7 | C168950 | UDFN-6 2×2 | – | linear constant-current driver, white LEDs |
| BCR421UW6Q-7 | C154739 | SOT-26 | 1000 / 20 | linear constant-current driver, leaded, white LEDs (candle) |
| PAM2804AAB010 | C71463 | TSOT-25 | – | buck constant-current driver, UV LED |
| PAM2804AAB010(MS) | C20627214 | SOT-23-5 | 1000 / 20 | MSKSEMI's PAM2804, UV LED (candle) |
| WPN4020H4R7MT | C98363 | 4×4 mm | – | 4.7 µH inductor for the PAM2804 |
| AO3402 | C14385 | SOT-23 | – | low-side switch for small LEDs and PWM loads |
| B5819W SL | C8598 | SOD-123 | – | flyback diode, Basic part |
| TM5020A | C2980109 | SSOP-24 | 3000 / 50 | 16-channel constant-current sink for LED matrices (Orbitchron, message sign) |
| PT4115 | C347356 | SOT-89-5 | 2000 / 50 | buck constant-current driver, 3 W LEDs from 12 V (rgb-spotlight) |

- **BCR421** (ESP32 candle 1.4.0, the white COB LED channels): needs only the current-set resistor, and dims by PWM
  on EN. It is linear, so the difference between supply and LED forward voltage burns in the part; keep the supply
  close to the LED's Vf. Diodes rates it at 350 mA without an external transistor. The UDFN version is out of stock;
  the candle's top v1.6 uses the SOT-26 BCR421UW6Q, the same die. There it gives about 48 mA for a design value of
  50 mA, and at 4 kHz and 12 bits it lit the LED from the first step (2026-12-10).
- **PAM2804** (ESP32 candle, the 365 nm UV LED at about 300 mA): regulates 0.1 V across the sense resistor, so
  0.33 Ω gives 300 mA. PWM on EN. Runs from 2.5–6 V, so 5 V is fine. Use the 4.7 µH inductor: an earlier
  revision drove the white LEDs from PAM2804s with 2.2 µH, and the review of its heat problems found that too
  small for the 1.5 MHz switching. The candle's top v1.6 has MSKSEMI's version (C20627214), which drives the UV LED.
- **TM5020A** (Orbitchron's driver, six of them, and the message sign's modules, not built yet): each output sinks a
  constant current set by one resistor: 1 kΩ gives 17.7 mA, 1.2 kΩ 14.75 mA. It is characterised at 1.0 V across the
  output, so the LED rail has to be the LED's Vf plus at least that. The shortest pulse on /OE is 50 to 100 ns, which
  sets the smallest brightness step. Keep /OE high until firmware runs: Orbitchron drives it through an inverter with
  a pull-down on its input, because the ESP32-S3's GPIO13 goes low for about 60 µs at power-up.
- **PT4115** (rgb-spotlight driver v2.4, three of them): the switch is on the low side and the sense resistor on the
  high side, so the order is supply, sense resistor, LED, inductor, SW pin, with a Schottky from SW back to the supply.
  v1 had it wired as a high-side buck and never lit. 0.22 Ω gives 455 mA by design; the first lamp measured 455 mA red
  and 423 to 427 mA green and blue, with 68 µH, from 12 V. It needs 6 V or more.
- **AO3402 with B5819W** (ESP32 candle red LEDs at 35 mA each; the HA protoboard's PWM channels): a 4 A logic-level
  N-FET that switches fully from a 3.3 V GPIO, with a 100 Ω gate resistor and a 10 kΩ pull-down. The B5819W goes
  across inductive loads (motors, solenoids, LED strips on long cables). GOODWORK's AO3402 (C2938369) is a third of
  the price with more stock.

### Addressable and high-power LEDs

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| XL-2121RGBC-2812B | C5349957 | 2×2 mm | 5000 / 200 | WS2812B-type RGB LED (candle, 20 per board) |
| WS2816C-1313/4P | C42417612 | 1.3×1.3 mm | 15000 / 1500 | 16-bit RGB LED (ws2816-matrix, 256 per board) |
| WS2811 | C114581 | SOP-8 | 3000 / 50 | one addressable pixel for external drivers (rgb-spotlight) |
| XL-HD2525SURC-A4 | C49237857 | 2.5×2.5 mm | 500 / 20 | 3 W LED, red (rgb-spotlight) |
| XL-HD2525UGC-A4 | C49237859 | 2.5×2.5 mm | 500 / 20 | 3 W LED, green (rgb-spotlight) |
| XL-HD2525UBC-A4 | C49237860 | 2.5×2.5 mm | 500 / 20 | 3 W LED, blue (rgb-spotlight) |
| M3535N1UVS8U06-365nm | C2833503 | 3.5×3.5 mm | 500 / 20 | UV LED, 365 nm (candle) |
| GW JTLMS3.GM-G3G7 | C36216698 | 2835 | 500 / 20 | white LED, 2700 K, CRI 97 (candle, 2 per board) |

- **WS2816C-1313/4P** (ws2816-matrix's spiral v0.2): 16 bits a colour, at about a third of a WS2812B's current: 10.5 mA
  at full white, and 0.7 mA dark, so 256 dark LEDs still draw 0.18 A (datasheet). Its data input wants 0.7 × VDD, so it
  takes an SN74AHCT1G125 from a 3.3 V output. On the built board, light started at about code 2 of 65535.
- **WS2811** (rgb-spotlight driver v2.4): its outputs can take 120 µs to change, too slow for a plain 74HC04, so a
  Schmitt-trigger 74HC14 (C5605) sits between them and the LED drivers. ESPHome's built-in `WS2811` timing works.
- **XL-HD2525** (rgb-spotlight's LED board, on aluminium): run at about 455 mA of their 1 A. Pad 1 is the cathode, on
  the side away from the package's dot: say so in the order's remark.
- **M3535N1UVS8U06** (ESP32 candle): looks dark at low PWM because the eye hardly sees 365 nm; it was first visible at
  8 %. Its temperature in the closed housing hasn't been measured.
- **GW JTLMS3.GM** (ESP32 candle's top v1.6): rated 90 mA, run at about 48 mA. JLC had 5 of the 2700 K version on
  2026-12-27 and 15 of the 3000 K one (below), which fits the same pads.

### ESP32-S3 modules

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| ESP32-S3-MINI-1-N8 | C2913206 | LGA 15.4×20.5 | 1000 / 10 | Wi-Fi and BLE module, 8 MB flash, no PSRAM (Orbitchron, siebenuhr v3) |
| ESP32-S3-MINI-1-N4R2 | C3013941 | LGA 15.4×20.5 | 1000 / 10 | Wi-Fi and BLE module, 4 MB flash, 2 MB PSRAM (candle) |
| ESP32-S3-WROOM-1-N16R2 | C2913205 | SMD 18×25.5 | 1000 / 10 | Wi-Fi and BLE module, 16 MB flash, 2 MB quad PSRAM (pixel-prop, dimmer switch) |
| ESP32-S3-WROOM-1-N16R8 | C2913202 | SMD 18×25.5 | 1000 / 10 | Wi-Fi and BLE module, 16 MB flash, 8 MB octal PSRAM (esp32-s3-ha-node) |

- **ESP32-S3-MINI-1** (Orbitchron's driver and siebenuhr v3, the N8; ESP32 candle base, the N4R2): the smaller of the
  two, 15.4 × 20.5 × 2.4 mm. It is reflow only: all its pads are underneath, and the outer ones stop 0.3 mm inside the
  module's edge, so an iron can't reach them. The N8 and the N4R2 differ only in their memory. On the N4R2, IO26 goes
  to the PSRAM and isn't free. On Orbitchron's first driver, the N8's flash, Wi-Fi and native USB checked out.
- **ESP32-S3-WROOM-1** (pixel-prop, the N16R2; esp32-s3-ha-node, the N16R8): 18 × 25.5 × 3.1 mm. JLC reflowed both.
  Its 40 pads run to the edge with half-holes at 1.27 mm pitch, so an iron can reach them; hand-soldering one hasn't
  been tried here. On the ha-node, flash, PSRAM, Wi-Fi and native USB all checked out on the first board. The N16R2
  fell from 9k in stock to 994 between 2026-11-03 and 2026-12-29, with none left to order into the parts library.
- **Pick the PSRAM before the pins.** The R2 parts use quad SPI and leave IO35–37 free. Octal PSRAM (R8, R16V) takes
  IO35–37, and on the R16V IO47/48 run at 1.8 V. The R8 and R16V are rated to 65 °C ambient, the R2 to 85 °C;
  turning on PSRAM ECC raises them to 85 °C and costs 1/16 of the PSRAM.
- **The ground pad** needn't be soldered, though it helps the module shed heat. The ha-node's footprint has twelve open
  0.3 mm vias in it, where KiCad's has 0.2 mm ones, below JLC's standard 2-layer hole size. The order's remark has to
  say that the open vias are intended.
- Sizes, pins and ratings are from Espressif's datasheets (MINI-1 v1.7, WROOM-1 v1.8).

### Power for small ESP32 boards

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| LMR50410XDBVR | C2841056 | SOT-23-6 | – | 1 A buck, 4–36 V in, for the 5 V rail |
| SPX3819M5-L-3-3/TR | C9055 | SOT-23-5 | – | 500 mA LDO, 3.3 V for the ESP32 |
| TLV62569DBVR | C141836 | SOT-23-5 | – | 2 A buck, 2.5–5.5 V in, 3.3 V for the ESP32 or an LED rail |
| TPS5430DDAR | C9864 | SOIC-8-EP | – | 3 A buck from 7–36 V, Basic part |
| TPS62933DRLR | C3200405 | SOT-583 | 1000 / 20 | 3 A buck, 3.8–30 V in, for the 3.3 V rail (siebenuhr v3) |

- **LMR50410 and SPX3819** (ESP32 candle base): a small buck for 5 V and an LDO from it for 3.3 V. Fine for boards
  that drive a few LEDs. The LDO burns (5 − 3.3 V) × current, about 0.4 W at 250 mA in a SOT-23-5. The dimmer switch
  review found that too tight for its load and replaced the LDO with a 3.3 V buck. TECH PUBLIC's SPX3819 (C20617301)
  has four times MaxLinear's stock at a third of the price.
- **TLV62569** (esp32-s3-ha-node; Orbitchron's driver, one for 3.3 V and one for the LEDs' 3.6 V): a cheap 5 V to 3.3 V
  buck with deep stock. The datasheet tests it with 10 to 47 µF on the output, so keep the ceramics on its rail within
  that. TI asks for an inductor whose saturation current is 20 to 30 % above the peak.
- **TPS5430** (esp32-s3-ha-node, 9–20 V in, 5.1 V out): with only ceramics on the output it needs the external
  compensation of the datasheet's section 8.2.3. An overload takes the 5 V rail down, and logic on the same rail
  restarts with it, so start LED loads off and cap them. The first board runs on it; its tests under full load are
  still open.
- **TPS62933** (siebenuhr v3): makes 3.3 V straight from the 5 to 20 V input. EN takes 6 V at most, so it can't be tied
  to a higher VIN.

### High-current 5 V rail

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| TPS55288RPMR | C2864583 | VQFN-26 | 1000 / 20 | buck-boost LED rail with I2C control (siebenuhr v3) |
| TPS259470ARPWR | C3662799 | QFN-10 2×2 | 1000 / 20 | eFuse for a 2.7–23 V input (siebenuhr v3; dodeca) |

- **TPS55288** (siebenuhr v3): 5 V for 476 LEDs from USB-C PD or a 15 V supply. On board #1 the rail held 5.11 V up to
  8.27 A, about 94 % efficient at 31 W from 12 V. Heat is the limit: 6 A is continuous in open air. The output stays off
  until firmware turns it on, and firmware sets the current limit over I2C to suit the source.
- **TPS259470A** (siebenuhr v3, one per input): current limit with auto-retry, over-voltage cut-off, soft start and
  reverse blocking. JLC and LCSC both had none on 2026-11-16, which held up the order; the TPS259474L (C2864845) fits
  the same copper, but it latches off at the limit instead of holding it, so its current-set resistor changes.

### USB-C power delivery

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| CH224A | C42459160 | ESSOP-10 | 1000 / 20 | USB-PD sink with I2C, replaces the CH224K (siebenuhr v3) |
| CH224K | C970725 | ESSOP-10 | – | USB-PD sink, voltage set by CFG pins; out of stock |

- **CH224K** (siebenuhr v2, the dimmer switch; wagiminator's
  [USB-PD decoy](https://github.com/wagiminator/Power-Boards/tree/master/USB-PD_Decoy_CH224K) is the reference):
  VDD through 1 kΩ with 1 µF, VBUS sense through 10 kΩ. The requested voltage is set by the CFG pins.
- **siebenuhr's failure analysis** (2026-10-04) is the lesson. With CFG1 tied to VBUS it asks for 5 V, and a 5 V
  contract allows at most 3 A. The LEDs drew far more at full brightness, and nothing in the firmware capped it.
  After six months the board no longer works on any PD supply; a damaged CH224K or CC front end is the leading
  suspect, with repeated overcurrent resets on unprotected CC and VBUS pins as the likely stress. Ask for the
  highest voltage the board can use, cap LED power in firmware, and protect CC and VBUS.
- **CH224A** (siebenuhr v3, since the CH224K is out of stock at JLC): the same pins, and it got 15 V from a PD supply on
  board #1. It has an I2C interface and is powered from VBUS, so the pull-ups on its I2C lines must not go to the 3.3 V
  rail: that would back-feed it when only DC power is present. CFG1 takes 3.8 V at most: never tie it to VBUS.

### Audio

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| MAX98357AETE+T | C910544 | TQFN-16 3×3 | – | I2S mono class-D amplifier, 3.2 W into 4 Ω |

- **MAX98357** (motion-sound, as a breakout module on perfboard with ESPHome): takes I2S directly, with no MCLK.
  With SD and GAIN unconnected it plays (L+R)/2 at 9 dB. The outputs are bridge-tied: connect the speaker across
  them, never to ground, 4 Ω or more. Keep DIN off the ESP32's strapping pins (GPIO15 on the classic ESP32). On a
  PCB, the bare chip's exposed pad needs vias to ground.

## Designed in, not built yet

| Part | LCSC | Package | Alert below | Use | Proven by |
| --- | --- | --- | --- | --- | --- |
| TPS2116DRLR | C3235557 | SOT-583 | – | two-input supply mux, priority mode | candle base v1.6, dodeca control board v1.3 |
| HUSB237-AA001-DN06R | C22373734 | DFN-6 2×2 | 1000 / 20 | USB-PD sink | candle base v1.6 |
| LMR51625YDDCR | C44991044 | TSOT-23-6 | 1000 / 20 | 2.5 A buck for the 5 V rail | candle base v1.6 |
| RP2354A | C41378174 | QFN-60 7×7 | 1500 / 20 | RP2350 with 2 MB flash in the package | message sign controller |
| TPS259472ARPWR | C3662789 | QFN-10 2×2 | 1000 / 20 | input eFuse | message sign controller |
| TPS61178RNWR | C127918 | VQFN-13 3×3.5 | 1000 / 20 | 5 V boost from a lithium cell | dodeca control board v1.3 |
| BQ25890RTWR | C130451 | WQFN-24 4×4 | 1000 / 20 | lithium charger with power path, I2C | dodeca control board v1.3 |
| PCM5102APWR | C107671 | TSSOP-20 | 500 / 20 | I2S stereo DAC, line out | esp32-s3-audio-node |
| WS2812E-MINI-X1 | C4154871 | 3.7×3.5 mm | 5000 / 600 | RGB LED, 119 per board | siebenuhr supersize digit v1.3 |
| WSD20L75DN33 | C148391 | DFN-8 3.3×3.3 | 500 / 20 | P-FET, reverse-polarity protection | siebenuhr supersize digit v1.3 |
| BM04B-SRSS-TB | C160390 | JST SH, upright | 1000 / 20 | Qwiic connector | esp32-s3-ha-node, dodeca control board v1.3 |

- **The candle base's three** are on a stack that works from USB (2026-12-10). The bench-supply tests of the external
  input, the hand-over between sources and the buck under load are still open.
- **LMR51625**: AP63205WU-7 (C2071056) has the same footprint and pinout, 2 A and 32 V.
- **PCM5102A**: the PCM5101A (C2667024) and PCM5100A (C131154) have the same pinout and footprint, with a lower output
  signal-to-noise ratio.
- **BM04B-SRSS-TB**: on the ha-node's first board, a sensor on this connector didn't answer; the cause isn't found yet.

## Watched only

Parts that no board above has proven, kept on the stock watch: substitutes, and parts of past or possible designs.

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| WS2816C-1313 | C5446703 | 1.3×1.3 mm | 5000 / 1500 | 16-bit RGB LED with 6 pads, nearest substitute for the 4P; needs a new footprint |
| GW JTLMS3.GM-G4G8 | C34162565 | 2835 | 500 / 20 | white LED, 3000 K, substitute for the 2700 K one on the same pads |
| IS31FL3737B | C2940515 | QFN-40 5×5 | 100 / 10 | 12×12 LED matrix driver |
| IS31FL3737 | C506254, C2678568 | QFN-40 5×5 | 100 / 10 | 12×12 LED matrix driver |
| IS31FL3733 | C506251, C2678773 | QFN-48 6×6 | 300 / 10 | 12×16 LED matrix driver |
| RP2350A | C42411118 | QFN-60 7×7 | 1500 / 20 | microcontroller, the Pico 2's chip |
| RP2040 | C2040 | QFN-56 7×7 | 3000 / 20 | microcontroller, the Pico's chip |
| Raspberry Pi Pico | C7203002 | module | 100 / 5 | RP2040 module |
| Raspberry Pi Pico 2 | C41407547 | module | 100 / 5 | RP2350 module (message sign's Pico carrier) |

## Lessons across these

- Two of the parts that worked (CH224K, BCR421UFD) went out of stock between builds. Run `pcbkit parts` or
  `bomi list --check` when a design starts, not only when it is ordered.
- Where TI sells the same logic part in SOT-23 and SC-70, the SOT-23 version has usually had more stock at a lower
  price, and it is easier to hand-solder.
- For anything that drives a connector, check what happens when one side is unpowered: LVC1T45 and AHCT parts
  isolate, HCT parts back-power.
- **Choose the ESP32-S3 module together with the assembly service.** On 2026-11-15 JLC listed every ESP32-S3 module
  (WROOM, MINI and PICO) as Standard-only, so an Economic board would need its module soldered by hand, and of the first
  two only the WROOM-1 can be. Economic did take the bare S3 chips and the C3-WROOM-02, C5-WROOM-1 and C6-WROOM-1
  modules. This changes: check the part's page when quoting.
