import pytest

from grpc_service.geo import (
    GEO_INVALID,
    GEO_OUTSIDE_RADIUS,
    GEO_UNCERTAIN,
    GEO_VERIFIED,
    GeoConfigError,
    haversine_m,
    is_valid_coordinate,
    verify_location,
)

SITE = (35.2330, 9.1250)  # an example worksite
RADIUS = 500


def test_same_point_is_zero():
    assert haversine_m(35.0, 9.0, 35.0, 9.0) == 0


def test_one_degree_of_latitude_is_about_111_km():
    assert haversine_m(0, 0, 1, 0) == pytest.approx(111_195, abs=5)


def test_distance_is_symmetric():
    a = haversine_m(36.8, 10.18, 34.74, 10.76)
    b = haversine_m(34.74, 10.76, 36.8, 10.18)
    assert a == pytest.approx(b)


def test_inside_radius_is_verified():
    r = verify_location(SITE[0] + 0.0005, SITE[1] + 0.0005, *SITE, RADIUS, 8)
    assert r.status == GEO_VERIFIED
    assert r.distance_m == pytest.approx(72, abs=2)


def test_clearly_outside_radius():
    r = verify_location(SITE[0] + 0.01, SITE[1], *SITE, RADIUS, 8)
    assert r.status == GEO_OUTSIDE_RADIUS
    assert r.distance_m > 1000


def test_near_boundary_is_uncertain():
    # about 495 m north of the site, radius 500 m, accuracy 8 m -> margin 10 m
    lat = SITE[0] + 495 / 111_195
    r = verify_location(lat, SITE[1], *SITE, RADIUS, 8)
    assert r.status == GEO_UNCERTAIN


def test_poor_accuracy_is_uncertain_even_if_close():
    r = verify_location(SITE[0], SITE[1], *SITE, RADIUS, 250)
    assert r.status == GEO_UNCERTAIN


def test_accuracy_widens_the_uncertain_zone():
    lat = SITE[0] + 480 / 111_195
    assert verify_location(lat, SITE[1], *SITE, RADIUS, 5).status == GEO_VERIFIED
    assert verify_location(lat, SITE[1], *SITE, RADIUS, 60).status == GEO_UNCERTAIN


def test_missing_accuracy_still_works():
    r = verify_location(SITE[0], SITE[1], *SITE, RADIUS, None)
    assert r.status == GEO_VERIFIED


@pytest.mark.parametrize(
    "lat,lon",
    [(400, 9.1), (35.2, 181), (-91, 0), (None, 9.1), (35.2, None),
     (float("nan"), 9.1), ("abc", 9.1)],
)
def test_invalid_coordinates(lat, lon):
    assert verify_location(lat, lon, *SITE, RADIUS, 5).status == GEO_INVALID
    assert not is_valid_coordinate(lat, lon)


def test_negative_accuracy_is_invalid():
    assert verify_location(*SITE, *SITE, RADIUS, -3).status == GEO_INVALID


@pytest.mark.parametrize(
    "site_lat,site_lon,radius",
    [(None, 9.1, 500), (35.2, None, 500), (35.2, 9.1, None), (35.2, 9.1, 0),
     (35.2, 9.1, -5), (999, 9.1, 500)],
)
def test_missing_worksite_config_raises(site_lat, site_lon, radius):
    with pytest.raises(GeoConfigError):
        verify_location(35.2, 9.1, site_lat, site_lon, radius, 5)
