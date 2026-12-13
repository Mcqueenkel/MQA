"""An exported AI brain carries every part of the brain, the Grandmasters files included."""
from career_bot.core import ai_learn, value_model


def test_export_then_import_carries_the_grandmasters_files(tmp_path, monkeypatch):
    monkeypatch.delenv("UMA_RUNTIME_DIR", raising=False)
    src, dst = tmp_path / "src", tmp_path / "dst"
    ai = ai_learn._ai_dir(src)
    ai.mkdir(parents=True)
    files = {ai_learn.EXPERIENCE_NAME: '{"type": "career", "ts": 1}\n',
             value_model.CAREERS_NAME: '{"key": "5:1:a", "ts": 1}\n',
             value_model.MODEL_NAME: '{"version": 1, "models": {}}'}
    for name, text in files.items():
        (ai / name).write_text(text, encoding="utf-8")
    brain = ai_learn.export_brain(src, "pw")
    assert brain
    assert ai_learn.import_brain(dst, brain, "pw")["imported"]
    for name, text in files.items():
        assert (ai_learn._ai_dir(dst) / name).read_text(encoding="utf-8") == text
