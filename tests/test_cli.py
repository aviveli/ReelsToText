import pytest

from reels_to_text.cli import main


def test_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])

    assert exc.value.code == 0
    assert "local short videos" in capsys.readouterr().out


def test_no_arguments_displays_usage(capsys):
    assert main([]) == 0
    assert "usage: reels-to-text" in capsys.readouterr().out
