"""气象输入与模拟数据。"""

from unittest import mock

import numpy as np
import pandas as pd
import pytest

from ele_trading.data_provider.weather_io import (
    make_sample_weather_dataset,
    NetCDFToJSON,
    WeatherMongoClient,
    WeatherMongoReader,
    WeatherSimulator,
    get_real_for_points,
)


class TestMakeSampleData:
    def test_dataset_shape(self, sample_dataset):
        ds = sample_dataset
        assert "t_avg" in ds
        assert "rh" in ds
        assert "ssrd" in ds
        assert "ws" in ds
        assert "wd" in ds
        assert "pre" in ds
        assert ds["t_avg"].shape == (24, ds.sizes["lat"], ds.sizes["lon"])

    def test_dataset_units(self, sample_dataset):
        ds = sample_dataset
        assert ds["t_avg"].attrs["units"] == "°C"
        assert ds["rh"].attrs["units"] == "%"

    def test_temperature_range(self, sample_dataset):
        t = sample_dataset["t_avg"].values
        assert -30 < t.min() < 50
        assert t.max() > t.min()

    def test_solar_zero_at_night(self, sample_dataset):
        """夜间（hour 0-5）太阳辐射应为 0。"""
        ds = sample_dataset
        night_ssrd = ds["ssrd"].isel(time=slice(0, 6))
        # 夜间辐照接近 0（可能有极小噪声因为 clip 0 边界）
        assert np.all(night_ssrd.values <= 1.0)

    def test_load_data_shape(self, sample_load):
        assert "datetime" in sample_load.columns
        assert "value" in sample_load.columns
        assert len(sample_load) == 720

    def test_load_data_range(self, sample_load):
        assert sample_load["value"].min() > 0
        assert sample_load["value"].max() < 20000

    def test_reproducibility(self):
        ds1 = make_sample_weather_dataset(seed=42)
        ds2 = make_sample_weather_dataset(seed=42)
        np.testing.assert_array_equal(ds1["t_avg"].values, ds2["t_avg"].values)


class TestNetCDFToJSON:
    def test_init_with_dataset(self, sample_dataset):
        parser = NetCDFToJSON(dataset=sample_dataset)
        assert parser.ds is sample_dataset

    def test_init_without_args_raises(self):
        with pytest.raises(ValueError, match="必须提供"):
            NetCDFToJSON()

    def test_extract_units(self, sample_dataset):
        parser = NetCDFToJSON(dataset=sample_dataset)
        units = parser.extract_units()
        assert units["t_avg"] == "°C"
        assert units["rh"] == "%"

    def test_to_dataframe(self, sample_dataset):
        parser = NetCDFToJSON(dataset=sample_dataset)
        df = parser.to_dataframe()
        assert isinstance(df, pd.DataFrame)
        assert "t_avg" in df.columns
        assert "lat" in df.columns
        assert "lon" in df.columns

    def test_to_json_records(self, sample_dataset):
        parser = NetCDFToJSON(dataset=sample_dataset)
        records = parser.to_json_records()
        assert isinstance(records, list)
        assert isinstance(records[0], dict)

    def test_to_api_format(self, sample_dataset):
        parser = NetCDFToJSON(dataset=sample_dataset)
        result = parser.to_api_format()
        assert "data" in result
        assert "units" in result
        assert len(result["data"]) > 0


class TestWeatherMongoClient:
    def test_init_builds_uri(self):
        with mock.patch("ele_trading.data_provider.weather_io.MongoClient"):
            client = WeatherMongoClient(
                host="testhost", port=12345, database="testdb",
                username="user", password="***",
            )
            assert "testhost:12345" in client.uri
            assert "testdb" in client.uri

    def test_find_to_df_empty(self):
        with mock.patch("ele_trading.data_provider.weather_io.MongoClient"):
            client = WeatherMongoClient()
            client.db = mock.MagicMock()
            client.db["test_coll"].find.return_value = []
            df = client.find_to_df("test_coll")
            assert df.empty

    def test_find_to_df_drops_id(self):
        with mock.patch("ele_trading.data_provider.weather_io.MongoClient"):
            client = WeatherMongoClient()
            client.db = mock.MagicMock()
            client.db["test_coll"].find.return_value = [
                {"_id": "abc", "lat": 40.0, "val": 1.0}
            ]
            df = client.find_to_df("test_coll")
            assert "_id" not in df.columns
            assert "lat" in df.columns

    def test_find_to_json_default_no_id(self):
        with mock.patch("ele_trading.data_provider.weather_io.MongoClient"):
            client = WeatherMongoClient()
            client.db = mock.MagicMock()
            client.db["test_coll"].find.return_value = []
            result = client.find_to_json("test_coll")
            assert result == []


class TestWeatherMongoReader:
    def test_connect_false_skips_connection(self):
        reader = WeatherMongoReader(connect=False)
        assert reader.client is None
        assert reader.db is None

    def test_query_methods_build_correct_queries(self):
        reader = WeatherMongoReader(connect=False)
        reader.db = mock.MagicMock()
        # MagicMock chain 自动支持 .find().sort().limit()
        result = reader.get_real_by_point_and_time(40.0, 111.0, 2024010100, 2024013123)
        assert isinstance(result, pd.DataFrame)


class TestWeatherSimulator:
    def test_init_creates_dataset(self):
        sim = WeatherSimulator(seed=42)
        assert sim._ds is not None

    def test_get_real_by_point_and_time(self):
        sim = WeatherSimulator(seed=42)
        df = sim.get_real_by_point_and_time(40.0, 111.0, 2024010100, 2024013123)
        assert not df.empty
        assert "t_avg" in df.columns
        assert "datatime" in df.columns

    def test_get_real_by_point_and_time_v2(self):
        sim = WeatherSimulator(seed=42)
        df = sim.get_real_by_point_and_time_v2(40.0, 111.0, 2024010100, 2024013123)
        assert not df.empty

    def test_get_forecast_by_areacode_and_time(self):
        sim = WeatherSimulator(seed=42)
        df = sim.get_forecast_by_areacode_and_time(
            "101080101", "2024-01-01 00:00:00", "2024-01-07 23:00:00"
        )
        assert not df.empty
        assert "areacode" in df.columns

    def test_get_forecast_multi_areacode(self):
        sim = WeatherSimulator(seed=42)
        df = sim.get_forecast_by_multi_areacode_and_time(
            ["101080101", "101080201"],
            "2024-01-01 00:00:00", "2024-01-07 23:00:00",
            limit=50000,
        )
        assert not df.empty
        assert df["areacode"].nunique() == 2

    def test_get_real_for_points(self):
        sim = WeatherSimulator(seed=42)
        df_points = pd.DataFrame({
            "lat": [40.8, 41.0],
            "lon": [111.7, 114.1],
            "areacode": ["A1", "A2"],
        })
        df = get_real_for_points(sim, df_points, 2024010100, 2024013123)
        assert not df.empty
        assert df["lat"].nunique() <= 2
