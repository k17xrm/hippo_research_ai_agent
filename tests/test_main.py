"""Normal launch commands start the integrated workflow without a search option."""

from pathlib import Path

import pytest

import main


@pytest.mark.parametrize('arguments', [[], ['--tui'], ['--search']])
def test_default_launch_opens_live_tui(monkeypatch, arguments):
    calls = []
    monkeypatch.setattr('sys.argv', ['main.py', *arguments])
    monkeypatch.setattr('ui.tui.app.start_tui', lambda **kwargs: calls.append(kwargs))
    assert main.main() == 0
    assert calls == [{'mock': False}]


def test_cli_launch_needs_no_search_flag(monkeypatch, tmp_path):
    calls = []
    destination = tmp_path / 'session.json'
    monkeypatch.setattr('sys.argv', ['main.py', '--cli', '--output', str(destination)])
    def start_cli(**kwargs):
        calls.append(kwargs)
        return 0
    monkeypatch.setattr('ui.cli.start_cli', start_cli)
    assert main.main() == 0
    assert calls == [{'mock': False, 'output_path': destination}]


def test_mock_launch_remains_offline(monkeypatch):
    calls = []
    monkeypatch.setattr('sys.argv', ['main.py', '--mock'])
    monkeypatch.setattr('ui.tui.app.start_tui', lambda **kwargs: calls.append(kwargs))
    assert main.main() == 0
    assert calls == [{'mock': True}]


def test_analyze_launch_accepts_local_pdf_and_output(monkeypatch, tmp_path):
    calls = []
    paper = tmp_path / "P04.pdf"
    output = tmp_path / "analysis.json"
    monkeypatch.setattr('sys.argv', ['main.py', '--analyze', str(paper), '--output', str(output)])
    monkeypatch.setattr('ui.cli.start_analysis', lambda *args: calls.append(args) or 0)
    assert main.main() == 0
    assert calls == [([paper], "", output)]
