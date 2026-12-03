from datetime import datetime, timezone
from typer.testing import CliRunner
from lt_grid_pulse import cli

runner = CliRunner()
CREATED_UTC = datetime(2026, 12, 2, 17, 17, 34, tzinfo=timezone.utc)


def fake_fetch_forecast(place_code):
    rows = [
        {
            "place_code": place_code,
            "forecast_created_utc": CREATED_UTC,
            "ts_utc": datetime(2026, 12, 2, 18, tzinfo=timezone.utc),
            "airTemperature": 1.0,
        }
    ]
    return rows, []


def test_meteo_forecast_writes_file_named_by_creation_time(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "fetch_forecast", fake_fetch_forecast)
    monkeypatch.setattr(cli, "METEO_PAUSE_BETWEEN_REQUESTS", 0)
    out = tmp_path / "new_dir" / "meteo_forecast.parquet"

    result = runner.invoke(cli.app, ["meteo-forecast", "--out", str(out)])

    assert result.exit_code == 0
    expected = tmp_path / "new_dir" / "meteo_forecast_20261202T171734Z.parquet"
    assert expected.exists()
    assert not out.exists()
    assert "5 requests" in result.output


def test_meteo_forecast_fails_when_no_good_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "fetch_forecast", lambda place_code: ([], []))
    monkeypatch.setattr(cli, "METEO_PAUSE_BETWEEN_REQUESTS", 0)

    result = runner.invoke(
        cli.app, ["meteo-forecast", "--out", str(tmp_path / "f.parquet")]
    )

    assert result.exit_code == 1
    assert "nothing written" in result.output
    assert list(tmp_path.iterdir()) == []
