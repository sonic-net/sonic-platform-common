"""
    page01_cdb.py

    CDB-side fields on CMIS Page 01h: CDB advertisement byte at offset 163.
"""

from .page import CmisPage
from .....fields.xcvr_field import NumberRegField, RegBitsField
from .....fields import cdb_consts


class CdbAdvertisingPage(CmisPage):
    """Page 01h fields relevant to CDB: CdbMaxPagesEPL (byte 163, bits 3:0)."""

    def __init__(self, codes):
        super().__init__(codes, page=0x01, bank=0)

        self.fields[cdb_consts.CDB_ADVER_FIELD] = [
            NumberRegField(
                cdb_consts.CDB_MAX_PAGES_EPL, self.getaddr(163),
                RegBitsField(cdb_consts.CDB_MAX_PAGES_EPL, bitpos=0, size=4),
            ),
        ]
