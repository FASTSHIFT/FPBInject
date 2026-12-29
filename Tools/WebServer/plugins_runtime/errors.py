"""Stable error contract for plugins (AI-parseable error_code enum)."""


class PluginError(Exception):
    """A plugin failure with a stable machine-readable code.

    Codes: bad_manifest, unknown_plugin, bad_params, confirmation_required,
    no_device, no_elf, no_slots, ambiguous_symbol, symbol_not_found,
    no_signature, inject_failed, device_error, timeout, aborted,
    unsafe_state, no_prompt, verify_failed, needs_server, plugin_error.
    """

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
