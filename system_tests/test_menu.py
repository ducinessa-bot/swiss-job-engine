"""The terminal menu opens, accepts choices and exits without calling the API."""

from swiss_job_engine import menu


def _feed(monkeypatch, answers):
    it = iter(answers)
    monkeypatch.setattr("builtins.input", lambda *_: next(it))
    monkeypatch.setattr(menu.os, "system", lambda *_: 0)


def test_exit(monkeypatch, capsys):
    _feed(monkeypatch, ["0"])
    assert menu.main() == 0
    assert "Tailor my CV" in capsys.readouterr().out


def test_tailor_cancel_does_not_run(monkeypatch):
    calls = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a))
    # 1 = tailor, Enter = go back from "Which job?", Enter = pause, 0 = exit
    _feed(monkeypatch, ["1", "", "", "0"])
    assert menu.main() == 0
    assert calls == []


def test_rebuild_all_runs_free_builds(monkeypatch, tmp_path):
    (tmp_path / "master_cv_en").mkdir()
    (tmp_path / "master_cv_en" / "cv_content.yaml").write_text("x", encoding="utf-8")
    monkeypatch.setattr(menu, "TAILORED_DOCUMENTS_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a))
    _feed(monkeypatch, ["5", "1", "", "0"])
    menu.main()
    assert [c[:2] for c in calls] == [("cv", "build"), ("linkedin", "build")]


def test_eof_exits_cleanly(monkeypatch):
    def eof(*_):
        raise EOFError
    monkeypatch.setattr("builtins.input", eof)
    monkeypatch.setattr(menu.os, "system", lambda *_: 0)
    assert menu.main() == 0


def test_label_emails_option_runs_mail_label(monkeypatch):
    calls = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a))
    _feed(monkeypatch, ["9", "14", "", "0"])
    menu.main()
    assert calls == [("mail", "label", "--days", "14")]
