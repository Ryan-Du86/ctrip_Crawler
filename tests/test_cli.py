"""
命令行参数解析与校验测试。
"""

import pytest

from ctrip_crawler.cli import build_parser


def test_parser_defaults():
    args = build_parser().parse_args([])
    assert args.pages == 3
    assert args.format == "auto"
    assert args.login_wait == 60
    assert args.no_cdp is False


def test_parser_rejects_non_positive_pages():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["故宫", "--pages", "0"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["故宫", "--pages", "-2"])


def test_parser_allows_zero_login_wait_and_rejects_negative():
    args = build_parser().parse_args(["故宫", "--login-wait", "0"])
    assert args.login_wait == 0
    with pytest.raises(SystemExit):
        build_parser().parse_args(["故宫", "--login-wait", "-1"])
