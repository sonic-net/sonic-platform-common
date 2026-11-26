"""Named scale factors for :class:`NumberRegField`.

``NumberRegField.decode()`` returns ``raw / scale``. Names below encode the
*raw LSB* and the *target unit* of the decoded float, so a reader can tell
at a glance which unit the field ends up in.

Convention: ``SCALE_<RAW_LSB>_TO_<DECODED_UNIT>``.

Multiple fields can share the same numeric value with different semantics
(e.g. ``SCALE_100UV_TO_V`` and a 100 uA per LSB current decoded in A are
both ``10000.0``); use the name that matches the field's physical quantity,
not the number.
"""

# ---------- Current ----------
# Raw stored as 1 uA per LSB, decoded in mA
# (NVIDIA CPO ELS laser MPD on CDB 0x9018).
SCALE_UA_TO_MA = 1000.0

# ---------- Voltage ----------
# Raw stored as 100 uV per LSB, decoded in V
# (NVIDIA CPO ELS voltage and thresholds on pages 0x00/0x02).
SCALE_100UV_TO_V = 10000.0

# Raw stored as 5 mV per LSB, decoded in mV
# (NVIDIA CPO ELS laser + TEC health values on CDB 0x9018).
SCALE_5MV_TO_MV = 0.2

# ---------- Module power ----------
# Raw stored as 0.1 W per LSB, decoded in W
# (NVIDIA CPO ELS module power on CDB 0x9018).
SCALE_0P1W_TO_W = 10.0

# ---------- Temperature ----------
# Raw stored as 1/256 deg C per LSB (signed int16, aka Q8.8 fixed-point:
# upper byte = integer deg C, lower byte = fractional deg C in 1/256 steps),
# decoded in deg C (NVIDIA CPO ELS custom monitor value and thresholds on
# pages 0x00/0x02).
SCALE_1_OVER_256C_TO_C = 256.0
