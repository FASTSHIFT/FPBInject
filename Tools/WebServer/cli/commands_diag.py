"""Serial diagnostics commands (test-serial, doctor) for the FPB CLI.

Kept in its own module so cli.fpb_cli stays under the file-size limit. The
methods are mixed into :class:`FPBCLI` and rely on its attributes (``_proxy``,
``_fpb``) and helpers (``output_json``, ``output_error``, ``_require_device``).
"""


class DiagCommandsMixin:
    """Probe the serial link and turn the result into tuning advice."""

    def test_serial(
        self,
        start_size: int = 16,
        max_size: int = 4096,
        timeout: float = 2.0,
        trials: int = 8,
        min_success_rate: float = 1.0,
    ) -> None:
        """Test serial throughput to find max single-transfer size."""
        try:
            if self._proxy:
                self.output_json(
                    self._proxy.test_serial(
                        start_size, max_size, timeout, trials, min_success_rate
                    )
                )
                return

            self._require_device()
            with self._fpb.fl_session():
                out = self._fpb.test_serial_throughput(
                    start_size=start_size,
                    max_size=max_size,
                    timeout=timeout,
                    trials=trials,
                    min_success_rate=min_success_rate,
                )
            self.output_json(out)
        except Exception as e:
            self.output_error(f"Serial test failed: {str(e)}", e)

    @staticmethod
    def _doctor_suggestions(result: dict) -> list:
        """Turn a test-serial result into copy-paste tuning suggestions.

        Returns a list of {reason, command, params} dicts. Pure/static so it
        can be unit tested without a device.
        """
        suggestions = []
        if not result or not result.get("success"):
            return suggestions

        # PC->device fragmentation needed (slow/lossy serial driver).
        if result.get("fragment_needed"):
            fsize = result.get("recommended_fragment_size", 64)
            fdelay = result.get("recommended_fragment_delay", 0.005)
            suggestions.append(
                {
                    "reason": "PC->device serial loss detected; fragment TX writes",
                    "params": {
                        "serial-tx-fragment-size": fsize,
                        "serial-tx-fragment-delay": fdelay,
                    },
                    "command": (
                        f"--serial-tx-fragment-size {fsize} "
                        f"--serial-tx-fragment-delay {fdelay}"
                    ),
                }
            )

        # Recommended chunk sizes from the probe.
        up = result.get("recommended_upload_chunk_size")
        if up:
            suggestions.append(
                {
                    "reason": "use the probed max reliable upload chunk size",
                    "params": {"upload-chunk-size": up},
                    "command": f"--upload-chunk-size {up}",
                }
            )
        down = result.get("recommended_download_chunk_size")
        if down:
            suggestions.append(
                {
                    "reason": "use the probed max reliable download chunk size",
                    "params": {"download-chunk-size": down},
                    "command": f"--download-chunk-size {down}",
                }
            )
        return suggestions

    def doctor(
        self,
        start_size: int = 16,
        max_size: int = 512,
        timeout: float = 2.0,
        trials: int = 8,
    ) -> None:
        """Diagnose serial reliability and print copy-paste tuning commands.

        Runs the throughput probe, then translates its recommendations into
        ready-to-use flags so a serial-loss situation has an obvious next step.
        """
        try:
            if self._proxy:
                result = self._proxy.test_serial(
                    start_size, max_size, timeout, trials, 1.0
                )
            else:
                self._require_device()
                with self._fpb.fl_session():
                    result = self._fpb.test_serial_throughput(
                        start_size=start_size,
                        max_size=max_size,
                        timeout=timeout,
                        trials=trials,
                        min_success_rate=1.0,
                    )

            suggestions = self._doctor_suggestions(result)
            combined = " ".join(s["command"] for s in suggestions).strip()
            self.output_json(
                {
                    "success": bool(result.get("success")),
                    "probe": result,
                    "suggestions": suggestions,
                    "apply_command": combined,
                    "hint": (
                        "re-run your transfer with: " + combined
                        if combined
                        else "serial looks healthy; no tuning needed"
                    ),
                }
            )
        except Exception as e:
            self.output_error(f"doctor failed: {str(e)}", e)
