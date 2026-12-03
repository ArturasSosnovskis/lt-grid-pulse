import httpx
import time


def get_with_retry(
    url: str,
    params: dict[str, str] | None = None,
    max_attempts: int = 5,
    retry_time: float = 1,
    timeout: float = 2,
) -> httpx.Response:
    """GET API call retry wrapper.

    Attempts retries when NetworkError, TimeoutException or 429, 5xx status codes are returned.
    Wait time between calls is doubled on each unsuccessful call.
    For other 4xx raises error straight away, no retries.
    When all attempts fail, raise last error.
    Returns the response."""

    attempts = 0
    last_error = None
    if max_attempts <= 0:
        raise ValueError("max_attempts should be at least 1.")

    while attempts < max_attempts:
        try:
            r = httpx.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            break

        except (httpx.NetworkError, httpx.TimeoutException) as exc:
            print(f"Attempt {attempts + 1}: network issue ({exc}), retrying...")
            last_error = exc

        except httpx.HTTPStatusError as exc:
            if exc.response.is_client_error and exc.response.status_code != 429:
                raise
            print(
                f"Attempt {attempts + 1}: got {exc.response.status_code}, retrying..."
            )
            last_error = exc

        attempts += 1
        if attempts == max_attempts:
            raise last_error
        time.sleep(retry_time)
        retry_time *= 2
    return r
