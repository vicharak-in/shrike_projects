# 32-Bit BRAM-Sliced FPGA ALU (`alu32_bram_slice`)

**Author:** Rick Ghosh ([@riCk97306](https://github.com/riCk97306))  
**Board:** Vicharak Shrike-Lite (RP2040 + Renesas ForgeFPGA `SLG47910V`)  
**Full Repo & Revision History (V1–V5):** [riCk97306/shrike-lite-alu32-bram](https://github.com/riCk97306/shrike-lite-alu32-bram) · **Technical Paper:** [PAPER.pdf](./PAPER.pdf)

---

## Overview

A complete **32-bit Arithmetic Logic Unit (ALU)** supporting **11 operations**—including hardware **32×32→64-bit multiplication**, **32÷32-bit restoring division**, and full status flags (`Carry`, `Zero`, `Negative`, `Overflow`, `DivZero`)—controlled by the RP2040 over a **72-bit SPI protocol** and accompanied by a Python desktop GUI (`host/fpga_alu_studio.py`).

To fit comfortably on the `SLG47910V` (140 CLBs / 1,120 LUT5s) while leaving over **70% of the FPGA fabric free**, the design evolved across five iterations (V1 → V5) into a **1-bit bit-serial 4k-BRAM slice architecture** (`BRAM0` in 512×8 mode storing `{HI[i], LO[i], B[i], A[i]}` at address `i`) with a merged SPI–ALU FSM:

| Metric | V2 (32b Parallel + SPI) | V5 (BRAM-Sliced + Merged FSM) | Reduction / Gain |
| :--- | :---: | :---: | :---: |
| **CLB LUT5s (of 1,120)** | 689 (61.52%) | **229 (20.45%)** | **−66.8%** |
| **Flip-Flops (CLB + IOB)** | 201 | **51** | **−74.6%** |
| **Logic CLBs (of 140)** | 130 (92.86%) | **41 (29.29%)** | **−68.5%** |
| **4k BRAMs (of 8)** | 0 | **1 (12.50%)** | Uses `BRAM0` |
| **Post-Route $F_{\max}$** | 28.774 MHz | **32.484 MHz** | **+12.9%** |

![FPGA Resource Utilization](./docs/charts/clb_lut_comparison.svg)

---

## 72-Bit SPI Protocol & Instruction Set

- **MOSI (Host → FPGA, 72 bits):** `[71:64] CMD` | `[63:32] A` | `[31:0] B`
- **MISO (FPGA → Host, 72 bits):** `[71:64] STATUS {000,C,Z,N,V,D}` | `[63:32] Result (LO)` | `[31:0] Aux (HI / Rem)`

| `CMD` | Op | Operation | Aux (`HI`) |
| :---: | :---: | :--- | :---: |
| `0x00` | `ADD` | `A + B` | `0` |
| `0x01` | `SUB` | `A - B` | `0` |
| `0x02`–`0x05` | `LOGIC` | `AND`, `OR`, `XOR`, `NOT (~A)` | `0` |
| `0x06`–`0x07` | `SHIFT` | `SHL (A << 1)`, `SHR (A >> 1)` | `0` |
| `0x08` | `ADC` | `A + B + Cin` | `0` |
| `0x09` | `DIV` | Unsigned `A / B` | `A % B` |
| `0x0A` | `MUL` | Unsigned `A × B` | `[63:32]` |

---

## Real Hardware Verification (Vicharak Shrike-Lite · `COM4`)

Verified end-to-end on physical **Vicharak Shrike-Lite** hardware over `USB CDC (COM4) → RP2040 → 72-bit SPI → ForgeFPGA`:

| Operation | Host Command (`TX`) | FPGA Response (`RX`) | USB RTT | Screenshot |
| :--- | :--- | :--- | :---: | :---: |
| **`ADD` (`100 + 25`)** | `0x00,100,25` | `OK,0,125,0` | 10.42 ms | [`hw_add_100_25.png`](./images/hw_add_100_25.png) |
| **`DIV` (`100 ÷ 25`)** | `0x09,100,25` | `OK,0,4,0` | 10.53 ms | [`hw_div_100_25.png`](./images/hw_div_100_25.png) |
| **`MUL` (`100 × 25`)** | `0x0A,100,25` | `OK,0,2500,0` | 10.11 ms | [`hw_mul_100_25.png`](./images/hw_mul_100_25.png) |

![Shrike-Lite Hardware Setup](./images/hw_board_setup.jpg)

| `ADD` (`100 + 25 = 125`) | `DIV` (`100 ÷ 25 = 4`) | `MUL` (`100 × 25 = 2,500`) |
| :---: | :---: | :---: |
| ![ADD Hardware](./images/hw_add_100_25.png) | ![DIV Hardware](./images/hw_div_100_25.png) | ![MUL Hardware](./images/hw_mul_100_25.png) |

**Hardware Demo Video:** [`images/hw_demo.mp4`](./images/hw_demo.mp4)

---

## How to Run on Shrike-Lite

1. **Flash Bitstream:** Copy `bitstream/alu32_v5.bin` to the RP2040 filesystem.
2. **Upload MicroPython Bridge:** Run `firmware/micropython/alu_serial.py` on the RP2040 (e.g., via Thonny as `main.py`).
3. **Launch Desktop Studio:** Run `python host/fpga_alu_studio.py` on your PC and connect to the Shrike-Lite COM port.
