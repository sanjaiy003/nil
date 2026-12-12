#!/bin/bash
# Builds nil-boot.iso: a bootable Ubuntu-based live system that runs Nil full screen.
# Boots on BIOS and UEFI laptops, including with Secure Boot on (uses Ubuntu's signed shim, grub and kernel).
# Run as root on Ubuntu 24.04:   sudo ./boot/build.sh            (stage: all)
#                                 sudo ./boot/build.sh base       (only the base system, cached)
#                                 sudo ./boot/build.sh iso        (re-pack Nil + image, reuses base)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(dirname "$HERE")"
WORK="${NIL_BOOT_WORK:-/var/tmp/nil-boot}"; CH="$WORK/chroot"; IMG="$WORK/image"
OUT="${NIL_BOOT_OUT:-$ROOT/dist/nil-boot.iso}"
MIRROR="${MIRROR:-http://archive.ubuntu.com/ubuntu}"
STAGE="${1:-all}"
export DEBIAN_FRONTEND=noninteractive

host_tools() {
  apt-get install -y --no-install-recommends debootstrap squashfs-tools xorriso mtools dosfstools \
    grub-pc-bin grub-efi-amd64-bin grub-efi-amd64-signed shim-signed grub-common >/dev/null
}

in_chroot() { chroot "$CH" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive "$@"; }

base() {
  [ -f "$CH/.nil-base-done" ] && { echo "base system already built"; return; }
  rm -rf "$CH"; mkdir -p "$CH"
  debootstrap --variant=minbase --arch=amd64 noble "$CH" "$MIRROR"
  cat > "$CH/etc/apt/sources.list" <<SRC
deb $MIRROR noble main restricted universe
deb $MIRROR noble-updates main restricted universe
deb $MIRROR noble-security main restricted universe
SRC
  mount --bind /dev "$CH/dev"; mount -t proc proc "$CH/proc"; mount -t sysfs sys "$CH/sys"
  trap 'umount -lf "$CH/dev" "$CH/proc" "$CH/sys" 2>/dev/null || true' EXIT
  echo nil-boot > "$CH/etc/hostname"
  in_chroot apt-get update
  in_chroot apt-get install -y --no-install-recommends \
    linux-image-generic casper systemd-sysv dbus udev kmod \
    python3 python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 python3-cryptography \
    cage seatd libgl1-mesa-dri fonts-dejavu-core \
    smartmontools nvme-cli hdparm util-linux parted dosfstools exfatprogs ntfs-3g \
    pciutils usbutils ca-certificates
  in_chroot apt-get clean
  rm -rf "$CH/var/lib/apt/lists/"*
  umount -lf "$CH/dev" "$CH/proc" "$CH/sys"; trap - EXIT
  touch "$CH/.nil-base-done"
}

install_nil() {
  rm -rf "$CH/opt/nil"; mkdir -p "$CH/opt/nil"
  cp -r "$ROOT/nil" "$ROOT/ui" "$ROOT/main.py" "$ROOT/boot/boot_ui.py" "$CH/opt/nil/"
  # QR codes on certificates: the qrcode package is pure Python, so it simply travels with Nil
  cp -r "$(python3 -c 'import os, qrcode; print(os.path.dirname(qrcode.__file__))')" "$CH/opt/nil/"
  find "$CH/opt/nil" -name __pycache__ -prune -exec rm -rf {} +
  # Log straight into Nil on tty1, full screen, no desktop.
  mkdir -p "$CH/etc/systemd/system/getty@tty1.service.d"
  cat > "$CH/etc/systemd/system/getty@tty1.service.d/autologin.conf" <<UNIT
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --noclear %I \$TERM
UNIT
  cat > "$CH/root/.profile" <<'PROF'
if [ "$(tty)" = "/dev/tty1" ]; then
  export XDG_RUNTIME_DIR=/run/user/0 WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 LIBGL_ALWAYS_SOFTWARE=1
  export WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_DMABUF_RENDERER=1
  mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
  while true; do
    cage -s -- python3 /opt/nil/boot_ui.py >>/var/log/nil.log 2>&1
    echo "Nil closed. Restarting in 3 s (Ctrl+C for a shell)…"; sleep 3
  done
fi
PROF
  in_chroot systemctl enable seatd >/dev/null 2>&1 || true
  echo "root:nil" | in_chroot chpasswd
}

pack() {
  rm -rf "$IMG"; mkdir -p "$IMG"/{casper,boot/grub,EFI/boot,.disk}
  cp "$CH"/boot/vmlinuz-* "$IMG/casper/vmlinuz"
  cp "$CH"/boot/initrd.img-* "$IMG/casper/initrd"
  mksquashfs "$CH" "$IMG/casper/filesystem.squashfs" -noappend -comp zstd -Xcompression-level 15 \
    -e boot -e .nil-base-done -wildcards -e 'var/cache/apt/archives/*.deb' >/dev/null
  printf "%s" "$(du -sx --block-size=1 "$CH" | cut -f1)" > "$IMG/casper/filesystem.size"
  echo "Nil Boot $(date +%Y.%m.%d)" > "$IMG/.disk/info"
  cat > "$IMG/boot/grub/grub.cfg" <<'CFG'
search --no-floppy --set=root --file /.disk/info
set timeout=5
set default=0
insmod all_video
set gfxpayload=keep
menuentry "Nil — erase this computer's drives" {
  linux /casper/vmlinuz boot=casper toram quiet splash nomodeset fsck.mode=skip ---
  initrd /casper/initrd
}
menuentry "Nil — compatibility mode (try if the screen stays black)" {
  linux /casper/vmlinuz boot=casper toram nomodeset vga=788 noapic acpi=off fsck.mode=skip ---
  initrd /casper/initrd
}
menuentry "Nil — without copying to memory (slow computers with little RAM)" {
  linux /casper/vmlinuz boot=casper quiet nomodeset fsck.mode=skip ---
  initrd /casper/initrd
}
CFG
  # UEFI + Secure Boot: Ubuntu's signed shim -> signed grub -> signed kernel.
  cp /usr/lib/shim/shimx64.efi.signed.latest "$IMG/EFI/boot/bootx64.efi" 2>/dev/null || cp /usr/lib/shim/shimx64.efi.signed "$IMG/EFI/boot/bootx64.efi"
  cp /usr/lib/shim/mmx64.efi "$IMG/EFI/boot/mmx64.efi"
  cp /usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed "$IMG/EFI/boot/grubx64.efi"
  dd if=/dev/zero of="$WORK/efi.img" bs=1M count=10 status=none
  mkfs.vfat -n NILEFI "$WORK/efi.img" >/dev/null
  mmd -i "$WORK/efi.img" ::/EFI ::/EFI/boot
  mcopy -i "$WORK/efi.img" "$IMG/EFI/boot/bootx64.efi" "$IMG/EFI/boot/mmx64.efi" "$IMG/EFI/boot/grubx64.efi" ::/EFI/boot/
  # BIOS: grub El Torito image.
  grub-mkstandalone -O i386-pc --format=i386-pc --output="$WORK/core.img" \
    --install-modules="linux normal iso9660 biosdisk memdisk search tar ls all_video gfxterm" \
    --modules="linux normal iso9660 biosdisk search" --locales="" --fonts="" \
    "boot/grub/grub.cfg=$IMG/boot/grub/grub.cfg"
  cat /usr/lib/grub/i386-pc/cdboot.img "$WORK/core.img" > "$IMG/boot/grub/bios.img"
  mkdir -p "$(dirname "$OUT")"
  xorriso -as mkisofs -iso-level 3 -full-iso9660-filenames -volid NILBOOT \
    -eltorito-boot boot/grub/bios.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
    --grub2-mbr /usr/lib/grub/i386-pc/boot_hybrid.img \
    -append_partition 2 0xef "$WORK/efi.img" -appended_part_as_gpt \
    -eltorito-alt-boot -e '--interval:appended_partition_2:all::' -no-emul-boot \
    -output "$OUT" "$IMG" 2>&1 | grep -v "^xorriso : UPDATE" || true
  ls -la "$OUT"; sha256sum "$OUT" | tee "$OUT.sha256"
}

case "$STAGE" in
  base) host_tools; base ;;
  iso)  host_tools; install_nil; pack ;;
  all)  host_tools; base; install_nil; pack ;;
esac
