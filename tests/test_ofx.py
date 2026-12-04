from datetime import date
from decimal import Decimal

from ledger_recon.generator import generate
from ledger_recon.money import total
from ledger_recon.ofx import parse_ofx, write_ofx

SGML = """OFXHEADER:100
DATA:OFXSGML
VERSION:102

<OFX>
<BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD
<BANKACCTFROM><BANKID>1<ACCTID>9876<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20260301<DTEND>20260331
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260305120000.000[-5:EST]<TRNAMT>-42.10<FITID>A1
<NAME>SQ *JOES COFFEE 0423<MEMO>Tom &amp; Jerry's
</STMTTRN>
<STMTTRN><TRNTYPE>CHECK<DTPOSTED>20260307<TRNAMT>-2400.00<FITID>A2<CHECKNUM>1001
<NAME>CHECK 1001
</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260309<TRNAMT>1,234.56<FITID>A3<NAME>ACME CORP<MEMO>
</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>8792.46<DTASOF>20260331</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""

XML = """<?xml version="1.0" encoding="UTF-8"?>
<?OFX OFXHEADER="200" VERSION="220"?>
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS>
<BANKTRANLIST><DTSTART>20260301</DTSTART><DTEND>20260331</DTEND>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260305</DTPOSTED><TRNAMT>-42.10</TRNAMT><FITID>X1</FITID>
<NAME>PAYPAL *ADOBE</NAME><MEMO></MEMO></STMTTRN>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20260306</DTPOSTED><TRNAMT>99.00</TRNAMT><FITID>X2</FITID>
<NAME>INTEREST</NAME></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>1056.90</BALAMT><DTASOF>20260331</DTASOF></LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""


def test_sgml_statement():
    st = parse_ofx(SGML)
    assert [t.id for t in st.transactions] == ["A1", "A2", "A3"]
    a1, a2, a3 = st.transactions
    assert a1.date == date(2026, 3, 5) and a1.amount == Decimal("-42.10")
    assert a1.memo == "Tom & Jerry's"
    assert a2.check_no == "1001" and a2.amount == Decimal("-2400.00")
    assert a3.amount == Decimal("1234.56") and a3.memo == ""
    assert st.ledger_balance == Decimal("8792.46")
    assert st.start == date(2026, 3, 1) and st.end == date(2026, 3, 31)
    assert st.account == "9876"


def test_xml_statement():
    st = parse_ofx(XML)
    assert [t.payee for t in st.transactions] == ["PAYPAL *ADOBE", "INTEREST"]
    assert st.transactions[1].amount == Decimal("99.00")
    assert st.ledger_balance == Decimal("1056.90")


def test_round_trip_matches_generator():
    sc = generate(3)
    text = write_ofx(sc.bank, sc.opening + total(sc.bank), sc.start, sc.end)
    st = parse_ofx(text)
    assert [(t.id, t.date, t.amount) for t in st.transactions] == [(t.id, t.date, t.amount) for t in sc.bank]
    assert st.ledger_balance == sc.opening + total(sc.bank)


def test_missing_ofx_root_raises():
    import pytest

    with pytest.raises(ValueError):
        parse_ofx("not an ofx file")
