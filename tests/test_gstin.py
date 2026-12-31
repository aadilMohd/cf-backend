from app.services.business.gstin import gstin_checksum_char, is_valid_gstin, is_valid_pan


def test_known_real_gstins_validate():
    assert is_valid_gstin("27AAPFU0939F1ZV")
    assert is_valid_gstin("29AAGCB7383J1Z4")


def test_bad_checksum_rejected():
    assert not is_valid_gstin("27AAPFU0939F1ZX")


def test_wrong_length_rejected():
    assert not is_valid_gstin("27AAPFU0939F1Z")


def test_unknown_state_code_rejected():
    base = "50AAPFU0939F1Z"
    assert not is_valid_gstin(base + gstin_checksum_char(base))


def test_pan_format():
    assert is_valid_pan("AAPFU0939F")
    assert not is_valid_pan("AAPFU09390")