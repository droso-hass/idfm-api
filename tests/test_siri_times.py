from idfm_api.models import TrafficData


def _payload(**call_times):
    return {
        "MonitoredVehicleJourney": {
            "DirectionName": [{"value": "Retour"}],
            "DestinationName": [{"value": "Paris Montparnasse"}],
            "DestinationRef": {"value": "destination"},
            "LineRef": {"value": "C01103"},
            "MonitoredCall": {"ArrivalStatus": "onTime", **call_times},
        }
    }


def test_utc_time_is_parsed():
    traffic = TrafficData.from_json(
        _payload(ExpectedArrivalTime="2026-12-02T13:07:19.000Z")
    )

    assert traffic.schedule.isoformat() == "2026-12-02T13:07:19+00:00"


def test_time_with_offset_is_converted_to_utc():
    traffic = TrafficData.from_json(
        _payload(ExpectedArrivalTime="2026-12-02T14:07:19.000+01:00")
    )

    assert traffic.schedule.isoformat() == "2026-12-02T13:07:19+00:00"


def test_empty_arrival_time_falls_back_to_departure_time():
    traffic = TrafficData.from_json(
        _payload(
            ExpectedArrivalTime="",
            ExpectedDepartureTime="2026-12-02T14:07:19.000+01:00",
        )
    )

    assert traffic.schedule.isoformat() == "2026-12-02T13:07:19+00:00"


def test_visit_without_any_time_is_skipped():
    assert TrafficData.from_json(_payload(ExpectedArrivalTime="")) is None
    assert (
        TrafficData.from_json(
            _payload(ExpectedArrivalTime="", ExpectedDepartureTime="")
        )
        is None
    )
    assert TrafficData.from_json(_payload()) is None
