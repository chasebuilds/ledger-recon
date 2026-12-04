from ledger_recon.normalize import normalize, similarity


def test_strips_processor_noise_and_store_numbers():
    assert normalize("SQ *JOES COFFEE 0423") == ("joes", "coffee")
    assert normalize("PAYPAL *ADOBE INC") == ("adobe",)
    assert normalize("POS DEBIT HOME DEPOT #4521") == ("home", "depot")
    assert normalize("TST* CORNER BAKERY 112") == ("corner", "bakery")
    assert normalize("CHECKCARD OFFICE DEPOT 5172") == ("office", "depot")
    assert normalize("AMZN MKTP US*2K31") == ("amazon",)
    assert normalize("STARBUCKS 00123 SEATTLE WA") == ("starbucks", "seattle")


def test_similarity_matches_variants():
    assert similarity("SQ *JOES COFFEE 0423", "Joe's Coffee") == 1.0
    assert similarity("TST* CORNER BAKERY 9752", "Conrer Bakery") > 0.8  # typo in the books
    assert similarity("GUSTO PAYROLL 0315 PPD", "Gusto Payroll") == 1.0
    assert similarity("SQUARE INC DEPOSIT 8437", "Square card sales") >= 0.5


def test_similarity_rejects_unrelated():
    assert similarity("SHELL OIL 57444", "Adobe") < 0.3
    assert similarity("COMCAST CABLE 8774", "City Water Utility") < 0.3
    assert similarity("", "Adobe") == 0.0
