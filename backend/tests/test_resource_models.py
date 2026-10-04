"""Reject ambiguous band calibration and inconsistent InSAR metadata."""
import pytest
from pydantic import ValidationError
from app.resource_models import NdviInput, InsarInput, InsarAnomalyInput, ThresholdInput, ClipInput

SOURCE = {"kind": "raster", "id": "synthetic"}

@pytest.mark.parametrize("fields", [
    {"red_band": 1, "nir_band": 1}, {"quality_band": 1},
    {"quality_band": 2}, {"quality_band": 3, "quality_values": []},
    {"red_band": True}, {"nir_band": "2"}, {"red_band": 0},
    {"red_scale": 0}, {"nir_scale": -1}, {"red_scale": float("nan")},
    {"nir_offset": float("inf")}, {"red_offset": True}, {"nir_scale": ".1"},
    {"quality_values": [True]}, {"quality_values": [1.0]},
    {"quality_values": [-1]}, {"quality_values": [256]}, {"quality_values": [4]*33},
])
def test_ndvi_rejects_invalid_inputs(fields):
    with pytest.raises(ValidationError):
        NdviInput(source=SOURCE, **fields)

def test_ndvi_calibration_and_quality_are_explicit():
    data = NdviInput(source=SOURCE, quality_band=3, quality_values=[4, 5],
                     red_scale=.0001, red_offset=-.1, nir_scale=.0001, nir_offset=0)
    assert data.quality_values == [4, 5]
    assert data.red_offset == -.1

@pytest.mark.parametrize("quantity,unit", [
    ("velocity", "mm/year"), ("velocity", "m/year"),
    ("displacement", "mm"), ("displacement", "m"),
])
@pytest.mark.parametrize("direction", ["toward", "away"])
def test_insar_accepts_consistent_quantity_units_and_sign(quantity, unit, direction):
    data = InsarInput(source=SOURCE, quantity=quantity, unit=unit,
                      positive_direction=direction, reference="stable reference pixel")
    assert data.positive_direction == direction

@pytest.mark.parametrize("fields", [
    {"quantity": "velocity", "unit": "mm"},
    {"quantity": "displacement", "unit": "m/year"},
    {"positive_direction": "positive"}, {"reference": "  "},
    {"reference": ""}, {"unit": "cm/year"},
])
def test_insar_rejects_ambiguous_metadata(fields):
    payload = dict(source=SOURCE, quantity="velocity", unit="mm/year",
                   positive_direction="toward", reference="stable reference")
    payload.update(fields)
    with pytest.raises(ValidationError):
        InsarInput(**payload)

@pytest.mark.parametrize("threshold", [0, -1, True, "5", float("inf"), float("nan")])
def test_insar_anomaly_requires_finite_positive_numeric_threshold(threshold):
    with pytest.raises(ValidationError):
        InsarAnomalyInput(source=SOURCE, quantity="velocity", unit="mm/year",
                         positive_direction="away", reference="stable pixel",
                         absolute_threshold_mm=threshold)

@pytest.mark.parametrize("fields", [
    {"minimum": 2, "maximum": 1},
    {"minimum": True, "maximum": 1},
    {"minimum": 0, "maximum": float("inf")},
])
def test_threshold_rejects_unordered_or_nonfinite_numbers(fields):
    with pytest.raises(ValidationError):
        ThresholdInput(source=SOURCE, **fields)

@pytest.mark.parametrize("bbox", [[2, 1, 1, 2], [1, 2, 2, 1],
                                  [170, 0, -170, 1], [0, 0, 1, 90],
                                  [0, False, 1, 1]])
def test_clip_requires_ordered_ordinary_wgs84_extent(bbox):
    with pytest.raises(ValidationError):
        ClipInput(source=SOURCE, bbox=bbox)
