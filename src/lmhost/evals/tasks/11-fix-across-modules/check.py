from checklib import fail, hidden_tests, require_unchanged, run

hidden_tests()
require_unchanged("tests/test_cart.py")
if run("-m", "unittest", "-q", "tests.test_cart").returncode:
    fail("tests/test_cart.py fails")
