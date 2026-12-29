# mpu-guard

Install a temporary MPU guard region to turn silent memory corruption into an
explicit MemManage fault. **Never overwrites in-use regions**: it scans every
region's RASR.ENABLE and picks a free index (or an explicit free one).

```bash
fpbinject plugin run mpu-guard --yes --action inventory
fpbinject plugin run mpu-guard --yes --action install --addr 0x0 --size 32 --access no-access
fpbinject plugin run mpu-guard --yes --action status --id mg-xxxxxxxx
fpbinject plugin run mpu-guard --yes --action remove --id mg-xxxxxxxx
```

Notes:
- `size` must be a power of two >= 32 and `addr` aligned to it.
- A guarded access faults the device (the point); NuttX may panic/reboot, so a
  session can disappear after a real hit. Pair with a fault decoder.
- Host mem-write issues no DSB/ISB; the plugin forces a context sync (exec)
  after programming and reads RASR back to confirm.
- RNR is saved/restored; remove disables the region and restores RNR.
