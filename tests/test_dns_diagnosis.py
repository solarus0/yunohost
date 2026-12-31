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

import time
from importlib import import_module

import pytest
from yunohost import dns

mail = import_module("yunohost.diagnosers.24-mail")
dnsrecords = import_module("yunohost.diagnosers.12-dnsrecords")


@pytest.fixture
def dig(mocker, tmp_path):
    mocker.patch.object(dns, "_dns_zone_failures", {})
    mocker.patch.object(dns, "_get_parent_domain_of", return_value=None)
    mocker.patch.object(dns.os.path, "exists", return_value=False)
    mocker.patch.object(dns, "mkdir")
    mocker.patch.object(dns, "write_to_file")
    return mocker.patch.object(dns, "dig")


@pytest.mark.parametrize("error", ["Timeout", "LifetimeTimeout", "NoNameservers"])
def test_dns_zone_failures_are_remembered_for_a_while(dig, mocker, error):
    dig.return_value = ("nok", (error, None))
    assert dns._get_dns_zone_for_domain("sub.foo.org") == "foo.org"
    assert dig.call_count == 4
    assert dns._get_dns_zone_for_domain("sub.foo.org") == "foo.org"
    assert dig.call_count == 4

    # Try again after a while
    now = time.monotonic()
    mocker.patch.object(dns.time, "monotonic", return_value=now + 61)
    dig.return_value = ("ok", ["ns.foo.org"])
    assert dns._get_dns_zone_for_domain("sub.foo.org") == "sub.foo.org"
    assert not dns._dns_zone_failures


def test_dns_zone_negative_answers_are_not_remembered(dig):
    dig.return_value = ("nok", ("NXDOMAIN", None))
    dns._get_dns_zone_for_domain("sub.foo.org")
    dns._get_dns_zone_for_domain("sub.foo.org")
    assert dig.call_count == 8


def test_blocklists_are_checked_in_parallel(mocker):
    blocklists = [
        {
            "name": f"list{i}",
            "dns_server": f"list{i}.org",
            "website": "",
            "ipv4": i != 3,
            "ipv6": False,
            "domain": False,
            "non_blocklisted_return_code": ["127.0.0.9"],
        }
        for i in range(16)
    ]
    queries = []

    def dig(query, rdtype):
        time.sleep(0.1)
        queries.append(query)
        listed = query in ["4.3.2.1.list5.org", "4.3.2.1.list12.org"]
        ignored = query == "4.3.2.1.list7.org"
        if rdtype == "TXT":
            return "ok", ["spam"]
        if listed or ignored:
            return "ok", ["127.0.0.9" if ignored else "127.0.0.2"]
        return "nok", ("NXDOMAIN", None)

    mocker.patch.object(mail, "read_yaml", return_value=blocklists)
    mocker.patch.object(mail, "dig", dig)
    diagnoser = mail.MyDiagnoser.__new__(mail.MyDiagnoser)
    diagnoser.ips = ["1.2.3.4"]
    diagnoser.mail_domains = []

    start = time.monotonic()
    reports = list(diagnoser.check_blocklist())
    assert time.monotonic() - start < 1
    assert [r["meta"]["blocklist"] for r in reports] == ["list5.org", "list12.org"]
    assert reports[0]["data"]["reason"] == "spam"
    assert "4.3.2.1.list3.org" not in queries


def test_dnsrecords_check_domain(mocker):
    def record(type_, name, content):
        return {"type": type_, "name": name, "content": content, "ttl": 3600}

    mocker.patch.object(dnsrecords, "_get_dns_zone_for_domain", return_value="foo.org")
    mocker.patch.object(
        dnsrecords,
        "_build_dns_conf",
        return_value={
            "basic": [record("A", "@", "1.2.3.4"), record("AAAA", "@", None)],
            "mail": [record("MX", "@", "10 foo.org."), record("MX", "sub", "10 sub.")],
            "extra": [record("A", "*", "1.2.3.4")],
        },
    )
    current = {("foo.org", "A"): ["1.2.3.4"], ("foo.org", "MX"): ["10 bar.org."]}

    def dig(fqdn, type_, resolvers):
        answer = current.get((fqdn, type_))
        return ("ok", answer) if answer else ("nok", ("NXDOMAIN", None))

    mocker.patch.object(dnsrecords, "dig", dig)
    diagnoser = dnsrecords.MyDiagnoser.__new__(dnsrecords.MyDiagnoser)
    reports = {
        r["meta"]["category"]: (r["status"], r["data"])
        for r in diagnoser.check_domain("foo.org", True)
    }
    assert reports == {
        "basic": ("SUCCESS", {"A:@": "OK", "AAAA:@": "OK"}),
        "mail": ("ERROR", {"MX:@": "WRONG"}),
        "extra": ("WARNING", {"A:*": "MISSING"}),
    }
