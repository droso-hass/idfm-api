import asyncio
import logging
import sys
from typing import List, Optional

import aiohttp
import async_timeout

from idfm_api.dataset import Dataset
from idfm_api.models import (
    InfoData,
    LineData,
    ReportData,
    StopData,
    TrafficData,
    TransportType,
)

TIMEOUT = 60
_LOGGER: logging.Logger = logging.getLogger(__package__)


class IDFMApi:
    def __init__(
        self, session: aiohttp.ClientSession, apikey: str, timeout: int = TIMEOUT
    ) -> None:
        self._session = session
        self._apikey = apikey
        self._timeout = timeout

    async def __request(self, url):
        """
        API request helper for PRIM
        Args:
            url: the url to request
        Returns:
            A json object
        Raises:
            UnknownIdentifierException
        """
        try:
            async with async_timeout.timeout(self._timeout):
                response = await self._session.get(
                    url,
                    headers={
                        "apiKey": self._apikey,
                        "Content-Type": "application/json",
                        "Accept-encoding": "gzip, deflate",
                    },
                )
                if response.status != 200:
                    try:
                        error_data = await response.json()
                        err = (
                            error_data.get("Siri", {})
                            .get("ServiceDelivery", {})
                            .get("StopMonitoringDelivery", [{}])[0]
                            .get("ErrorCondition", {})
                            .get("ErrorInformation", {})
                            .get("ErrorText")
                        )
                        if err in (
                            "Le couple MonitoringRef/LineRef n'existe pas",
                            "La requête contient des identifiants qui sont inconnus",
                        ):
                            raise UnknownIdentifierException()
                    except (ValueError, UnknownIdentifierException):
                        if isinstance(sys.exc_info()[1], UnknownIdentifierException):
                            raise
                    except Exception as e:
                        _LOGGER.warning(
                            "Error parsing error response from %s (status=%s): %s",
                            url,
                            response.status,
                            str(e),
                        )
                    _LOGGER.warning(
                        "Error while fetching information from %s - Status: %s",
                        url,
                        response.status,
                    )
                    return None
                
                try:
                    resp = await response.json()
                except ValueError as e:
                    _LOGGER.warning(
                        "Error decoding JSON response from %s: %s",
                        url,
                        str(e),
                    )
                    return None
                
                service_delivery = resp.get("Siri", {}).get("ServiceDelivery")
                if not service_delivery:
                    _LOGGER.warning(
                        "Invalid response structure from %s",
                        url,
                    )
                    return None
                
                if "GeneralMessageDelivery" in service_delivery:
                    delivery = service_delivery.get("GeneralMessageDelivery", [])
                    resp = delivery[0] if delivery else None
                elif "StopMonitoringDelivery" in service_delivery:
                    delivery = service_delivery.get("StopMonitoringDelivery", [])
                    resp = delivery[0] if delivery else None
                else:
                    _LOGGER.warning(
                        "Unknown delivery type in response from %s",
                        url,
                    )
                    return None

                if not resp or resp.get("Status") == "false":
                    _LOGGER.warning(
                        "Error while fetching information from %s - Status: %s",
                        url,
                        resp.get("Status") if resp else "No response",
                    )
                    return None

                return resp

        except asyncio.TimeoutError as exception:
            _LOGGER.error(
                "Timeout error fetching information from %s - %s",
                url,
                exception,
            )
            return None

    async def __navitia_request(self, url):
        """
        API request helper for navitia
        Args:
            url: the url to request
        Returns:
            A json object
        Raises:
            UnknownIdentifierException
        """
        try:
            async with async_timeout.timeout(self._timeout):
                response = await self._session.get(
                    url,
                    headers={
                        "apiKey": self._apikey,
                        "Content-Type": "application/json",
                        "Accept-encoding": "gzip, deflate",
                    },
                )
                if response.status != 200:
                    _LOGGER.warning(
                        "Error while fetching information from %s - Status: %s",
                        url,
                        response.status,
                    )
                    return None

                try:
                    return await response.json()
                except ValueError as e:
                    _LOGGER.warning(
                        "Error decoding JSON response from %s: %s",
                        url,
                        str(e),
                    )
                    return None

        except asyncio.TimeoutError as exception:
            _LOGGER.error(
                "Timeout error fetching information from %s - %s",
                url,
                exception,
            )
            return None

    async def get_stops(self, line_id: str) -> List[StopData]:
        """
        Return a list of stop areas corresponding to the specified line
        Args:
            line_id: A string indicating id of a line
        Returns:
            A list of StopData objects
        """
        ret = []
        data = await Dataset.get_stops(self._session)
        if line_id in data:
            for i in data[line_id]:
                ret.append(StopData.from_json(i))
        return ret

    async def get_traffic(
        self,
        stop_id: str,
        destination_name: Optional[str] = None,
        direction_name: Optional[str] = None,
        line_id: Optional[str] = None,
    ) -> List[TrafficData]:
        """
        Returns the next schedules in a line for a specified depart area to an optional destination

        Args:
            stop_id: A string indicating the id of the depart stop area
            destination_name: A string indicating the final destination (I.E. the station name returned by get_directions), the schedules for all the available destinations are returned if not specified
            direction_name: A boolean indicating the direction of a train, ignored if not specified
            line_id: A string indicating id of a line (if not specified, all schedules for this stop/direction will be returned regardless of the line)
        Returns:
            A list of TrafficData objects
        """

        # for backward compatibility where only the stoppoint id is specified
        if stop_id[0:4] != "STIF":
            stop_id = f"STIF:StopPoint:Q:{stop_id.split(':')[-1]}:"

        line = f"&LineRef=STIF:Line::{line_id}:" if line_id is not None else ""
        request = f"https://prim.iledefrance-mobilites.fr/marketplace/stop-monitoring?MonitoringRef={stop_id}"
        try:
            response = await self.__request(request + line)
        except UnknownIdentifierException:
            # if the MonitoringRef/LineRef couple does not exists, fallback to use only the MonitoringRef
            _LOGGER.debug(
                "unknown MonitoringRef/LineRef couple, falling back to only MonitoringRef"
            )
            response = await self.__request(request)

        ret = []
        if response is not None:
            monitored_visits = response.get("MonitoredStopVisit", [])
            if not isinstance(monitored_visits, list):
                _LOGGER.warning(
                    "Invalid MonitoredStopVisit format in response"
                )
                return ret
            
            for i in monitored_visits:
                if i is not None:
                    d = TrafficData.from_json(i)
                    if (
                        d
                        and (direction_name is None or d.direction == direction_name)
                        and (destination_name is None or d.destination_name == destination_name)
                    ):
                        ret.append(d)
        return sorted(ret)

    async def get_destinations(
        self,
        stop_id: str,
        direction_name: Optional[str] = None,
        line_id: Optional[str] = None,
    ) -> List[str]:
        """
        Returns the available destinations for a specified line

        Args:
            stop_id: A string indicating the id of the depart stop area
            direction_name: The direction of a train
            line_id: A string indicating id of a line (if not specified, all destinations for this stop will be returned regardless of the line)
        Returns:
            A list of string representing the stations names
        """
        ret = set()
        traffic = await self.get_traffic(
            stop_id, direction_name=direction_name, line_id=line_id
        )
        if traffic:
            for i in traffic:
                ret.add(i.destination_name)
        return list(ret)

    async def get_directions(
        self, stop_id: str, line_id: Optional[str] = None
    ) -> List[str]:
        """
        Returns the available directions for a specified line

        Args:
            stop_id: A string indicating the id of the depart stop area
            line_id: A string indicating id of a line (if not specified, all directions for this stop will be returned regardless of the line)
        Returns:
            A list of string representing the stations names
        """
        ret = set()
        traffic = await self.get_traffic(stop_id, line_id=line_id)
        if traffic:
            for i in traffic:
                ret.add(i.direction)
        return list(ret)

    async def get_infos(self, line_id: str) -> List[InfoData]:
        """
        Returns the traffic informations (usually the current/planned perturbations) for the specified line

        Warning: DEPRECATED in favor of get_line_reports

        Args:
            line_id: A string indicating the id of a line
        Returns:
            A list of InfoData objects, the list is empty if no perturbations are registered
        """
        ret = []
        data = await self.__request(
            f"https://prim.iledefrance-mobilites.fr/marketplace/general-message?LineRef=STIF:Line::{line_id}:"
        )
        if data is not None:
            info_messages = data.get("InfoMessage", [])
            if not isinstance(info_messages, list):
                _LOGGER.warning(
                    "Invalid InfoMessage format in response"
                )
                return ret
            
            for i in info_messages:
                if i is not None:
                    ret.append(InfoData.from_json(i))
        return ret

    async def get_line_reports(
        self, line_id: str, exclude_elevator: bool = True
    ) -> List[ReportData]:
        """
        Return the traffic informations (usually the current/planned perturbations) for the specified line

        Args:
            line_id: A string indicating the id of a line
            exclude_elevator: if the elevator failures perturbations should be ignored
        Returns:
            A list of InfoData objects, the list is empty if no perturbations are registered
        """
        ret = []
        data = await self.__navitia_request(
            f"https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/lines%2Fline%3AIDFM%3A{line_id}/line_reports"
        )
        if data is not None:
            disruptions = data.get("disruptions", [])
            if not isinstance(disruptions, list):
                _LOGGER.warning(
                    "Invalid disruptions format in response"
                )
                return ret
            
            for i in disruptions:
                if i is not None and (
                    not exclude_elevator
                    or "tags" not in i
                    or "Ascenseur" not in i.get("tags", [])
                ):
                    ret.append(ReportData.from_json(i))
        return ret

    async def get_lines(
        self, transport: Optional[TransportType] = None
    ) -> List[LineData]:
        """
        Returns the available lines by transport type

        Args:
            transport: the transport type, all of them are returned if this is omitted
        Returns:
            A list of LineData objects
        """
        ret = []
        data = await Dataset.get_lines(self._session)
        
        if transport is None:
            _LOGGER.warning("transport type is required for get_lines")
            return ret
        
        if transport.value in data:
            transport_data = data[transport.value]
            if not isinstance(transport_data, dict):
                _LOGGER.warning(
                    "Invalid transport data format for %s",
                    transport.value,
                )
                return ret
            
            for name, id in transport_data.items():
                if name is not None and id is not None:
                    ret.append(LineData(name=name, id=id, type=transport))
        return ret


class UnknownIdentifierException(Exception):
    """
    Exception raised when the identifier (MonitoringRef/LineRef) is unknown
    """

    pass
