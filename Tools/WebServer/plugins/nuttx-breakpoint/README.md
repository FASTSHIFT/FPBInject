# nuttx-breakpoint

Software breakpoints via hot-patch wrappers: a generated wrapper pauses the
calling thread at the target function entry, the host inspects the scene with
the existing `mem-read` / `exec` CLI, then releases the thread.

## Actions (each command returns a single JSON)

```bash
fpbinject plugin run nuttx-breakpoint --action set --target blink_cb [--auto_resume 30]
fpbinject plugin run nuttx-breakpoint --action wait --id <id> [--timeout 60]
fpbinject plugin run nuttx-breakpoint --action status --id <id>
# inspect with the existing CLI: fpbinject mem-read ... / exec ...
fpbinject plugin run nuttx-breakpoint --action resume --id <id>
fpbinject plugin run nuttx-breakpoint --action remove --id <id>
fpbinject plugin run nuttx-breakpoint --action list
```

State machine: `armed -> paused -> resumed -> (removed)`. Sessions live in
`~/.fpbinject/bp-sessions/<id>.json` (override with `session_dir`). Flag
addresses (`paused/resume/hits/inside`) are announced by the patch on its
first hit via a `BPADDR` serial line and persisted into the session file.

## Safety invariants (device-verified)

- `remove` always writes `resume=1` first, then drains through
  `ctx.safe_unpatch(inside_addr=...)`; unpatching while a thread is inside
  the patch panics the device. On `unsafe_state` the session file is kept
  so removal can be retried.
- Signatures are never guessed: `cmd_*` nsh builtins use
  `(void *vtbl, int argc, char **argv)`, `fl_cmd_*` uses `(void *, void *)`,
  anything else needs a DWARF prototype or an explicit `signature` param
  (`no_signature` otherwise).
- The pause loop calls `usleep(1000)` (address resolved from the ELF) so
  lower-priority tasks keep running; a missing `usleep` symbol rejects `set`.
- The patch auto-resumes after `auto_resume` seconds (default 30) even if
  the host disappears; the original function always runs afterwards.
- `fl_cmd_*` targets are called by the fl console task itself: pausing them
  locks the inspection channel, so they are rejected unless
  `allow_console_target=true` (which emits a warning step).
- fl commands go through `ctx.fl_oneshot`, never `exec "fl ..."` (watchdog).