import inspect

import pytest

from patient_caller import dialer


@pytest.mark.parametrize(
    "number",
    ["+18054398008", "18054398008", "8054398008", "+1 (805) 439-8008", "805-439-8008"],
)
def test_allowed_number_in_any_format(number):
    assert dialer.assert_allowed(number) == "+18054398008"


@pytest.mark.parametrize(
    "number",
    [
        "+18054398009",      # one digit off
        "+15551234567",      # some other US number
        "+447700900123",     # international
        "+180543980080",     # extra digit appended
        "911",
        "",
    ],
)
def test_other_numbers_refused(number):
    with pytest.raises(PermissionError):
        dialer.assert_allowed(number)


def test_place_call_takes_no_number_argument():
    # The dial target must come only from the hard-coded constant.
    assert list(inspect.signature(dialer.place_call).parameters) == ["ctx"]
