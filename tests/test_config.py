"""Configuration parsing: every failure names the key and the file."""
from pathlib import Path

import pytest

from telegram_mcp.config import Config, ConfigError, load_config

GOOD = {
    "TELEGRAM_API_ID": "1234567",
    "TELEGRAM_API_HASH": "0123456789abcdef0123456789abcdef",
    "TELEGRAM_CHAT_ID": "-1001234567890",
}


def test_reads_all_three_required_values(tmp_path):
    cfg = load_config(GOOD, root=tmp_path)
    assert isinstance(cfg, Config)
    assert cfg.api_id == 1234567
    assert cfg.api_hash == "0123456789abcdef0123456789abcdef"
    assert cfg.chat_id == -1001234567890


def test_session_and_image_paths_default_under_the_server_root(tmp_path):
    cfg = load_config(GOOD, root=tmp_path)
    assert cfg.session_path == tmp_path / "session" / "telegram.session"
    assert cfg.image_dir == tmp_path / "images"


def test_image_dir_can_be_overridden(tmp_path):
    env = {**GOOD, "TELEGRAM_IMAGE_DIR": str(tmp_path / "elsewhere")}
    assert load_config(env, root=tmp_path).image_dir == tmp_path / "elsewhere"


@pytest.mark.parametrize("missing", sorted(GOOD))
def test_a_missing_key_is_named_along_with_the_file(tmp_path, missing):
    env = {k: v for k, v in GOOD.items() if k != missing}
    with pytest.raises(ConfigError) as exc:
        load_config(env, root=tmp_path)
    assert missing in str(exc.value)
    assert ".env" in str(exc.value)


@pytest.mark.parametrize("key", ["TELEGRAM_API_ID", "TELEGRAM_CHAT_ID"])
def test_a_non_numeric_id_is_named(tmp_path, key):
    with pytest.raises(ConfigError) as exc:
        load_config({**GOOD, key: "not-a-number"}, root=tmp_path)
    assert key in str(exc.value)
    assert "whole number" in str(exc.value)


def test_the_error_never_leaks_the_hash(tmp_path):
    env = {k: v for k, v in GOOD.items() if k != "TELEGRAM_CHAT_ID"}
    with pytest.raises(ConfigError) as exc:
        load_config(env, root=tmp_path)
    assert GOOD["TELEGRAM_API_HASH"] not in str(exc.value)


def test_server_root_is_the_package_grandparent():
    from telegram_mcp import config

    assert config.SERVER_ROOT.name == "telegram-mcp"
    assert (config.SERVER_ROOT / "src" / "telegram_mcp" / "config.py").exists()


def test_a_relative_image_dir_resolves_against_the_server_root(tmp_path):
    """A user-scope server runs with whichever project's working directory
    Claude Code launched in, so a relative path would scatter originals across
    unrelated repos -- and .env.example invites exactly this value."""
    env = {**GOOD, "TELEGRAM_IMAGE_DIR": "images"}
    assert load_config(env, root=tmp_path).image_dir == tmp_path / "images"


def test_a_relative_image_dir_may_be_nested(tmp_path):
    env = {**GOOD, "TELEGRAM_IMAGE_DIR": "shots/ipad"}
    assert load_config(env, root=tmp_path).image_dir == tmp_path / "shots" / "ipad"


def test_an_absolute_image_dir_is_used_as_given(tmp_path):
    env = {**GOOD, "TELEGRAM_IMAGE_DIR": str(tmp_path / "elsewhere")}
    assert load_config(env, root=tmp_path).image_dir == tmp_path / "elsewhere"
