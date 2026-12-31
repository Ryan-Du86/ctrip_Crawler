"""
浏览器管理模块单元测试。
"""

import tempfile
from pathlib import Path

from ctrip_crawler import browser_manager


def test_candidate_ports_prefers_given_port_without_duplicates():
    ports = browser_manager.candidate_ports(9333)
    assert ports[0] == 9333
    assert len(ports) == len(set(ports))
    assert 9444 in ports


def test_default_user_data_dir_uses_localappdata_when_present(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "/fake/local")
    path = browser_manager.default_user_data_dir("/usr/bin/msedge")
    assert "Edge_CDP_Profile" in path
    assert path.startswith("/fake/local")


def test_default_user_data_dir_never_returns_relative_path(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    path = browser_manager.default_user_data_dir("/usr/bin/google-chrome")
    assert Path(path).is_absolute()
    assert path.startswith(tempfile.gettempdir()) or "Library" in path


def test_default_user_data_dir_uses_xdg_config_home(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(browser_manager.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/tmp/xdg-cfg")
    path = browser_manager.default_user_data_dir("/usr/bin/google-chrome")
    assert path.startswith("/tmp/xdg-cfg")


def test_find_browser_executable_uses_path_on_linux(monkeypatch):
    monkeypatch.setattr(browser_manager.sys, "platform", "linux")
    monkeypatch.setattr(
        browser_manager.shutil,
        "which",
        lambda cmd: "/usr/bin/chromium" if cmd == "chromium" else None,
    )
    assert browser_manager.find_browser_executable() == "/usr/bin/chromium"
