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
import time

import pytest
from yunohost import domain, log


@pytest.fixture
def operations(mocker, tmp_path):
    mocker.patch.object(log, "OPERATIONS_PATH", f"{tmp_path}/")
    mocker.patch.object(log, "log_list_cache", {})
    mocker.patch.object(log.OperationLogger, "_instances", [])

    def create(days_ago, name, content, modified_days_ago=None):
        now = time.time()
        date = time.gmtime(now - days_ago * 24 * 3600)
        path = tmp_path / f"{time.strftime('%Y%m%d-%H%M%S', date)}-{name}.yml"
        path.write_text(content)
        mtime = now - (modified_days_ago or days_ago) * 24 * 3600
        os.utime(path, (mtime, mtime))
        return path

    return create


def _list(**kwargs):
    return {
        o["name"].split("-", 2)[-1]: o["success"]
        for o in log.log_list(**kwargs)["operation"]
    }


def test_log_list(operations):
    operations(1, "ok", "success: true")
    parent = operations(2, "failed", "success: false")
    operations(2, "child", f"success: true\nparent: {parent.stem}")
    operations(40, "old", "success: true")
    # Started before the limit, but finished after
    operations(31, "long", "success: true", modified_days_ago=29)

    for _ in range(2):
        assert _list() == {"ok": True, "failed": False, "long": True}
    assert _list(limit=1) == {"ok": True}
    assert _list(since_days_ago=60) == {
        "ok": True,
        "failed": False,
        "long": True,
        "old": True,
    }


def test_log_list_during_an_operation(operations, mocker):
    path = operations(0, "app_install", "operation: app_install")
    assert _list() == {"app_install": "?"}

    path.write_text("operation: app_install\nsuccess: true")
    assert _list() == {"app_install": True}

    # Don't read the metadata again and again
    read_yaml = mocker.patch.object(log, "read_yaml")
    assert _list() == {"app_install": True}
    read_yaml.assert_not_called()


def test_closed_operations_are_forgotten(operations):
    instances = log.OperationLogger._instances
    not_started = log.OperationLogger("foo")
    ended = log.OperationLogger("bar", flash=True)
    ended.started_at = log.datetime.now(log.timezone.utc)
    assert len(instances) == 2
    not_started.error("failed before starting")
    ended.success()
    ended.success()
    assert instances == []


def test_domain_remove_does_not_alter_the_cache(mocker):
    cache = ["foo.tld", "bar.tld"]
    mocker.patch.object(domain, "_get_domains", return_value=cache)
    mocker.patch.object(domain, "_get_maindomain", return_value="foo.tld")
    mocker.patch.object(log, "OperationLogger")
    with pytest.raises(domain.YunohostValidationError):
        domain.domain_remove("foo.tld")
    assert cache == ["foo.tld", "bar.tld"]
