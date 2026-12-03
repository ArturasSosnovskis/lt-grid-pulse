import pytest
from lt_grid_pulse.utils.api_call_retry import get_with_retry


@pytest.mark.parametrize("max_attempts", [0, -1])
def test_get_with_retry_invalid_max_attempts(max_attempts):
    with pytest.raises(ValueError, match="max_attempts"):
        get_with_retry(url="", max_attempts=max_attempts)
