#!/usr/bin/env python3
#
# Copyright (c) 2024 YunoHost Contributors
#
# This file is part of YunoHost (see https://yunohost.org)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.
#

import os
import subprocess

import pytest
from yunohost import service
from yunohost.utils import app_utils, system
from yunohost.utils.error import YunohostValidationError


@pytest.fixture
def services(mocker):
    """Each item is the list of status successively returned by systemd"""
    services = {"nginx": ["running"], "fail2ban": ["running"]}
    mocker.patch.object(
        service,
        "_get_services",
        return_value={name: {"test_conf": "exit 1"} for name in services},
    )

    def from_systemd(name):
        status = services[name]
        return {"SubState": status.pop(0) if len(status) > 1 else status[0]}, {}

    mocker.patch.object(service, "_get_service_information_from_systemd", from_systemd)
    mocker.patch.object(app_utils, "dpkg_is_broken", return_value=False)
    mocker.patch.object(app_utils.time, "sleep")
    return services


def test_service_status_check_conf(services, mocker):
    assert service.service_status("nginx")["configuration"] == "broken"
    popen = mocker.patch.object(service.subprocess, "Popen")
    status = service.service_status("nginx", check_conf=False)
    assert status["status"] == "running" and status["configuration"] == "unknown"
    popen.assert_not_called()


def test_system_is_sane(services):
    app_utils._assert_system_is_sane_for_app({}, "pre")
    services["nginx"] = ["reloading", "reloading", "running"]
    app_utils._assert_system_is_sane_for_app({}, "pre")
    for status in ["dead", "reloading"]:
        services["fail2ban"] = [status]
        with pytest.raises(YunohostValidationError):
            app_utils._assert_system_is_sane_for_app({}, "pre")


def test_installed_packages_cache(mocker):
    expected = subprocess.check_output(
        "dpkg --list | grep '^ii' | awk '{print $2}' | cut -d: -f1", shell=True
    )
    packages = system.dpkg_list_installed_packages_cached()
    assert set(expected.decode().split()) <= packages

    check_output = mocker.patch.object(system, "check_output", return_value="")
    assert system.dpkg_list_installed_packages_cached() == packages
    check_output.assert_not_called()

    # The cache is not used anymore if something changed
    stat = mocker.Mock(st_mtime_ns=os.stat("/var/lib/dpkg/status").st_mtime_ns + 1)
    mocker.patch.object(system.os, "stat", return_value=stat)
    system.dpkg_list_installed_packages_cached()
    check_output.assert_called_once()
