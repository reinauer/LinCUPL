# LinCUPL

[![Coverity](https://img.shields.io/coverity/scan/lincupl.svg)](https://scan.coverity.com/projects/lincupl)

LinCUPL is a CUPL toolchain for programmable logic on Linux, macOS and
Windows. It compiles CUPL designs (`.pld`) into JEDEC fuse maps for PAL, GAL
and other SPLDs, the ATF750 and ATF2500, and the ATF1502/1504/1508 CPLDs. It also
simulates them against test vectors (`.si`). It comes with an IDE and a
waveform editor.

## Screenshots

`lincupl`, the IDE, editing the source of ROMY (a Kickstart ROM mapper for the
Amiga 3000/4000, built for a GAL22V10):

![lincupl editing romy.pld](doc/images/lincupl.png)

`linsim` showing the waveform that `csim` produced for ROMY's test vectors:

![linsim showing the ROMY waveforms](doc/images/linsim.png)

## Tools

| Program | Purpose |
|---|---|
| `cupl` | The compiler: `.pld` → `.jed` (and `.abs`, `.doc`, `.lst`, `.pla`, …) |
| `csim` | The simulator: runs the vectors of a `.si` file against the compiled design, or against the fuse map of a `.jed` file |
| `jedinspect` | Inspects JEDEC fuse maps, prints fuse ranges and compares fuse states; supports JSON output |
| `jedcompare` | Checks combinational or sequential JEDEC pin equivalence and reports counterexamples |
| `fit1502`, `fit1504`, `fit1508` | Fitters for ATF150x CPLDs, accepting truth tables, EDIF and Boolean equations |
| `cbld` | Lists the devices of a device library (`.dl`) and builds libraries |
| `backpin` | Writes the pins a fitter chose back into the `.pld` file |
| `cfitr` | Helper that runs an external fitter and records its exit status |
| `lincupl` | IDE: editor, compile and simulate, device browser, help (Qt 6) |
| `linsim` | Waveform viewer and test-vector editor for `.si`/`.wo` files (Qt 6) |

## Building

For native Windows binaries and MSVC build instructions, see
[Windows](doc/windows.md). The commands below are for Linux and macOS.

You need:

- CMake 3.16 or newer
- a C11 compiler
- Python 3, to compile the device library

For the GUI programs you also need a C++17 compiler and Qt 6 (Widgets and
PrintSupport; Qt Help is optional).

```sh
cmake -B build
cmake --build build -j
cmake --install build --prefix /usr/local
```

Without Qt, or with `-DLINCUPL_BUILD_GUI=OFF`, only the command-line tools
are built.

To install the dependencies:

```sh
brew install cmake qt python3                                  # macOS
sudo apt install build-essential cmake qt6-base-dev python3    # Debian, Ubuntu
sudo dnf install gcc gcc-c++ cmake qt6-qtbase-devel python3    # Fedora
```

### Device libraries

The build compiles the checked-in descriptions into `lincupl.dl`, the default
library used by the compiler, simulator and device tools. Reusable hardware
families supply 437 native/PROM interfaces, and fitter families supply 223
external-fitter contracts. These cover all 660 selected catalog entries;
the default manifest rejects missing family descriptions. `cmake --install`
installs it under `<prefix>/share/lincupl`; no library download is required.

The complete catalog sources remain in `devices/Atmel/` and `devices/cupl/`,
with hardware models in `devices/families/` and fitter contracts in
`devices/fitters/`. The latter describe the compiler's exchange with a fitter;
they do not supply additional fitting programs or physical fuse decoders.
`devices/manifest.json` selects the default families. See the
[language reference](doc/device-language.md)
and [implementation notes](doc/device-implementation.md) for compilation,
validation and deliberate differences.

## Usage

For Verilog synthesis with Yosys and direct ATF150x fitting, see
[EDIF input](doc/edif.md).

For fuse-map inspection and equivalence checking, see
[JEDEC tools](doc/jed-tools.md). `jedcompare` currently supports combinational
GAL16V8, GAL20V8, GAL22V10 and ATF1502/1504/1508 designs without physical
output feedback. `--sequential` also covers ATF750 and ATF2500, includes
physical output feedback, and supports explicit or symbolic register
preloads. It explores all reachable state pairs, with explicit resource
limits and counterexample traces.

Compile a design to a JEDEC file (`-j`), an absolute file for the simulator
(`-a`), a documentation file (`-x`) and a listing (`-l`), then simulate it:

```sh
cupl -jaxl counter.pld
csim -lw counter          # reads counter.si, writes counter.so and counter.wo
```

The device is named in the design (`Device g22v10;`) or on the command line
(`cupl -jxa g22v10 counter.pld`). Run `cupl` or `csim` without arguments
for the list of flags. The most common ones:

| Flag | Meaning |
|---|---|
| `-j` / `-a` / `-x` / `-l` | write `.jed` / `.abs` / `.doc` / `.lst` |
| `-m0` … `-m4` | minimization: none, quick (default), Quine-McCluskey, Presto, Espresso |
| `-kb`, `-kd` | choose polarity per output / apply DeMorgan to all outputs |
| `-s`, `-w` | simulate after compiling; also write the waveform file `.wo` |
| `-u lib.dl` | use this device library |
| `csim -j` | append the test vectors to the `.jed` file |
| `csim -f` | simulate the fuse map of the `.jed` file instead of the compiled design |

**Simulating a JEDEC file.** `csim -f` takes the design from the fuse map
in `name.jed` and needs no `.abs` file. It supports GAL16V8, GAL20V8,
PALCE16V8HD, PAL18V8, PAL22VP10, PAL23S8, PAL26V12, PAL32VX10, GAL22V10,
GAL26CV12, ATF750,
ATF2500 and ATF1502/1504/1508 maps, including files read back from a part
or written by another compiler.

```sh
csim -lf u12              # reads u12.jed and u12.si, writes u12.so and u12.wo
csim -lf g20v8lcc u12     # the same as this device (for a file that does not say it is a PLCC part)
```

- The device is the one named on the command line. Without one it is the
  device of `u12.pld`, if that file is there and the fuse map fits it; else
  the device the JEDEC file names (`cupl` writes it into the file), on the
  same condition; else it follows from the number of fuses: 2194 is a
  GAL16V8, 2706 a GAL20V8, 5892 or 5828 (no signature) a GAL22V10, in the
  PLCC package if the file says it has 28 pins (QP28). A file that says
  neither is taken for the DIP package: name the device to get the pin
  numbers of a PLCC part. The mode of a GAL16V8 or GAL20V8 (simple,
  complex, registered) is read from its SYN and AC0 fuses; a mode can also
  be named (`g16v8ms`, `g16v8ma`, `g16v8s`).
- GAL26CV12 maps have 6432 fuses, or 6368 without the signature. The
  decoder includes all 12 macrocells, polarity, output enables, register
  feedback and the shared reset/preset terms.
- PAL22P10A maps use 3970 fuses and require the `p22p10a` or
  `p22p10alcc` device name. Simulation and equivalence include all ten
  output polarities, enable terms and physical pin feedback paths.
- V8 CP maps have 2195 or 2707 fuses; 22V10 CP maps have 5893.
  With the extra option bit set,
  power-down is active high on DIP pin 4 or PLCC pin 5. Drive `P4` or `P5`
  in the `.si` file; omitting that column keeps the device awake. While
  asleep, logic and clocks stop and outputs retain their last value,
  including high impedance. A cleared option bit leaves that pin available
  for ordinary logic. Wake-up timing and electrical pin keepers are not
  simulated.
- GAL16VP8 and GAL20VP8 maps have 2202 and 2714 fuses. All three V8
  modes, product-disable bits and per-output buffer controls are decoded.
  Simple mode currently requires both center AC1 bits to be zero; maps
  with unused center outputs may therefore be unsupported.
  QP28 selects GAL20VP8 PLCC numbering. An open-drain high is `Z`; supply
  `0` or `1` in a vector to drive a released combinational feedback pad.
  Register feedback remains available while its output is disabled.
- PALCE16V8HD (`g16v8h*`) maps have 2226 fuses. QP28 selects PLCC;
  otherwise the default is DIP24. The decoder reads the simple, complex
  and registered modes, D/T selection, input and feedback latches,
  output polarity, enables and open-drain selection. Latches are
  transparent while LE is high (DIP pin 4, PLCC pin 5). Their initial
  state is unknown until captured; output registers reset low internally.
  An open-drain high is `Z`. Apply `0` or `1` in a vector to supply an
  external level to released combinational pad feedback. No pull-up or
  electrical termination is assumed. Register feedback is independent
  of the output buffer. `jedcompare` uses the same decoder; active input
  latches require sequential analysis and can leave the initial state
  indeterminate.
- PLS100 (`f100`, DIP28) and PLS153 (`f153`, DIP20) maps decode shared
  products, programmable OR connections and output polarity. PLS100 has
  a global active-low enable on pin 19; PLS153 has ten independent enable
  products and physical-pad feedback. Specify the device name. The same
  decoder supports `jedcompare` and physical-row stuck-at fault IDs.
- Programmable-polarity `p10p8`, `p12p6`, `p14p4` and `p16p2` maps,
  including their `v` catalog views, require a device name. Each output
  has its own polarity selector. The `v` views have twice as many terms;
  mode-bit pairs other than the catalog's `1,0` are rejected.
- PAL18L4, PAL20L2 and PAL20L10 maps support DIP, `lcc` and `mlcc`
  packages. Specify a device name. PAL18L4/PAL20L2 have dedicated
  active-low outputs; PAL20L10 has programmable enables and physical
  pad feedback. `jedcompare` checks these combinational maps.
- Fixed PAL16L8/R4/R6/R8 and PAL20L8/R4/R6/R8 maps support DIP packages,
  PAL16 `alcc`, and PAL20 `lcc`/`mlcc` variants. Active-high PAL16H8 maps
  use DIP pin numbering. Specify the device in the JEDEC heading or
  with `csim -fl p16r4 design`; QF cannot distinguish their fixed cells.
  Combinational enables, register clocks and disabled-output feedback are
  decoded. Registers start unknown; `jedcompare --sequential` accepts
  explicit known or symbolic raw-Q preloads.
- PAL24L10/R4/R8/R10 maps decode all ten fixed output cells, their
  enables, clock and feedback. Supply a device name because all four
  variants have 3840 fuses. Registers reset raw Q low, giving high
  physical outputs at startup; sequential proof also accepts preloads.
- PAL19 R/T maps support all 16 DIP and `lcc` interfaces: L8, R4, R6
  and R8 outputs with selectable input storage. R inputs capture on the
  input clock's rising edge; T inputs are transparent while INLE is low.
  Each input can bypass storage. Supply a device name because the 2443
  fuses do not identify the fixed architecture. Storage starts unknown;
  `jedcompare --sequential` accepts input-register `R<pin>` and
  input-latch `L<pin>` preloads, independently of output registers.
- PAL16LD8 and PAL16HD8 maps use eight data terms per dedicated output,
  with six output-feedback taps and no output-enable or register state.
  Specify the device name to select fixed active-low or active-high polarity.
- PAL20RP4/6/8 maps and enhanced PAL20RP4A/6A/8A/10A maps support
  DIP and `lcc` packages. All 14 interfaces need a device name. Per-cell
  polarity, fixed registers, enables and feedback are decoded. Enhanced
  registers reset raw Q low and place polarity before D; older eight-output
  catalog maps keep unknown startup and post-register polarity. Both
  support sequential comparison with explicit raw-Q preloads.
- PAL20S10 and PAL20RS4/8/10 maps support DIP, `lcc` and `mlcc` pin
  numbering. The decoder reads product-term steering and output polarity,
  including register reset, clock, enables and feedback. Specify the
  device name in the heading or on the command line. `jedcompare` supports
  combinational and sequential analysis of these maps.
- ECL PAL10H20G8 DIP24/PLCC28 maps (`p1020g8`, `p1020g8lcc`) support
  shared product steering, low-transparent latch banks, combinational
  bypass and physical output feedback. Sequential comparison accepts
  explicit or symbolic preload states; startup is unknown.
- ECL PAL10H20P8 maps (`p1020p8`, `p1020p8lcc`) support DIP24 and
  PLCC28 numbering. Each pair shares eight terms through mutually
  exclusive routing. Polarity and physical output feedback are decoded;
  outputs are always driven. Specify the device name in the heading or
  with `-d`; an unnamed 1352-fuse map is not inferred.
- The `p16sp8`, `p16rsp4/6/8`, `p20sp8` and `p20rsp4/6/8` catalog
  interfaces support shared terms feeding either or both outputs. The
  PAL20 names also support `lcc`. Registers start unknown; use explicit
  raw-Q preloads for sequential proofs of observable initial state.
  These maps require a device name. An unnamed 2696-fuse map needs `QP20`
  to select PEEL18CV8, whose fuse count overlaps PAL20RSP8.
- PLS103, PLS162 and PLS163 maps (`f103`, `f162`, `f163`) decode their
  single-product AND/NAND gates, independent polarity and global enable.
  They require the exact device name and matching fuse count; strict
  comparison also checks package numbering.
- PAL22RX8 maps support DIP and LCC packages, the one-term/eight-term
  XOR data path, per-output register bypass and enable, global asynchronous
  preset/reset, and feedback while registered outputs are disabled.
  Registers reset raw Q low, so enabled registered outputs start high.
  `jedcompare` supports combinational and sequential analysis, including
  independent known or symbolic register preloads.
- PAL23S8 maps (`p23s8`) have 6234 fuses. Named simulation decodes its
  output cells, six buried registers, shared controls, output enables,
  polarity and independent pad/register feedback. Use
  `jedcompare --sequential`; retained feedback in combinational cells is
  available through `--list-state` and known or shared symbolic preloads. The
  simulation startup convention is raw Q low; silicon power-up is
  unspecified. `p23sv8` remains a separate catalog interface.
- PAL32VX10 maps (`p32vx10`, `p32vx10lcc`) have 9738 fuses. The decoder
  covers XOR data, live output bypass, synchronous reset, asynchronous
  preset and separate register/pad feedback. All ten registers power up
  raw Q high and remain present during bypass. Use `jedcompare --sequential`
  even when bypass is constant; known or shared symbolic preloads are
  supported. These maps require a device name.
- GAL20XV10 maps have 1671 fuses, or 1631 without the signature. Both
  input and feedback modes, DIP24 and PLCC28, OR/XOR data paths, registers
  and term/global output enables are decoded. These maps work with
  `csim -f` and combinational or sequential `jedcompare`.
- GAL24V10 maps have 3942 fuses, or 3862 without the signature. SYN and
  AC0 select the catalog's simple, complex or registered mode. The same
  decoder serves simulation and equivalence; registers require
  `jedcompare --sequential`.
- PAL26V12 maps have 7848 fuses. Both clock inputs, independent output and
  feedback selection, output enables, and shared reset/preset terms are decoded.
- ATV5000 (`v5000`) maps have 163164 fuses. The decoder covers all four
  quadrants, regional and universal product terms, sum sharing, both
  registers per I/O cell, buried registers, D/T selection, output polarity
  and enable, product/regional clocks, asynchronous reset/preset and input
  latches. Latches are transparent while the quadrant's latch clock is low.
  Latch startup is modeled as unknown until sampled; the documentation
  specifies register power-up reset without establishing a latch value.
- ATF750 maps have 14394, 14435 or 14504 fuses; ATF2500 maps have
  71648, 71745 or 71816. Their QP28 or QP44 field selects the PLCC
  package. C-revision feedback and pin-keeper option bits select the
  corresponding library variant. The decoder handles both registers
  per macrocell, D/T selection, shared product terms, output polarity
  and enable, product and global clocks, asynchronous reset and shared
  synchronous preset. Pin keepers are identified, but their electrical
  behavior is not simulated.
- ATF1502AS, ATF1504AS and ATF1508AS maps have 16808, 34192 and 74136 fuses.
  Their package comes from the device name, such as `f1504plcc44`, or QP
  when the pin count identifies exactly one package. Ambiguous packages
  require an explicit device. Routing, foldback, cascades, D/T registers,
  latches, clocks, clear/preset, enables, open-drain outputs and logical
  bus-keeper state are decoded using the fitter's package/wiring tables.
  Simulation observes physical package pins; internal macrocells are
  evaluated but are not exposed as numbered `PINNODE` signals. Power-down
  holds registers, outputs and output enables. A `P` vector directly loads
  bonded macrocell registers with physical storage values `0`, `1` or `X`;
  omitted registers retain their state. Timing and JTAG programming are not
  simulated. ATF1502BE, ATF1504BE and ATF1508BE maps use their distinct
  16814/34198/74146-fuse layouts, including per-pin termination and native
  ATF1504BE/1508BE toggle storage.
- PAL18P8 (`p18p8`) maps use 2600 fuses, programmable output polarity,
  local output enables and pad feedback. PAL18U8 (`p18u8`) maps use 2688
  fuses and require a device name. U8 adds registered/combinational modes,
  Q-bar register feedback, global/local enable selection, asynchronous
  reset and synchronous preset. Sequential proofs support raw-Q preloads.

- PAL22VP10 (`p22vp10`, `p22vp10lcc`) maps have 5838 fuses. Select the
  device by name because other devices share that fuse count. Each cell
  supports registered or combinational output, either polarity, and
  registered Q-bar or physical-pad feedback. Combinational feedback always
  uses the pad. Both packages have hardware-family descriptions, complete
  fuse plots and matching standalone/default compiler libraries.
- PAL18V8 (`p18v8`) maps use the catalog's 2752-fuse layout. The decoder
  includes programmable output polarity, register or pad feedback,
  asynchronous reset and synchronous preset. Registers and feedback
  support sequential comparison with raw-Q preloads. TI documents a
  72-bit signature word, consistent with the map's trailing 72 bits.
  Their encoding remains unverified; the compiler does not emit a
  signature and the simulator excludes them from logic. Programming and timing
  are not simulated.
- PAL18G8 (`p18g8`) maps use 2624 fuses. All 16 combinations of output
  polarity, register bypass, output-enable source and independent
  feedback selection are decoded. Feedback can use the physical pin or
  Q-bar even while the output is combinational. Registers start with raw
  Q low; sequential comparison includes hidden registers and preloads.
- PAL20G10 (`p20g10`, `p20g10lcc`, `p20g10slcc`, `p20g10mlcc`)
  maps use 3990 fuses. Specify the device name to select its package.
  All eight combinations of output polarity, register bypass and
  pin/product-term output enable are decoded. Registered outputs feed
  back Q-bar and start with raw Q low; combinational outputs feed back
  the physical pin. Sequential comparison supports raw-Q preloads.
- PLC16V8 (`f16v8`, `f16v8d`, `f16v8s`) and PLC20V8 (`f20v8`,
  `f20v8d`, `f20v8s`) maps use 2617 and 3193 fuses. All four cell modes,
  output polarity, Q-bar feedback, term/global enables and power-up reset
  are decoded. Pin 1 and pin 11/13 switch between logic inputs and shared
  clock/OE. Sequential comparison supports independent raw-Q preloads.
- M16V8 (`m16v8a`, `m16v8as`, `m16v8ac`, `m16v8ar`) maps use the
  catalog's 3136-fuse simple, complex and registered layouts; 3120-fuse
  maps omit the signature. Interleaved AND/OR routing, polarity, feedback
  and output enables are decoded. Sequential comparison supports raw-Q
  preloads. Configuration and routing outside the catalog modes are rejected.
- PLC18V8Z (`f18v8z`, `f18v8zd`, `f18v8zs`) maps have 2689 fuses.
  All four macrocell modes, programmable polarity, raw-Q feedback,
  asynchronous reset and synchronous preset are decoded. Pins 1 and 11
  switch between logic inputs and the shared clock/output-enable controls.
  Sequential comparison supports explicit register preloads. Standby
  delays and programming/security operations are outside the model.
- PEEL18CV8, PEEL20CG10 and PEEL22CV10Z maps have 2696, 4088 and 5873
  fuses respectively; 22CV10Z also accepts 5849 without its signature.
  The `p22cv10lcc` catalog interface uses a separate 5838-fuse layout.
  Output polarity, registers, independent feedback paths, output enables,
  reset and preset are decoded. `jedcompare --sequential` includes hidden
  feedback registers and explicit raw-Q preloads. Zero-power timing is
  outside the logical simulation.
- A fuse map has no names. The pins are `P1`, `P2`, … in the `ORDER`
  statement, and their test values are levels at the pins. If `u12.pld` is
  there, the pins also have the names of its `PIN` declarations (and its
  `FIELD`s), with their polarity as for a compiled design. Declarations
  of the forms `PIN 2 = !cs;` and `PIN [3..6] = [a3..0];` are read, from
  the text as `cupl`'s preprocessor leaves it: with `$INCLUDE` files, the
  names that `$DEFINE` replaces, and what `$IFDEF` selects. Declarations
  made by `$REPEAT` or `$MACRO` are not found.
- ATF buried nodes and register aliases use their library numbers, such
  as `P34` on `v750c` or `P41` on `v2500c`. An adjacent source file can
  name these with `PINNODE`. Register feedback is independent of the
  physical I/O level, including when a disabled output is driven externally.
  A map using an input column absent from its library entry is rejected.
- csim prints the device and which pins the fuses make inputs,
  combinatorial outputs and registered outputs. A macrocell without
  product terms whose output is never enabled is an input. Product terms
  of a macrocell that the fuses make an input have no effect in the
  device, and note `[0039sa]` names the pin. `cupl` writes such a map for
  a design that is forced into the simple mode (`g16v8s`) and reads an
  output back: the compiled design simulates as written, the fuse map as
  the device behaves.
- The output enable pin of the registered modes (pin 11 of the GAL16V8,
  13 of the GAL20V8) enables the outputs unless a vector drives it. The
  reset and preset terms of a GAL22V10 act on all its registers, as in
  the device.
- `-l` and `-w` work as usual; `-j` appends the vectors to `u12.jed`.
- The file may come from other tools: files without STX/ETX, without a QF
  or F field, with lower-case fields or other line ends are read. A file
  with a wrong fuse checksum, or one that ends without ETX and without a
  fuse checksum, is refused.

**ATF150x CPLDs.** For `f1502…`, `f1504…` and `f1508…` devices, `cupl`
writes a `.tt2` file and runs the fitter. The fitter writes the `.jed`,
`.fit` (report), `.pin` and `.io` files. A fitter can also be run on its
own:

```sh
fit1508 -i design.tt2 -CUPL -dev P1508C84 -str JTAG OFF
```

For combinational designs, [Boolean equation input](doc/eqn.md) accepts
`INORDER`, `OUTORDER` and equations such as `q = a * b + c`:

```sh
fit1504 -i design.eqn -ifmt EQN -device PLCC44 -tech ATF1504AS
```

The fitters include their default register and buffer mapping primitives.
An external `atmel.std` gate library is optional; an available library is
used in preference to the built-in primitives.

The fitters run in a legacy mode by default. With
`LINCUPL_FIT150X_MODE=extended` set in the environment they run in an
extended mode that knows more options and devices and writes a different
report. Let the fitter place pins with `Pin = name;` (no number); then
write its choice back into the design:

```sh
backpin f1508ispplcc84 design.pld
```

**Device libraries.** To list the devices, show one device in detail, or
list the extensions a device takes:

```sh
cbld -t                      # devices of the default library
cbld -l g16v8                # architecture of one device
cbld -e g22v10               # valid extensions (.d, .oe, .ar, …)
```

The tools look for the device library in this order:

1. `-u file.dl`
2. the `LIBCUPL` environment variable (a `.dl` file)
3. the directory named by `LINCUPL_SHARE`
4. `../share/lincupl` next to the program
5. the current directory and `share/lincupl` below it
6. the install prefix's `share/lincupl`, then `/usr/local/share/lincupl` and
   `/usr/share/lincupl`

In a directory, the tools take `lincupl.dl` first, then `Atmel.dl`, then
`cupl.dl`.

**GUI.** Open designs with `lincupl [file.pld …]` and test vectors or
waveforms with `linsim [file.si | file.wo …]`. The help pages (Help >
Contents) describe the CUPL language, the simulator, the devices and every
option. Their sources are in `doc/help`.

## Development

```text
src/cupl/      compiler: preprocessor, parser, expansion, minimizer, fuse map and output files
src/sim/       simulator
tests/         csim_jed.py: `csim -f` against the simulation of the compiled design (run by `ctest`)
src/fit150x/   ATF1502/1504/1508 fitters
src/tools/     cbld, backpin, cfitr
src/shared/    code used by several programs (library files, paths, checksums)
src/gui/       lincupl, linsim and their shared code
doc/help/      help pages and the example designs they show
third_party/espresso/  Berkeley Espresso 2.5.1 (minimization level -m4)
```

## Trademarks

LinCUPL is an independent project. It is not affiliated with, endorsed by, or
sponsored by Microchip Technology Inc., Atmel Corporation or Logical Devices,
Inc. CUPL, WinCUPL, ATF and Atmel are trademarks or registered trademarks of
their respective owners. They are used here only to say which file formats and
devices LinCUPL works with.

## License

BSD 2-Clause; see [LICENSE](LICENSE). Berkeley Espresso in
`third_party/espresso` has its own license
(`third_party/espresso/COPYRIGHT`). The device libraries and example designs
from the download are not covered by this license. They stay under their
owner's terms.
