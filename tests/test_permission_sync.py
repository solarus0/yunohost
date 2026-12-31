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

import copy

import ldap
import pytest
from yunohost import permission
from yunohost.utils.ldap import modifyModlist_finegrained


@pytest.fixture
def settings(mocker):
    settings = {
        "clean": {"main": {"allowed": ["alice", "all_users"]}, "admin": {}},
        "dirty": {
            # Two consecutive unknown groups
            "main": {"allowed": ["old1", "old2", "alice"], "url": "/"},
            "admin": {"allowed": ["admins"]},
        },
    }
    mocker.patch(
        "yunohost.user.user_group_list",
        return_value={"groups": {"alice": {}, "all_users": {}, "admins": {}}},
    )
    mocker.patch(
        "yunohost.utils.app_utils._installed_apps", return_value=list(settings)
    )
    return settings


def test_garbage_collect_only_writes_what_changed(mocker, settings):
    before = copy.deepcopy(settings)
    written = {}

    def app_setting(app, key, value=None):
        assert key == "_permissions"
        if value is None:
            return settings[app]
        written[app] = value

    mocker.patch("yunohost.app.app_setting", app_setting)
    permission._garbarge_collect_permissions_for_nonexistent_users()

    assert list(written) == ["dirty"]
    assert written["dirty"] == {
        "main": {"allowed": ["alice"], "url": "/"},
        "admin": {"allowed": ["admins"]},
    }
    # The original objects may be shared with the cache of the app settings
    assert settings == before


def test_ldap_update_with_sets_is_minimal():
    current = {"memberUid": ["carol", "alice", "bob"]}
    assert modifyModlist_finegrained(
        current, {"memberUid": {"alice", "bob", "carol", "dave"}}
    ) == [(ldap.MOD_ADD, "memberUid", ["dave"])]
    assert modifyModlist_finegrained(current, {"memberUid": {"alice", "bob"}}) == [
        (ldap.MOD_DELETE, "memberUid", ["carol"])
    ]
    assert modifyModlist_finegrained(current, {"memberUid": set()}) == [
        (ldap.MOD_DELETE, "memberUid", ["carol", "alice", "bob"])
    ]
