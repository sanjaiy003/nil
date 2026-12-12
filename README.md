<p align="center"><a href="https://sanjaiy003.github.io/nil/"><img src="site/assets/banner.png" alt="Nil: erase it so nothing comes back. Drives, phones and laptops, erased, checked and certified. Free for Windows, Mac and Linux." width="100%"></a></p>

# Nil

Erase drives, pen drives, memory cards, phones and whole laptops before you sell or give them away, so the data can't be recovered. Windows, macOS and Linux. **Website: [sanjaiy003.github.io/nil](https://sanjaiy003.github.io/nil/)**

## Download

Get the newest version from **[Releases](https://github.com/sanjaiy003/nil/releases/latest)**. Download only the file for your computer:

| Your computer | Download |
|---|---|
| Windows 10 / 11 | `Nil.exe` |
| Mac (macOS 11 or newer) | `Nil.dmg` |
| Linux (64-bit) | `Nil-linux-x86_64` |

That's all. Nil sets everything else up by itself and keeps it up to date:

- **Android, iPhone and drive-health helpers** are built into Nil (on Linux they come from your system's own packages, installed automatically).
- **The boot pen drive image** (for erasing a laptop's own drive) is downloaded by Nil the first time you open the Laptop tab.
- **Updates** to Nil, its helpers and the boot image arrive automatically. Every update is signed; Nil only installs genuine ones.

You never need to download the other files in a release (`nil-boot.iso`, `latest.json`, `tools-*.zip`): Nil fetches them itself.

**First start:** Nil needs administrator rights to erase disks and asks for your password.
On a Mac, the first time, right-click Nil and choose **Open** (Nil isn't notarised by Apple yet).
On Windows, if SmartScreen warns, choose **More info › Run anyway** (Nil isn't code-signed yet).

## What it does

| | |
|---|---|
| **Drives & cards** | Erase hard drives, SSDs, pen drives and memory cards with the method that actually works for each kind, then check the result. Erase several at once. |
| **Partitions** | Create, format, shrink, extend, delete and rename partitions with a drag-to-size picker. |
| **Check** | Read-only "is this drive really empty?" scan that finds leftover photos, videos, documents and chat databases. |
| **Files** | Clear what deleted files left behind, or shred chosen files and folders, and keep everything else. |
| **Phones** | Android and iPhone: checks encryption and account locks, guides a safe reset (with steps for Samsung, Xiaomi, vivo, OPPO and others). |
| **Laptop** | Makes a Nil boot pen drive that erases a laptop's internal drive with the drive's own firmware erase. Works with Secure Boot. |
| **Certificates** | Signed, printable certificate for every erase, with your shop's name, logo and signer code, and a QR code anyone can check at [sanjaiy003.github.io/nil/verify.html](https://sanjaiy003.github.io/nil/verify.html). |

Every result is graded honestly. *Verified*: every addressable area was erased and checked. *Best-effort*: everything software can reach was erased and checked, but flash memory keeps spare areas no software can reach. Wording follows NIST SP 800-88 Rev. 2.

Nil sends nothing about you or your devices anywhere. It only goes online for its own updates.

## Building it yourself

- Windows: `build.bat`
- macOS / Linux: `./build.sh` (Mac helpers: `./ci/mac-tools.sh` first)
- Nil Boot image: `sudo ./boot/build.sh all` on Ubuntu

Pushing a tag such as `v0.5.0` builds everything on GitHub and publishes a signed release (see `.github/workflows/build.yml`). The release key stays private, as the repository secret `NIL_RELEASE_KEY`.
