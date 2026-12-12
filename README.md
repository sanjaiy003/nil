<p align="center">
  <a href="https://sanjaiy003.github.io/nil/"><img src="site/assets/banner.png" alt="Nil: erase it so nothing comes back. Drives, phones and laptops, erased, checked and certified. Free for Windows, Mac and Linux." width="100%"></a>
</p>

<p align="center">
  <a href="https://github.com/sanjaiy003/nil/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/sanjaiy003/nil?style=flat-square&label=release&color=1b2430"></a>
  <img alt="Windows, Mac and Linux" src="https://img.shields.io/badge/runs_on-Windows_%7C_Mac_%7C_Linux-2747d9?style=flat-square">
  <a href="https://github.com/sanjaiy003/nil/actions/workflows/build.yml"><img alt="Build" src="https://img.shields.io/github/actions/workflow/status/sanjaiy003/nil/build.yml?style=flat-square&label=build"></a>
</p>

<p align="center">
  <b><a href="https://sanjaiy003.github.io/nil/">Website</a></b> &nbsp;·&nbsp;
  <b><a href="https://github.com/sanjaiy003/nil/releases/latest">Download</a></b> &nbsp;·&nbsp;
  <b><a href="https://sanjaiy003.github.io/nil/verify.html">Check a certificate</a></b>
</p>

<br>

A factory reset or a quick format only forgets where your files are. The photos, chats and documents stay on the chip until something writes over them.

**Nil writes over them, and then makes sure.** It reads the exact model and type of what you plug in, erases it with the method that actually works for that kind of storage, checks the result, and proves it with a signed certificate.

<br>

## Download

Get it from **[Releases](https://github.com/sanjaiy003/nil/releases/latest)**. You only need the one file for your computer:

| | Download | Then |
|---|---|---|
| **Windows** 10 / 11 | [`Nil.exe`](https://github.com/sanjaiy003/nil/releases/latest/download/Nil.exe) | If SmartScreen warns, choose *More info › Run anyway* |
| **Mac** (Apple Silicon, macOS 11+) | [`Nil.dmg`](https://github.com/sanjaiy003/nil/releases/latest/download/Nil.dmg) | The first time, right-click Nil and choose *Open* |
| **Linux** (64-bit) | [`Nil-linux-x86_64`](https://github.com/sanjaiy003/nil/releases/latest/download/Nil-linux-x86_64) | Make it executable, then open it |

That's all. Nil sets up the rest itself and keeps it up to date: the Android, iPhone and drive-health helpers, the boot pen drive image, and new versions of Nil. Every update is signed, so Nil only installs genuine ones. You never need the other files in a release.

<br>

<p align="center"><img src="site/assets/app-drive-1x.webp" alt="Nil showing a SanDisk pen drive: its model, serial number and files, a map of where data is on the drive, and the recommended erase method." width="100%"></p>

<p align="center"><sub>Nil looks inside the drive before it erases, so you see exactly where your data is. Nothing is written until you type the end of the drive's serial number.</sub></p>

<br>

## One method for each kind of storage

| Storage | How Nil erases it | Result |
|---|---|---|
| **Hard drives** | Every sector overwritten and read back. The boot pen drive also opens the hidden area at the end of the disk. | Verified |
| **NVMe SSDs** | The drive's own Sanitize command destroys every cell, including the hidden spare flash. | Verified |
| **SATA SSDs** | ATA Secure Erase from the Nil boot pen drive, with the drive unfrozen automatically. | Verified |
| **Pen drives and cards** | Overwritten and checked. Smart erase skips parts that are already blank. | Best-effort |
| **Phones** | Checks encryption and account locks, fills free space on old unencrypted phones, guides the reset. | Verified on iPhone |

Every result is graded honestly. *Verified*: every addressable area was erased and checked. *Best-effort*: everything software can reach was erased and checked, but flash memory keeps spare areas that no software can reach. Wording follows NIST SP 800-88 Rev. 2.

<br>

## More than drives

- **Whole laptops.** Nil makes a boot pen drive that erases a laptop's own drive with its firmware, without Windows, even with Secure Boot on.
- **Is it really empty?** A read-only check that finds leftover photos, videos, documents and chat databases on any drive.
- **Files, not drives.** Shred chosen files and folders, or clear what deleted files left behind, and keep everything else.
- **Several at once.** Shops erase a pile of drives in one go, each with its own method, check and certificate.
- **Partitions.** Create, shrink, extend and format partitions by dragging.
- **Phone guides.** Step-by-step USB debugging instructions for Samsung, Xiaomi, vivo, OPPO and more.

<br>

<table>
<tr>
<td width="50%" valign="middle">

## Proof you can hand over

Every erase ends in a certificate with the device, its serial number, the method, the result and the standard it meets. Add your shop's name and logo, and the customer's name.

It's digitally signed: change one character and the check fails. Every computer running Nil has its own **signer code**, and the checker works it out from the signature itself, so a customer who scans the QR code can see the certificate really came from you.

**[Check a certificate →](https://sanjaiy003.github.io/nil/verify.html)**

</td>
<td width="50%"><img src="site/assets/certificate.webp" alt="A sample Nil certificate for a SanDisk Ultra 64 GB pen drive, marked Verified erase, with the shop's details, a QR code and the signer code."></td>
</tr>
</table>

<br>

## Private and safe by design

- **Nothing leaves your computer.** Nil sends nothing about you or your devices anywhere. It only goes online for its own signed updates.
- **It won't erase the wrong thing.** The drive your system runs from is locked. You confirm by typing the end of the drive's serial number, and Nil looks the drive up again right before writing.
- **Its own files are protected.** Nil's data folder, signing key and updates can only be changed by an administrator, and every download is checked against a signed checksum.

<br>

## Building it yourself

| | |
|---|---|
| Windows | `build.bat` |
| macOS, Linux | `./build.sh` (Mac helper tools: `./ci/mac-tools.sh` first) |
| Nil Boot image | `sudo ./boot/build.sh all` on Ubuntu |

Releases are built by GitHub Actions ([`build.yml`](.github/workflows/build.yml)): run the **build** workflow with a version number. It builds and tests all three apps and the boot image, then waits for the owner's approval before signing and publishing. The release key never appears in the code.
