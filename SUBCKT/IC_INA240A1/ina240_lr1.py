"""Move the lower output limit of TI's INA240A1 model to ground.

In TI's file the limiter in GBW_SLEW_INA240A1 starts 0.1 V above ground.
"""

import hashlib

ORIGINAL_SHA256 = (
    "aa16f4a9bab8f769dd234e825cda6bb90865b69bd977c94f2560bf1eeaea6c21"
)
OLD_NAME = b".SUBCKT INA240A1 OUT INP INN REF1 REF2 VCC GND"
NEW_NAME = b".SUBCKT INA240A1_ESIM_LR1 OUT INP INN REF1 REF2 VCC GND"
OLD_LIMIT = b"E2 N2 0 VALUE = {V(VEE,0) + 0.1}"
NEW_LIMIT = b"E2 N2 0 VALUE = {V(VEE,0)}"
HEADER = (
    b"* INA240A1_ESIM_LR1 for eSim: lower-rail anchor at ground.\r\n"
    b"* Derived locally from the TI v2.0 model. Do not redistribute.\r\n"
)


def derive(original):
    """Return the corrected model from the bytes of TI's file."""
    if hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("This is not the supported TI INA240A1 model (v2.0)")
    return HEADER + original.replace(OLD_NAME, NEW_NAME).replace(
        OLD_LIMIT, NEW_LIMIT
    )
